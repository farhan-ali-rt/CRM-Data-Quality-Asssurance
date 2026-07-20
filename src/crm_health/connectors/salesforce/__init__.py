"""Salesforce connector implementation."""

from __future__ import annotations

from typing import Any

from crm_health.connectors.salesforce.auth import AuthProvider, build_auth_provider
from crm_health.connectors.salesforce.client import SalesforceClient
from crm_health.connectors.salesforce import metadata as sf_metadata
from crm_health.connectors.salesforce import sampling as sf_sampling
from crm_health.connectors.salesforce.governance import (
    query_duplicate_rule_status,
    query_entity_sharing_models,
    query_profile_and_user_counts,
)
from crm_health.domain import ConnectionProfile, ObjectMeta, SamplingConfig


class SalesforceConnector:
    """Salesforce-backed CrmConnector. Auth is pluggable (client_credentials / refresh_token / jwt stub)."""

    def __init__(self, profile: ConnectionProfile, auth_provider: AuthProvider | None = None) -> None:
        if profile.crm_type.lower() != "salesforce":
            raise ValueError(f"Expected crm_type=salesforce, got {profile.crm_type}")
        self.profile = profile
        self._auth = auth_provider or build_auth_provider(profile.auth)
        self._client = SalesforceClient(self._auth, api_version=profile.api_version)

    def authenticate(self) -> None:
        self._client.authenticate()

    def list_objects(self) -> list[str]:
        return sf_metadata.list_queryable_objects(self._client)

    def describe_object(self, object_api_name: str) -> ObjectMeta:
        return sf_metadata.describe_object(self._client, object_api_name)

    def query(self, soql: str) -> list[dict[str, Any]]:
        return self._client.query(soql)

    def count_records(self, object_api_name: str) -> int:
        return sf_sampling.count_records(self._client, object_api_name)

    def tooling_query(self, soql: str) -> list[dict[str, Any]]:
        return self._client.tooling_query(soql)

    def duplicate_rule_status(self) -> dict[str, dict[str, Any]] | None:
        return query_duplicate_rule_status(self._client)

    def entity_sharing_models(self, object_names: list[str]) -> dict[str, str] | None:
        return query_entity_sharing_models(self._client, object_names)

    def profile_and_user_counts(self) -> tuple[int, int] | None:
        return query_profile_and_user_counts(self._client)

    def sample_object(
        self,
        meta: ObjectMeta,
        sampling: SamplingConfig | None = None,
        preferred_fields: list[str] | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        cfg = sampling or self.profile.sampling
        return sf_sampling.sample_records(self._client, meta, cfg, preferred_fields)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> SalesforceConnector:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
