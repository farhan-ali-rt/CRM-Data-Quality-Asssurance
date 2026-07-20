from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from crm_health.domain import ObjectMeta


@runtime_checkable
class CrmConnector(Protocol):
    """Common connector contract. CRM-specific logic stays behind this interface."""

    def authenticate(self) -> None:
        """Obtain access token / session."""

    def list_objects(self) -> list[str]:
        """Queryable object API names available to this connection."""

    def describe_object(self, object_api_name: str) -> ObjectMeta:
        """Field-level metadata needed for DQ (types, picklists, lookups)."""

    def query(self, soql: str) -> list[dict[str, Any]]:
        """Execute a read-only query; returns record dicts (ephemeral)."""

    def count_records(self, object_api_name: str) -> int:
        """Approximate or exact record count for sampling strategy."""
