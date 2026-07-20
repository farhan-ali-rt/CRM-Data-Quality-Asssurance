from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from crm_health.config import playbooks_dir, project_root


@dataclass
class PlaybookRule:
    id: str
    category: str
    condition: dict[str, Any]
    severity: str
    expected: str
    recommendation: str
    dimension: str | None = None
    weight: float = 1.0
    enabled: bool = True
    requires_row_sample: bool | None = None


# Condition types that require row-level sampling when requires_row_sample is not set explicitly.
INFERRED_ROW_SAMPLE_TYPES = frozenset(
    {
        "field_format_invalid",
        "regex_format",
        "exact_duplicate_keys",
        "fuzzy_duplicate",
        "semantic_duplicate_field",
        "format_consistency",
    }
)


@dataclass
class Playbook:
    id: str
    name: str
    layer: str
    version: str
    rules: list[PlaybookRule] = field(default_factory=list)
    tenant_id: str | None = None
    api_version: str = "crm-health/v1"

    @property
    def enabled_rules(self) -> list[PlaybookRule]:
        return [r for r in self.rules if r.enabled]


def schema_path() -> Path:
    return playbooks_dir() / "schema" / "playbook.schema.json"


def load_schema() -> dict[str, Any]:
    import json

    return json.loads(schema_path().read_text(encoding="utf-8"))


def validate_playbook_dict(data: dict[str, Any]) -> None:
    jsonschema.validate(instance=data, schema=load_schema())


def _parse_rule(raw: dict[str, Any]) -> PlaybookRule:
    requires_row_sample = raw.get("requires_row_sample")
    return PlaybookRule(
        id=str(raw["id"]),
        category=str(raw["category"]),
        condition=dict(raw["condition"]),
        severity=str(raw["severity"]),
        expected=str(raw["expected"]),
        recommendation=str(raw["recommendation"]),
        dimension=raw.get("dimension"),
        weight=float(raw.get("weight", 1.0)),
        enabled=bool(raw.get("enabled", True)),
        requires_row_sample=(
            bool(requires_row_sample) if requires_row_sample is not None else None
        ),
    )


def load_playbook_file(path: Path, *, validate: bool = True) -> Playbook:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Playbook must be a mapping: {path}")
    if validate:
        validate_playbook_dict(data)
    meta = data.get("metadata") or {}
    rules = [_parse_rule(r) for r in data.get("rules") or []]
    return Playbook(
        id=str(meta["id"]),
        name=str(meta.get("name") or meta["id"]),
        layer=str(meta.get("layer") or "generic"),
        version=str(meta.get("version") or "1.0.0"),
        rules=rules,
        tenant_id=meta.get("tenant_id"),
        api_version=str(data.get("apiVersion") or "crm-health/v1"),
    )


def resolve_playbook_path(ref: str) -> Path:
    """
    Accept:
      - salesforce/data_quality_v1
      - generic/data_quality_v1.yml
      - absolute / relative path to a yaml file
    """
    root = playbooks_dir()
    candidate = Path(ref)
    if candidate.exists():
        return candidate.resolve()

    ref_clean = ref.replace("\\", "/").removesuffix(".yml").removesuffix(".yaml")
    for ext in (".yml", ".yaml"):
        path = root / f"{ref_clean}{ext}"
        if path.exists():
            return path
    raise FileNotFoundError(f"Playbook not found: {ref} (looked under {root})")


def load_playbooks(refs: list[str], *, validate: bool = True) -> list[Playbook]:
    return [load_playbook_file(resolve_playbook_path(r), validate=validate) for r in refs]


def default_playbook_stack() -> list[str]:
    return ["generic/data_quality_v1", "salesforce/data_quality_v1"]


def merge_rules(playbooks: list[Playbook]) -> list[PlaybookRule]:
    """Layer order preserved; later layers can override same rule id."""
    by_id: dict[str, PlaybookRule] = {}
    for pb in playbooks:
        for rule in pb.enabled_rules:
            by_id[rule.id] = rule
    return list(by_id.values())
