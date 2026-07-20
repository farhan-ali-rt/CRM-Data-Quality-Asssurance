from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from crm_health.domain import FieldMeta, ObjectMeta
from crm_health.playbooks import PlaybookRule
from crm_health.rules.aggregate import (
    count_pair_soql,
    orphan_lookup_count_soql,
    picklist_distribution_soql,
    stale_count_soql,
)
from crm_health.rules.aggregate_runners import (
    AggregateContext,
    evaluate_aggregate_rules,
    handle_aggregate_field_null_ratio,
    handle_aggregate_orphan_lookup,
    handle_aggregate_picklist_value_invalid,
    handle_aggregate_stale_records,
)


def _rule(rule_id: str, cond_type: str, params: dict) -> PlaybookRule:
    return PlaybookRule(
        id=rule_id,
        category="data_quality",
        dimension="completeness",
        condition={"type": cond_type, "params": params},
        severity="high",
        expected="expected",
        recommendation="recommendation",
        weight=1.0,
        enabled=True,
    )


def _account_meta() -> ObjectMeta:
    return ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[
            FieldMeta(api_name="Id", label="Id", data_type="id", nillable=False),
            FieldMeta(api_name="Name", label="Name", data_type="string"),
            FieldMeta(
                api_name="Industry",
                label="Industry",
                data_type="picklist",
                picklist_values=["Technology", "Finance"],
            ),
        ],
    )


def test_count_pair_soql_shape() -> None:
    soql = count_pair_soql("Account", "Name")
    assert "COUNT(Id) total_count" in soql
    assert "COUNT(Name) present_count" in soql
    assert soql.endswith("FROM Account")


def test_aggregate_field_null_ratio_fires_on_high_missing() -> None:
    client = MagicMock()
    client.query.return_value = [{"total_count": 100, "present_count": 70}]

    rule = _rule(
        "T1",
        "field_null_ratio",
        {
            "objects": ["Account"],
            "fields": {"Account": ["Name"]},
            "max_null_ratio": 0.2,
        },
    )
    ctx = AggregateContext(client=client, metadata={"Account": _account_meta()})
    findings = handle_aggregate_field_null_ratio(rule, ctx)

    assert len(findings) == 1
    assert findings[0].rule_id == "T1"
    assert findings[0].evidence["missing_count"] == 30
    assert findings[0].evidence["execution"] == "aggregate_soql"
    client.query.assert_called_once()


def test_aggregate_field_null_ratio_passes_when_within_threshold() -> None:
    client = MagicMock()
    client.query.return_value = [{"total_count": 100, "present_count": 95}]

    rule = _rule(
        "T2",
        "field_null_ratio",
        {
            "objects": ["Account"],
            "fields": {"Account": ["Name"]},
            "max_null_ratio": 0.2,
        },
    )
    ctx = AggregateContext(client=client, metadata={"Account": _account_meta()})
    assert handle_aggregate_field_null_ratio(rule, ctx) == []


def test_aggregate_picklist_invalid_detects_bad_values() -> None:
    client = MagicMock()
    client.query.return_value = [
        {"Industry": "Technology", "cnt": 80},
        {"Industry": "LegacyValue", "cnt": 20},
    ]

    rule = _rule(
        "T3",
        "picklist_value_invalid",
        {
            "objects": ["Account"],
            "fields": ["Industry"],
            "max_invalid_ratio": 0.05,
        },
    )
    rule.dimension = "validity"
    ctx = AggregateContext(client=client, metadata={"Account": _account_meta()})
    findings = handle_aggregate_picklist_value_invalid(rule, ctx)

    assert len(findings) == 1
    assert "LegacyValue" in findings[0].evidence["invalid_value_examples"]
    soql = client.query.call_args[0][0]
    assert "GROUP BY Industry" in soql


def test_aggregate_orphan_lookup_uses_subquery_pattern() -> None:
    client = MagicMock()
    client.count_records.return_value = 50
    client.query.return_value = [{"orphan_count": 5}]

    rule = _rule(
        "T4",
        "orphan_lookup",
        {
            "object": "Contact",
            "lookup_field": "AccountId",
            "parent_object": "Account",
            "max_orphan_ratio": 0.0,
        },
    )
    rule.dimension = "referential_integrity"
    ctx = AggregateContext(client=client, metadata={})
    findings = handle_aggregate_orphan_lookup(rule, ctx)

    assert len(findings) == 1
    assert findings[0].evidence["orphan_count"] == 5
    soql = client.query.call_args[0][0]
    assert orphan_lookup_count_soql("Contact", "AccountId", "Account") == soql


