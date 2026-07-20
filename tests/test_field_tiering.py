from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from crm_health.domain import FieldMeta, ObjectMeta
from crm_health.playbooks import PlaybookRule
from crm_health.profiling.tiering import build_field_tiering, tier_fields_for_object
from crm_health.rules.aggregate_runners import handle_aggregate_field_usage_check


def _meta_with_custom_fields() -> ObjectMeta:
    return ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[
            FieldMeta(api_name="Id", label="Id", data_type="id", nillable=False),
            FieldMeta(api_name="Name", label="Name", data_type="string", nillable=False),
            FieldMeta(api_name="Phone", label="Phone", data_type="phone", nillable=True),
            FieldMeta(api_name="LegacyNotes__c", label="Legacy", data_type="string", nillable=True, custom=True),
        ],
    )


def test_tier_required_fields_always_checked() -> None:
    client = MagicMock()
    client.query.return_value = [{"total_count": 100, "present_count": 100}]

    tiers = tier_fields_for_object(_meta_with_custom_fields(), set(), client, low_usage_threshold=0.01)
    assert tiers["Name"].tier == 1
    assert tiers["Name"].always_check is True


def test_tier_low_usage_field_classified_tier_3() -> None:
    def query_side_effect(soql: str):
        if "LegacyNotes__c" in soql:
            return [{"total_count": 1000, "present_count": 2}]
        return [{"total_count": 1000, "present_count": 900}]

    client = MagicMock()
    client.query.side_effect = query_side_effect

    tiers = tier_fields_for_object(_meta_with_custom_fields(), set(), client, low_usage_threshold=0.01)
    assert tiers["LegacyNotes__c"].tier == 3
    assert tiers["LegacyNotes__c"].population_ratio == pytest.approx(0.002)


def test_field_usage_check_emits_low_usage_findings() -> None:
    def query_side_effect(soql: str):
        if "LegacyNotes__c" in soql:
            return [{"total_count": 1000, "present_count": 2}]
        return [{"total_count": 1000, "present_count": 900}]

    client = MagicMock()
    client.query.side_effect = query_side_effect

    rule = PlaybookRule(
        id="USAGE_001",
        category="metadata_validation",
        dimension="metadata_validation",
        condition={
            "type": "field_usage_check",
            "params": {"objects": ["Account"], "min_population_ratio": 0.01},
        },
        severity="low",
        expected="Fields should be used or retired",
        recommendation="Remove unused fields",
        weight=0.5,
        enabled=True,
    )

    tiering = build_field_tiering({"Account": _meta_with_custom_fields()}, [], client, low_usage_threshold=0.01)
    ctx = MagicMock()
    ctx.client = client
    ctx.metadata = {"Account": _meta_with_custom_fields()}
    ctx.tiering = tiering

    from crm_health.rules.aggregate_runners import AggregateContext

    findings = handle_aggregate_field_usage_check(rule, AggregateContext(client=client, metadata=ctx.metadata, tiering=tiering))
    assert any(f.evidence.get("field") == "LegacyNotes__c" for f in findings)
