from __future__ import annotations

import logging
from typing import Any

from crm_health.connectors.salesforce.client import SalesforceClient

logger = logging.getLogger(__name__)


def query_duplicate_rule_status(client: SalesforceClient) -> dict[str, dict[str, Any]] | None:
    """
    Return per-object duplicate-rule governance status from Tooling API.
    Keys are SObjectType API names (e.g. Account, Lead).
    Returns None when Tooling API is unavailable.

    Permission dependency: querying DuplicateRule via Tooling API requires
    Tooling API access (typically View Setup and Configuration / Modify Metadata-
    equivalent rights). When access is missing, callers must treat the result as
    *inconclusive* (not a silent pass / not a false "healthy" signal).
    """
    # Tooling API / Modify Metadata-equivalent access required. On failure return
    # None so the rule runner emits an explicit "could not verify" finding.
    soql = (
        "SELECT Id, DeveloperName, SobjectType, IsActive "
        "FROM DuplicateRule"
    )
    try:
        records = client.tooling_query(soql)
    except Exception as exc:  # noqa: BLE001 — org may block Tooling API
        logger.warning("Could not query DuplicateRule via Tooling API: %s", exc)
        return None

    by_object: dict[str, dict[str, Any]] = {}
    for row in records:
        obj = str(row.get("SobjectType") or "")
        if not obj:
            continue
        entry = by_object.setdefault(
            obj,
            {"active_rules": 0, "inactive_rules": 0, "rule_names": []},
        )
        name = str(row.get("DeveloperName") or row.get("Id") or "")
        if row.get("IsActive"):
            entry["active_rules"] += 1
        else:
            entry["inactive_rules"] += 1
        entry["rule_names"].append(name)
    return by_object


def query_entity_sharing_models(
    client: SalesforceClient, object_names: list[str],
) -> dict[str, str] | None:
    """Return object API name -> InternalSharingModel (OWD) via Tooling API."""
    if not object_names:
        return {}
    names = ", ".join(f"'{n}'" for n in object_names)
    soql = (
        "SELECT QualifiedApiName, InternalSharingModel "
        f"FROM EntityDefinition WHERE QualifiedApiName IN ({names})"
    )
    try:
        records = client.tooling_query(soql)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not query EntityDefinition sharing models: %s", exc)
        return None
    return {
        str(row.get("QualifiedApiName") or ""): str(row.get("InternalSharingModel") or "")
        for row in records
        if row.get("QualifiedApiName")
    }


def query_profile_and_user_counts(client: SalesforceClient) -> tuple[int, int] | None:
    """Return (active_user_count, profile_count) for permission sprawl checks."""
    try:
        user_rows = client.query("SELECT COUNT(Id) user_count FROM User WHERE IsActive = true")
        profile_rows = client.tooling_query("SELECT COUNT(Id) profile_count FROM Profile")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not query user/profile counts: %s", exc)
        return None
    user_count = int((user_rows[0] if user_rows else {}).get("user_count") or 0)
    profile_count = int((profile_rows[0] if profile_rows else {}).get("profile_count") or 0)
    return user_count, profile_count

