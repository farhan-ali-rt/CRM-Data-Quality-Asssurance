from __future__ import annotations

import pytest

from crm_health.domain import AssessmentReport, Finding
from crm_health.reasoning import (
    NoOpReasoningProvider,
    ReasoningContext,
    apply_reasoning,
    build_reasoning_provider,
)


def _sample_finding(rule_id: str = "R1") -> Finding:
    return Finding(
        rule_id=rule_id,
        category="data_quality",
        dimension="completeness",
        severity="high",
        object_api_name="Account",
        message="test message",
        expected="expected",
        recommendation="recommendation",
        evidence={"k": 1},
        weight=1.0,
    )


def test_noop_provider_passes_findings_unchanged() -> None:
    findings = [_sample_finding("A"), _sample_finding("B")]
    provider = NoOpReasoningProvider()
    result = provider.reason(
        ReasoningContext(
            connection_id="sf-test",
            playbook_ids=["pb-1"],
            profiles=[],
            findings=findings,
        )
    )
    assert result.provider_id == "noop"
    assert len(result.findings) == 2
    assert result.findings[0].rule_id == "A"
    assert result.findings[0].message == "test message"
    assert result.findings is not findings  # defensive copy


def test_build_reasoning_provider_defaults_to_noop() -> None:
    provider = build_reasoning_provider(None)
    assert isinstance(provider, NoOpReasoningProvider)
    assert provider.provider_id == "noop"


def test_build_reasoning_provider_rejects_unknown() -> None:
    with pytest.raises(ValueError, match="Unsupported reasoning provider"):
        build_reasoning_provider("anthropic")


def test_apply_reasoning_sets_provider_on_report() -> None:
    report = AssessmentReport(
        connection_id="sf-test",
        playbook_ids=["generic-data-quality-v1"],
        profiles=[],
        findings=[_sample_finding()],
    )
    enriched = apply_reasoning(report, NoOpReasoningProvider())
    assert enriched.reasoning_provider == "noop"
    assert len(enriched.findings) == 1
    assert enriched.findings[0].rule_id == "R1"


def test_assessment_without_reasoning_omits_provider_field() -> None:
    from unittest.mock import MagicMock, patch

    from crm_health.assess import run_assessment
    from crm_health.domain import AuthConfig, ConnectionProfile, FieldMeta, ObjectMeta, SamplingConfig

    profile = ConnectionProfile(
        id="sf-mock",
        crm_type="salesforce",
        auth=AuthConfig(
            type="client_credentials",
            login_url="https://login.salesforce.com",
            client_id_env="SF_CLIENT_ID",
            client_secret_env="SF_CLIENT_SECRET",
        ),
        objects=["Account"],
        sampling=SamplingConfig(max_records=100, small_object_threshold=50, max_concurrent_objects=1),
    )
    meta = ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[FieldMeta(api_name="Id", label="Id", data_type="id", nillable=False)],
    )
    mock_connector = MagicMock()
    mock_connector.profile = profile
    mock_connector.__enter__.return_value = mock_connector
    mock_connector.__exit__.return_value = None
    mock_connector.describe_object.return_value = meta
    mock_connector.sample_object.return_value = ([], "full_scan")
    mock_connector.duplicate_rule_status.return_value = {}
    mock_connector.entity_sharing_models.return_value = {}
    mock_connector.profile_and_user_counts.return_value = (1, 1)
    mock_connector.count_records.return_value = 0
    mock_connector.query.return_value = [{"total_count": 0, "present_count": 0}]

    with patch("crm_health.assess.SalesforceConnector", return_value=mock_connector):
        without = run_assessment(profile, ["generic/data_quality_v1"], reasoning_provider=None)
        with_noop = run_assessment(profile, ["generic/data_quality_v1"], reasoning_provider="noop")

    assert without.reasoning_provider is None
    assert "reasoning_provider" not in without.to_dict()
    assert with_noop.reasoning_provider == "noop"
    assert without.findings == with_noop.findings
