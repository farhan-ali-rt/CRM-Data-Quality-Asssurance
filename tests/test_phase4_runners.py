from __future__ import annotations

from unittest.mock import MagicMock

from crm_health.domain import FieldMeta, ObjectMeta
from crm_health.playbooks import PlaybookRule
from crm_health.profiling.tiering import FieldTierInfo, FieldTieringResult
from crm_health.rules.aggregate_runners import (
    AggregateContext,
    handle_aggregate_conditional_null_ratio,
    handle_aggregate_cross_field_rule,
    handle_metadata_field_check,
)


def test_conditional_null_ratio_fires() -> None:
    client = MagicMock()
    client.query.return_value = [{"total_count": 10, "present_count": 8}]

    rule = PlaybookRule(
        id="COND",
        category="data_quality",
        dimension="business_rules",
        condition={
            "type": "conditional_null_ratio",
            "params": {
                "object": "Opportunity",
                "field": "Amount",
                "filter": "StageName = 'Closed Won'",
                "max_null_ratio": 0.0,
            },
        },
        severity="high",
        expected="x",
        recommendation="y",
        weight=1.0,
        enabled=True,
    )
    meta = ObjectMeta(
        api_name="Opportunity",
        label="Opportunity",
        fields=[FieldMeta(api_name="Amount", label="Amount", data_type="currency")],
    )
    ctx = AggregateContext(client=client, metadata={"Opportunity": meta})
    findings = handle_aggregate_conditional_null_ratio(rule, ctx)
    assert len(findings) == 1
    assert findings[0].evidence["null_ratio"] == 0.2


def test_cross_field_rule_fires() -> None:
    client = MagicMock()
    client.count_records.return_value = 100
    client.query.return_value = [{"violation_count": 5}]

    rule = PlaybookRule(
        id="XFIELD",
        category="data_quality",
        dimension="accuracy",
        condition={
            "type": "cross_field_rule",
            "params": {
                "object": "Opportunity",
                "violation": "StageName = 'Closed Won' AND Amount <= 0",
                "max_violation_ratio": 0.02,
            },
        },
        severity="high",
        expected="x",
        recommendation="y",
        weight=1.0,
        enabled=True,
    )
    ctx = AggregateContext(client=client, metadata={"Opportunity": ObjectMeta("Opportunity", "Opportunity", [])})
    findings = handle_aggregate_cross_field_rule(rule, ctx)
    assert len(findings) == 1


def test_metadata_field_check_custom_descriptions() -> None:
    rule = PlaybookRule(
        id="META",
        category="metadata",
        dimension="metadata_validation",
        condition={
            "type": "metadata_field_check",
            "params": {"objects": ["Account"], "custom_only": True, "max_missing_description_ratio": 0.5},
        },
        severity="medium",
        expected="x",
        recommendation="y",
        weight=1.0,
        enabled=True,
    )
    meta = ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[
            FieldMeta(api_name="Name", label="Name", data_type="string", custom=False, description="std"),
            FieldMeta(api_name="Legacy__c", label="Legacy", data_type="string", custom=True),
        ],
    )
    ctx = AggregateContext(client=MagicMock(), metadata={"Account": meta})
    findings = handle_metadata_field_check(rule, ctx)
    assert len(findings) == 1
    assert "Legacy__c" in findings[0].evidence["examples"]


def test_field_usage_check_skips_standard_fields() -> None:
    from crm_health.rules.aggregate_runners import handle_aggregate_field_usage_check

    tiering = FieldTieringResult(
        by_object={
            "Account": {
                "MasterRecordId": FieldTierInfo(tier=3, always_check=False, population_ratio=0.0, reason="low"),
                "Custom__c": FieldTierInfo(tier=3, always_check=False, population_ratio=0.0, reason="low"),
            }
        }
    )
    meta = ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[
            FieldMeta(api_name="MasterRecordId", label="Master", data_type="reference", custom=False),
            FieldMeta(api_name="Custom__c", label="Custom", data_type="string", custom=True),
        ],
    )
    rule = PlaybookRule(
        id="USAGE",
        category="metadata",
        dimension="metadata_validation",
        condition={
            "type": "field_usage_check",
            "params": {"objects": ["Account"], "custom_only": True, "min_population_ratio": 0.01},
        },
        severity="low",
        expected="x",
        recommendation="y",
        weight=0.5,
        enabled=True,
    )
    ctx = AggregateContext(client=MagicMock(), metadata={"Account": meta}, tiering=tiering)
    findings = handle_aggregate_field_usage_check(rule, ctx)
    assert len(findings) == 1
    assert findings[0].evidence["field"] == "Custom__c"
