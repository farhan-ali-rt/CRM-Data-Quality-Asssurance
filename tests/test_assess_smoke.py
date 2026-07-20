from __future__ import annotations

from unittest.mock import MagicMock, patch

from crm_health.assess import run_assessment
from crm_health.domain import (
    AuthConfig,
    ConnectionProfile,
    FieldMeta,
    ObjectMeta,
    SamplingConfig,
)


def _account_meta() -> ObjectMeta:
    return ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[
            FieldMeta(api_name="Id", label="Id", data_type="id", nillable=False),
            FieldMeta(api_name="Name", label="Name", data_type="string"),
            FieldMeta(api_name="Phone", label="Phone", data_type="phone"),
            FieldMeta(api_name="Website", label="Website", data_type="url"),
            FieldMeta(api_name="BillingCountry", label="Billing Country", data_type="string"),
            FieldMeta(api_name="LastModifiedDate", label="Last Modified", data_type="datetime"),
        ],
    )


def _mock_query(soql: str) -> list[dict]:
    if "total_count" in soql and "present_count" in soql:
        return [{"total_count": 2, "present_count": 2}]
    if "stale_count" in soql:
        return [{"stale_count": 1}]
    if "GROUP BY BillingCountry" in soql:
        return [{"BillingCountry": "US", "cnt": 1}, {"BillingCountry": "USA", "cnt": 1}]
    if "SELECT Id FROM" in soql:
        return [{"Id": "001A"}, {"Id": "001B"}]
    return []


def test_run_assessment_smoke_with_mocked_connector() -> None:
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

    rows = [
        {
            "Id": "001A",
            "Name": "Acme",
            "Phone": "555-0100",
            "Website": "https://acme.example",
            "BillingCountry": "US",
            "LastModifiedDate": "2026-06-01T00:00:00.000+00:00",
        },
        {
            "Id": "001B",
            "Name": "Beta",
            "Phone": None,
            "Website": "https://beta.example",
            "BillingCountry": "USA",
            "LastModifiedDate": "2018-01-01T00:00:00.000+00:00",
        },
    ]

    mock_connector = MagicMock()
    mock_connector.profile = profile
    mock_connector.__enter__.return_value = mock_connector
    mock_connector.__exit__.return_value = None
    mock_connector.describe_object.return_value = _account_meta()
    mock_connector.sample_object.return_value = (list(rows), "full_scan")
    mock_connector.query.side_effect = lambda soql: _mock_query(soql)
    mock_connector.count_records.return_value = 2
    mock_connector.duplicate_rule_status.return_value = {
        "Account": {"active_rules": 1, "inactive_rules": 0, "rule_names": ["Standard"]},
    }
    mock_connector.entity_sharing_models.return_value = {"Account": "Private"}
    mock_connector.profile_and_user_counts.return_value = (10, 5)

    with patch("crm_health.assess.SalesforceConnector", return_value=mock_connector):
        report = run_assessment(profile, ["generic/data_quality_v1"])

    assert report.status == "complete"
    assert report.connection_id == "sf-mock"
    assert len(report.profiles) == 1
    assert report.profiles[0].object_api_name == "Account"
    payload = report.to_dict()
    assert "findings" in payload
    assert "profiles" in payload
    mock_connector.authenticate.assert_called_once()
