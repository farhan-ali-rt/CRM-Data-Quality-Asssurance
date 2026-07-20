from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from crm_health.config import project_root
from crm_health.playbooks import load_schema, validate_playbook_dict


PLAYBOOK_DIR = project_root() / "playbooks"


def _yaml_playbooks() -> list[Path]:
    return sorted(
        [
            PLAYBOOK_DIR / "generic" / "data_quality_v1.yml",
            PLAYBOOK_DIR / "salesforce" / "data_quality_v1.yml",
            PLAYBOOK_DIR / "company" / "example_business_rules.yml",
        ]
    )


@pytest.mark.parametrize("path", _yaml_playbooks(), ids=lambda p: p.parent.name)
def test_playbook_yaml_validates_against_schema(path: Path) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    validate_playbook_dict(data)


def test_salesforce_playbook_covers_priority_modules() -> None:
    data = yaml.safe_load(
        (PLAYBOOK_DIR / "salesforce" / "data_quality_v1.yml").read_text(encoding="utf-8")
    )
    rules = data.get("rules") or []
    dimensions = {r.get("dimension") for r in rules}
    assert "completeness" in dimensions
    assert "validity" in dimensions
    assert "uniqueness" in dimensions
    assert "referential_integrity" in dimensions

    condition_types = {(r.get("condition") or {}).get("type") for r in rules}
    assert "native_dup_rule_status" in condition_types
    assert "field_null_ratio" in condition_types
    assert "numeric_range" in condition_types

    objects_referenced: set[str] = set()
    for rule in rules:
        params = (rule.get("condition") or {}).get("params") or {}
        objects_referenced.update(params.get("objects") or [])
        if params.get("object"):
            objects_referenced.add(params["object"])
    for obj in ("Account", "Contact", "Opportunity", "Lead", "Case"):
        assert obj in objects_referenced


def test_schema_defines_twelve_module_dimensions() -> None:
    """Schema supports all 12 modules — this is not a claim of full rule coverage."""
    schema = load_schema()
    dimension_enum = schema["properties"]["rules"]["items"]["properties"]["dimension"]["enum"]
    modules = [
        "completeness",
        "validity",
        "consistency",
        "accuracy",
        "uniqueness",
        "referential_integrity",
        "standardization",
        "metadata_validation",
        "business_rules",
        "governance_ownership",
        "security_compliance",
        "timeliness",
    ]
    for module in modules:
        assert module in dimension_enum


def test_company_example_business_rules_disabled_by_default() -> None:
    data = yaml.safe_load(
        (PLAYBOOK_DIR / "company" / "example_business_rules.yml").read_text(encoding="utf-8")
    )
    validate_playbook_dict(data)
    assert data["metadata"]["layer"] == "company"
    rules = data.get("rules") or []
    assert len(rules) == 3
    assert all(r.get("enabled") is False for r in rules)
    assert {r["id"] for r in rules} == {
        "SF_DQ_BIZ_OPP_CLOSED_WON_AMOUNT_001",
        "SF_DQ_BIZ_CASE_CLOSED_NO_CONTACT_001",
        "SF_DQ_BIZ_LEAD_UNCONVERTED_STALE_001",
    }


def test_schema_rule_includes_requires_row_sample() -> None:
    schema = load_schema()
    rule_props = schema["properties"]["rules"]["items"]["properties"]
    assert "requires_row_sample" in rule_props
    assert "weight" in rule_props
    assert "severity" in rule_props
