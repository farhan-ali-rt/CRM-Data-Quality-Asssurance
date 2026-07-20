from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from crm_health.domain import FieldMeta, ObjectMeta
from crm_health.playbooks import PlaybookRule
from crm_health.profiling import COUNTRY_CANONICAL
from crm_health.rules.aggregate import AggregateQueryClient, field_population_ratio


@dataclass
class FieldTierInfo:
    tier: int  # 1=always, 2=normal, 3=low_usage
    always_check: bool
    population_ratio: float | None = None
    reason: str = ""


@dataclass
class FieldTieringResult:
    """Per-object field tier assignments from metadata + aggregate usage stats."""

    by_object: dict[str, dict[str, FieldTierInfo]] = field(default_factory=dict)

    def for_object(self, object_api_name: str) -> dict[str, FieldTierInfo]:
        return self.by_object.setdefault(object_api_name, {})


def _is_system_field(field: FieldMeta) -> bool:
    name = field.api_name
    return name in {"Id", "IsDeleted", "SystemModstamp", "CreatedDate", "CreatedById", "LastModifiedById"}


def collect_rule_referenced_fields(rules: list[PlaybookRule]) -> dict[str, set[str]]:
    hints: dict[str, set[str]] = {}

    def add(obj: str, fields: list[str] | None) -> None:
        if not obj:
            return
        hints.setdefault(obj, set()).update(fields or [])

    for rule in rules:
        params = (rule.condition or {}).get("params") or {}
        ctype = (rule.condition or {}).get("type")
        if ctype == "field_null_ratio":
            for obj, fields in (params.get("fields") or {}).items():
                add(obj, list(fields))
        elif ctype in {"field_format_invalid", "picklist_value_invalid", "email_format_invalid", "url_format_invalid"}:
            for obj in params.get("objects") or []:
                add(obj, list(params.get("fields") or []))
        elif ctype == "exact_duplicate_keys":
            add(params.get("object") or "", list(params.get("key_fields") or []))
        elif ctype == "country_vocabulary_variance":
            for obj in params.get("objects") or []:
                add(obj, list(params.get("fields") or []))
        elif ctype == "stale_records":
            for obj in params.get("objects") or []:
                add(obj, ["LastModifiedDate"])
        elif ctype == "orphan_lookup":
            obj = params.get("object") or ""
            add(obj, [params.get("lookup_field") or ""])
        elif ctype == "owner_null_ratio":
            for obj in params.get("objects") or []:
                add(obj, ["OwnerId"])
        elif ctype == "numeric_range":
            add(params.get("object") or "", [params.get("field") or ""])
        elif ctype == "date_range":
            add(params.get("object") or "", [params.get("field") or ""])
    return {k: {f for f in v if f} for k, v in hints.items() if k}


def tier_fields_for_object(
    meta: ObjectMeta,
    rule_fields: set[str],
    client: AggregateQueryClient,
    *,
    low_usage_threshold: float = 0.01,
    max_usage_probe_fields: int = 60,
) -> dict[str, FieldTierInfo]:
    """
    Tier fields per Addendum C:
    - Tier 1: required, unique, external-id, or referenced by playbook rules → always checked
    - Tier 2: normal filterable fields
    - Tier 3: low population ratio → flagged separately, skipped for expensive row checks
    """
    tiers: dict[str, FieldTierInfo] = {}
    probe_candidates: list[FieldMeta] = []

    for f in meta.fields:
        if _is_system_field(f):
            continue
        if not f.nillable or f.unique or f.external_id or f.api_name in rule_fields:
            tiers[f.api_name] = FieldTierInfo(
                tier=1,
                always_check=True,
                reason="required_unique_or_rule_referenced",
            )
            continue
        if f.data_type in {"base64", "address", "location", "complexvalue"}:
            continue
        if not f.filterable:
            tiers[f.api_name] = FieldTierInfo(tier=2, always_check=False, reason="non_filterable")
            continue
        probe_candidates.append(f)

    probed = 0
    for f in probe_candidates:
        if probed >= max_usage_probe_fields:
            tiers.setdefault(
                f.api_name,
                FieldTierInfo(tier=2, always_check=False, reason="usage_probe_cap"),
            )
            continue
        probed += 1
        try:
            total, _present, ratio = field_population_ratio(client, meta.api_name, f.api_name)
        except Exception:
            tiers[f.api_name] = FieldTierInfo(tier=2, always_check=False, reason="usage_probe_failed")
            continue
        if total <= 0:
            tiers[f.api_name] = FieldTierInfo(tier=2, always_check=False, population_ratio=0.0)
            continue
        if ratio < low_usage_threshold:
            tiers[f.api_name] = FieldTierInfo(
                tier=3,
                always_check=False,
                population_ratio=ratio,
                reason="low_usage",
            )
        else:
            tiers[f.api_name] = FieldTierInfo(
                tier=2,
                always_check=False,
                population_ratio=ratio,
                reason="normal_usage",
            )
    return tiers


def build_field_tiering(
    metadata: dict[str, ObjectMeta],
    rules: list[PlaybookRule],
    client: AggregateQueryClient,
    *,
    low_usage_threshold: float = 0.01,
) -> FieldTieringResult:
    rule_hints = collect_rule_referenced_fields(rules)
    result = FieldTieringResult()
    for obj, meta in metadata.items():
        result.by_object[obj] = tier_fields_for_object(
            meta,
            rule_hints.get(obj, set()),
            client,
            low_usage_threshold=low_usage_threshold,
        )
    return result


def low_usage_field_findings(
    tiering: FieldTieringResult,
    *,
    min_population_ratio: float = 0.01,
) -> list[dict[str, Any]]:
    """Structured low-usage signals for profiles.extras (not full Finding objects)."""
    signals: list[dict[str, Any]] = []
    for obj, fields in tiering.by_object.items():
        for name, info in fields.items():
            if info.tier != 3:
                continue
            if info.population_ratio is None or info.population_ratio >= min_population_ratio:
                continue
            signals.append(
                {
                    "object": obj,
                    "field": name,
                    "population_ratio": round(info.population_ratio, 4),
                    "tier": info.tier,
                }
            )
    return signals
