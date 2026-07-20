from __future__ import annotations

from typing import Any, Protocol

from crm_health.domain import ObjectMeta


class AggregateQueryClient(Protocol):
    """Minimal client surface for aggregate SOQL execution (mock-friendly)."""

    def query(self, soql: str) -> list[dict[str, Any]]: ...

    def count_records(self, object_api_name: str) -> int: ...

    def tooling_query(self, soql: str) -> list[dict[str, Any]]: ...


def escape_soql_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def count_pair_soql(object_api_name: str, field_api_name: str) -> str:
    """COUNT(Id) = total rows; COUNT(field) = non-null rows (Salesforce semantics)."""
    return f"SELECT COUNT(Id) total_count, COUNT({field_api_name}) present_count FROM {object_api_name}"


def stale_count_soql(object_api_name: str, stale_days: int) -> str:
    return (
        f"SELECT COUNT(Id) stale_count FROM {object_api_name} "
        f"WHERE LastModifiedDate < LAST_N_DAYS:{stale_days}"
    )


def orphan_lookup_count_soql(
    object_api_name: str,
    lookup_field: str,
    parent_object: str,
) -> str:
    return (
        f"SELECT COUNT(Id) orphan_count FROM {object_api_name} "
        f"WHERE {lookup_field} != null "
        f"AND {lookup_field} NOT IN (SELECT Id FROM {parent_object})"
    )


def picklist_distribution_soql(object_api_name: str, field_api_name: str) -> str:
    return (
        f"SELECT {field_api_name}, COUNT(Id) cnt FROM {object_api_name} "
        f"WHERE {field_api_name} != null GROUP BY {field_api_name} "
        f"ORDER BY COUNT(Id) DESC LIMIT 200"
    )


def vocabulary_distribution_soql(object_api_name: str, field_api_name: str) -> str:
    return picklist_distribution_soql(object_api_name, field_api_name)


def numeric_violation_count_soql(
    object_api_name: str,
    field_api_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
) -> str:
    violations: list[str] = []
    if min_value is not None:
        violations.append(f"{field_api_name} < {min_value}")
    if max_value is not None:
        violations.append(f"{field_api_name} > {max_value}")
    if not violations:
        return f"SELECT COUNT(Id) invalid_count FROM {object_api_name} WHERE {field_api_name} != null"
    where = f"{field_api_name} != null AND ({' OR '.join(violations)})"
    return f"SELECT COUNT(Id) invalid_count FROM {object_api_name} WHERE {where}"


def conditional_null_count_soql(object_api_name: str, field_api_name: str, filter_clause: str) -> str:
    return (
        f"SELECT COUNT(Id) total_count, COUNT({field_api_name}) present_count "
        f"FROM {object_api_name} WHERE {filter_clause}"
    )


def cross_field_violation_count_soql(object_api_name: str, violation_clause: str) -> str:
    return f"SELECT COUNT(Id) violation_count FROM {object_api_name} WHERE {violation_clause}"


def inactive_owner_count_soql(object_api_name: str) -> str:
    return (
        f"SELECT COUNT(Id) inactive_owner_count FROM {object_api_name} "
        f"WHERE OwnerId IN (SELECT Id FROM User WHERE IsActive = false)"
    )


def owner_concentration_soql(object_api_name: str) -> str:
    return (
        f"SELECT OwnerId, COUNT(Id) cnt FROM {object_api_name} "
        f"WHERE OwnerId != null GROUP BY OwnerId ORDER BY COUNT(Id) DESC LIMIT 1"
    )


def parse_violation_count(records: list[dict[str, Any]]) -> int:
    return parse_single_count(records, "violation_count")


def date_violation_count_soql(
    object_api_name: str,
    field_api_name: str,
    *,
    max_years_future: int | None = None,
    min_years_past: int | None = None,
) -> str:
    clauses: list[str] = [f"{field_api_name} != null"]
    if max_years_future is not None:
        clauses.append(f"{field_api_name} > NEXT_N_YEARS:{max_years_future}")
    if min_years_past is not None:
        clauses.append(f"{field_api_name} < LAST_N_YEARS:{min_years_past}")
    where = clauses[0]
    if len(clauses) > 1:
        where = f"{clauses[0]} AND ({' OR '.join(clauses[1:])})"
    return f"SELECT COUNT(Id) invalid_count FROM {object_api_name} WHERE {where}"


def invalid_email_count_soql(object_api_name: str, field_api_name: str = "Email") -> str:
    """
    Approximate malformed emails via SOQL LIKE (Salesforce has no regex in SOQL).
    Counts present values that do not look like local@domain.tld.
    """
    return (
        f"SELECT COUNT(Id) invalid_count FROM {object_api_name} "
        f"WHERE {field_api_name} != null "
        f"AND (NOT {field_api_name} LIKE '%@%.%')"
    )


def invalid_url_count_soql(object_api_name: str, field_api_name: str = "Website") -> str:
    """Approximate invalid URLs: present values that do not start with http(s):// or www."""
    return (
        f"SELECT COUNT(Id) invalid_count FROM {object_api_name} "
        f"WHERE {field_api_name} != null "
        f"AND (NOT {field_api_name} LIKE 'http%') "
        f"AND (NOT {field_api_name} LIKE 'https%') "
        f"AND (NOT {field_api_name} LIKE 'www.%')"
    )


def parse_count_pair(records: list[dict[str, Any]]) -> tuple[int, int]:
    if not records:
        return 0, 0
    row = records[0]
    total = int(row.get("total_count") or row.get("expr0") or 0)
    present = int(row.get("present_count") or row.get("expr1") or 0)
    return total, present


def parse_single_count(records: list[dict[str, Any]], key: str = "cnt") -> int:
    if not records:
        return 0
    row = records[0]
    for candidate in (key, "stale_count", "orphan_count", "cnt", "expr0"):
        if candidate in row and row[candidate] is not None:
            return int(row[candidate])
    return 0


def field_population_ratio(
    client: AggregateQueryClient,
    object_api_name: str,
    field_api_name: str,
) -> tuple[int, int, float]:
    records = client.query(count_pair_soql(object_api_name, field_api_name))
    total, present = parse_count_pair(records)
    ratio = present / total if total > 0 else 0.0
    return total, present, ratio


def picklist_field_names(meta: ObjectMeta) -> list[str]:
    return [f.api_name for f in meta.fields if f.picklist_values]


def resolve_field_value(row: dict[str, Any], field_api_name: str) -> Any:
    if field_api_name in row:
        return row[field_api_name]
    # GROUP BY rows may expose the field without alias
    for key, value in row.items():
        if key.lower() == field_api_name.lower():
            return value
    return None


def distribution_rows(records: list[dict[str, Any]], field_api_name: str) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for row in records:
        value = resolve_field_value(row, field_api_name)
        if value is None:
            continue
        count = int(row.get("cnt") or row.get("expr1") or row.get("expr0") or 0)
        out.append((str(value), count))
    return out
