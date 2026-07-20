from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from crm_health.config import project_root
from crm_health.domain import FieldMeta, FieldProfile, ObjectMeta, ObjectProfile
from crm_health.playbooks import load_playbook_file, load_playbooks, merge_rules, validate_playbook_dict
from crm_health.profiling import discard_rows, profile_object
from crm_health.rules import evaluate_rules


def test_project_layout_exists() -> None:
    root = project_root()
    assert (root / "playbooks" / "schema" / "playbook.schema.json").exists()
    assert (root / "playbooks" / "generic" / "data_quality_v1.yml").exists()
    assert (root / "playbooks" / "salesforce" / "data_quality_v1.yml").exists()
    assert (root / "configs" / "connections.example.yaml").exists()


def test_playbooks_validate_against_schema() -> None:
    playbooks = load_playbooks(["generic/data_quality_v1", "salesforce/data_quality_v1"])
    assert len(playbooks) == 2
    assert playbooks[0].layer == "generic"
    assert playbooks[1].layer == "salesforce"
    rules = merge_rules(playbooks)
    assert any(r.id == "DQ_COMPLETENESS_001" for r in rules)
    assert any(r.id == "SF_DQ_REF_CONTACT_ACCOUNT_001" for r in rules)
    assert any(r.id == "SF_DQ_NATIVE_DUP_RULE_STATUS_001" for r in rules)
    sf_rules = [r for r in playbooks[1].rules if r.enabled]
    assert len(sf_rules) >= 35
    # Schema supports all 12 modules; enabled SF rules cover core modules.
    # business_rules lives as a disabled template in SF YAML (+ company examples).
    sf_dimensions = {r.dimension for r in sf_rules}
    for dim in (
        "completeness",
        "validity",
        "consistency",
        "accuracy",
        "uniqueness",
        "referential_integrity",
        "standardization",
        "metadata_validation",
        "governance_ownership",
        "security_compliance",
        "timeliness",
    ):
        assert dim in sf_dimensions, f"missing dimension {dim}"
    assert any(r.dimension == "business_rules" and not r.enabled for r in playbooks[1].rules)


def test_invalid_playbook_fails_schema() -> None:
    bad = {
        "apiVersion": "crm-health/v1",
        "kind": "Playbook",
        "metadata": {
            "id": "bad",
            "name": "Bad",
            "layer": "generic",
            "version": "1.0.0",
        },
        "rules": [
            {
                "id": "X",
                "category": "not_a_real_category",
                "condition": {"type": "field_null_ratio"},
                "severity": "high",
                "expected": "x",
                "recommendation": "y",
            }
        ],
    }
    with pytest.raises(Exception):
        validate_playbook_dict(bad)


def test_profile_and_completeness_rule() -> None:
    meta = ObjectMeta(
        api_name="Account",
        label="Account",
        fields=[
            FieldMeta(api_name="Id", label="Id", data_type="id", nillable=False),
            FieldMeta(api_name="Name", label="Name", data_type="string"),
            FieldMeta(api_name="Phone", label="Phone", data_type="phone"),
            FieldMeta(api_name="Website", label="Website", data_type="url"),
            FieldMeta(api_name="LastModifiedDate", label="Last Modified", data_type="datetime"),
        ],
    )
    rows = [
        {
            "Id": "001A",
            "Name": "Acme",
            "Phone": "555-0100",
            "Website": "https://acme.example",
            "LastModifiedDate": "2026-01-01T00:00:00.000+0000",
        },
        {
            "Id": "001B",
            "Name": "Acme",
            "Phone": None,
            "Website": "https://acme.example",
            "LastModifiedDate": "2020-01-01T00:00:00.000+0000",
        },
        {
            "Id": "001C",
            "Name": "",
            "Phone": "bad",
            "Website": "not-a-url",
            "LastModifiedDate": "2019-01-01T00:00:00.000+0000",
        },
    ]
    profile = profile_object(
        meta,
        rows,
        strategy="full_scan",
        stale_days=365,
        duplicate_key_fields=["Name", "Website"],
    )
    discard_rows(rows)
    assert rows == []
    assert profile.sample_size == 3
    assert profile.fields["Phone"].null_count == 1
    assert profile.fields["Website"].invalid_format_count >= 1
    assert profile.extras["duplicate_group_count"] >= 1

    pb = load_playbook_file(
        project_root() / "playbooks" / "generic" / "data_quality_v1.yml",
        validate=True,
    )
    findings = evaluate_rules(pb.enabled_rules, {"Account": profile})
    rule_ids = {f.rule_id for f in findings}
    assert "DQ_UNIQUENESS_001" in rule_ids or "DQ_COMPLETENESS_001" in rule_ids or "DQ_VALIDITY_URL_001" in rule_ids


def test_connections_example_parses() -> None:
    from crm_health.config import load_connections_file

    path = project_root() / "configs" / "connections.example.yaml"
    conns = load_connections_file(path)
    assert conns[0].id == "sf-dev-sandbox"
    assert conns[0].auth.type == "client_credentials"


def test_auth_provider_factory() -> None:
    from crm_health.connectors.salesforce.auth import (
        ClientCredentialsAuth,
        JwtBearerAuth,
        RefreshTokenAuth,
        build_auth_provider,
    )
    from crm_health.domain import AuthConfig

    cc = build_auth_provider(
        AuthConfig(
            type="client_credentials",
            login_url="https://login.salesforce.com",
            client_id_env="SF_CLIENT_ID",
            client_secret_env="SF_CLIENT_SECRET",
        )
    )
    assert isinstance(cc, ClientCredentialsAuth)

    rt = build_auth_provider(
        AuthConfig(
            type="refresh_token",
            login_url="https://login.salesforce.com",
            client_id_env="SF_CLIENT_ID",
            client_secret_env="SF_CLIENT_SECRET",
            refresh_token_env="SF_REFRESH_TOKEN",
        )
    )
    assert isinstance(rt, RefreshTokenAuth)

    jwt = build_auth_provider(
        AuthConfig(
            type="jwt",
            login_url="https://login.salesforce.com",
            client_id_env="SF_CLIENT_ID",
            client_secret_env="SF_CLIENT_SECRET",
        )
    )
    assert isinstance(jwt, JwtBearerAuth)
    with pytest.raises(NotImplementedError):
        jwt.authenticate()
