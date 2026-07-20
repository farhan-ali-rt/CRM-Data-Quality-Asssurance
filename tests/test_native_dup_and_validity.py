from __future__ import annotations

from unittest.mock import MagicMock

from crm_health.domain import FieldMeta, ObjectMeta
from crm_health.playbooks import PlaybookRule
from crm_health.rules.aggregate_runners import (
    AggregateContext,
    handle_aggregate_numeric_range,
    handle_native_dup_rule_status,
)


def test_native_dup_rule_status_flags_missing_rules() -> None:
    rule = PlaybookRule(
        id="DUP_GOV",
        category="data_quality",
        dimension="uniqueness",
        condition={
            "type": "native_dup_rule_status",
            "params": {"objects": ["Account", "Contact", "Lead"], "require_active": True},
        },
        severity="high",
        expected="Duplicate rules enabled",
        recommendation="Enable duplicate rules",
        weight=1.0,
        enabled=True,
    )
    ctx = AggregateContext(
        client=MagicMock(),
        duplicate_rule_status={
            "Account": {"active_rules": 1, "inactive_rules": 0, "rule_names": ["Standard_Account"]},
            "Contact": {"active_rules": 0, "inactive_rules": 1, "rule_names": ["Standard_Contact"]},
        },
    )
    findings = handle_native_dup_rule_status(rule, ctx)
    objects = {f.object_api_name for f in findings}
    assert "Contact" in objects
    assert "Lead" in objects
    assert "Account" not in objects


def test_numeric_range_aggregate_fires() -> None:
    client = MagicMock()
    client.count_records.return_value = 100
    client.query.return_value = [{"invalid_count": 10}]

    rule = PlaybookRule(
        id="NUM",
        category="data_quality",
        dimension="validity",
        condition={
            "type": "numeric_range",
            "params": {
                "object": "Opportunity",
                "field": "Amount",
                "min_value": 0,
                "max_invalid_ratio": 0.0,
            },
        },
        severity="high",
        expected="Amount >= 0",
        recommendation="Fix amounts",
        weight=1.0,
        enabled=True,
    )
    meta = ObjectMeta(
        api_name="Opportunity",
        label="Opportunity",
        fields=[FieldMeta(api_name="Amount", label="Amount", data_type="currency")],
    )
    ctx = AggregateContext(client=client, metadata={"Opportunity": meta})
    findings = handle_aggregate_numeric_range(rule, ctx)
    assert len(findings) == 1
    assert findings[0].evidence["invalid_count"] == 10