def test_aggregate_stale_records() -> None:
    client = MagicMock()
    client.count_records.return_value = 200
    client.query.return_value = [{"stale_count": 100}]

    rule = _rule(
        "T5",
        "stale_records",
        {
            "objects": ["Account"],
            "stale_days": 365,
            "max_stale_ratio": 0.4,
        },
    )
    rule.dimension = "timeliness"
    ctx = AggregateContext(client=client, metadata={"Account": _account_meta()})
    findings = handle_aggregate_stale_records(rule, ctx)

    assert len(findings) == 1
    assert findings[0].evidence["stale_ratio"] == 0.5
    soql = client.query.call_args[0][0]
    assert stale_count_soql("Account", 365) == soql


def test_evaluate_aggregate_rules_skips_row_sample_types() -> None:
    client = MagicMock()
    client.query.return_value = [{"total_count": 10, "present_count": 10}]
    client.count_records.return_value = 10

    rules = [
        _rule(
            "AGG",
            "field_null_ratio",
            {"objects": ["Account"], "fields": {"Account": ["Name"]}, "max_null_ratio": 0.5},
        ),
        _rule(
            "SAMPLE",
            "exact_duplicate_keys",
            {"object": "Account", "key_fields": ["Name"], "max_duplicate_groups": 0},
        ),
    ]
    ctx = AggregateContext(client=client, metadata={"Account": _account_meta()})
    findings = evaluate_aggregate_rules(rules, ctx)
    assert all(f.rule_id == "AGG" for f in findings)


def test_picklist_distribution_soql_includes_group_by() -> None:
    soql = picklist_distribution_soql("Opportunity", "StageName")
    assert "GROUP BY StageName" in soql
    assert "FROM Opportunity" in soql


def test_aggregate_email_format_invalid() -> None:
    from crm_health.rules.aggregate_runners import handle_aggregate_email_format_invalid

    client = MagicMock()
    client.count_records.return_value = 100

    def query_side_effect(soql: str):
        if "present_count" in soql:
            return [{"total_count": 100, "present_count": 80}]
        if "invalid_count" in soql:
            return [{"invalid_count": 10}]
        return []

    client.query.side_effect = query_side_effect
    rule = _rule(
        "EMAIL",
        "email_format_invalid",
        {"objects": ["Contact"], "fields": ["Email"], "max_invalid_ratio": 0.05},
    )
    rule.dimension = "validity"
    meta = ObjectMeta(
        api_name="Contact",
        label="Contact",
        fields=[FieldMeta(api_name="Email", label="Email", data_type="email")],
    )
    findings = handle_aggregate_email_format_invalid(
        rule, AggregateContext(client=client, metadata={"Contact": meta})
    )
    assert len(findings) == 1
    assert findings[0].evidence["execution"] == "aggregate_soql"
    assert "LIKE" in findings[0].evidence["heuristic"]


def test_aggregate_url_format_invalid() -> None:
    from crm_health.rules.aggregate_runners import handle_aggregate_url_format_invalid

    client = MagicMock()
    client.count_records.return_value = 50

    def query_side_effect(soql: str):
        if "present_count" in soql:
            return [{"total_count": 50, "present_count": 40}]
        if "invalid_count" in soql:
            return [{"invalid_count": 8}]
        return []

    client.query.side_effect = query_side_effect
    rule = _rule(
        "URL",
        "url_format_invalid",
        {"objects": ["Account"], "fields": ["Website"], "max_invalid_ratio": 0.1},
    )
    rule.dimension = "validity"
    meta = ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[FieldMeta(api_name="Website", label="Website", data_type="url")],
    )
    findings = handle_aggregate_url_format_invalid(
        rule, AggregateContext(client=client, metadata={"Account": meta})
    )
    assert len(findings) == 1
    assert findings[0].evidence["invalid_count"] == 8


def test_native_dup_inconclusive_when_tooling_unavailable() -> None:
    from crm_health.rules.aggregate_runners import handle_native_dup_rule_status

    rule = _rule(
        "DUP",
        "native_dup_rule_status",
        {"objects": ["Account"], "require_active": True},
    )
    rule.dimension = "uniqueness"
    findings = handle_native_dup_rule_status(
        rule, AggregateContext(client=MagicMock(), duplicate_rule_status=None)
    )
    assert len(findings) == 1
    assert findings[0].evidence.get("verification_status") == "inconclusive"
    assert "inconclusive" in findings[0].message.lower() or "could not verify" in findings[0].message.lower()
