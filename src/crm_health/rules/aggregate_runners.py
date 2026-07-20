from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from crm_health.domain import FieldMeta, Finding, ObjectMeta
from crm_health.playbooks import PlaybookRule
from crm_health.profiling import COUNTRY_CANONICAL

if TYPE_CHECKING:
    from crm_health.profiling.tiering import FieldTieringResult
from crm_health.rules.aggregate import (
    AggregateQueryClient,
    conditional_null_count_soql,
    count_pair_soql,
    cross_field_violation_count_soql,
    date_violation_count_soql,
    distribution_rows,
    field_population_ratio,
    inactive_owner_count_soql,
    invalid_email_count_soql,
    invalid_url_count_soql,
    numeric_violation_count_soql,
    orphan_lookup_count_soql,
    owner_concentration_soql,
    parse_count_pair,
    parse_single_count,
    parse_violation_count,
    picklist_distribution_soql,
    picklist_field_names,
    stale_count_soql,
    vocabulary_distribution_soql,
)

AggregateRuleHandler = Callable[[PlaybookRule, "AggregateContext"], list[Finding]]


@dataclass
class AggregateContext:
    """Execution context for aggregate SOQL rule runners."""

    client: AggregateQueryClient
    metadata: dict[str, ObjectMeta] = field(default_factory=dict)
    tiering: FieldTieringResult | None = None
    duplicate_rule_status: dict[str, dict[str, Any]] | None = None
    entity_sharing_models: dict[str, str] | None = None
    profile_user_counts: tuple[int, int] | None = None


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _finding(
    rule: PlaybookRule,
    object_api_name: str | None,
    message: str,
    evidence: dict[str, Any],
) -> Finding:
    return Finding(
        rule_id=rule.id,
        category=rule.category,
        dimension=rule.dimension,
        severity=rule.severity,
        object_api_name=object_api_name,
        message=message,
        expected=rule.expected,
        recommendation=rule.recommendation,
        evidence=evidence,
        weight=rule.weight,
    )


def handle_aggregate_field_null_ratio(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    fields_map: dict[str, list[str]] = params.get("fields") or {}
    max_null_ratio = float(params.get("max_null_ratio", 0.2))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        field_names = fields_map.get(obj) or fields_map.get("*") or []
        for field_name in field_names:
            if not _field_is_checkable(meta, field_name, ctx):
                continue
            records = ctx.client.query(count_pair_soql(obj, field_name))
            total, present = parse_count_pair(records)
            if total <= 0:
                continue
            missing = total - present
            ratio = _ratio(missing, total)
            if ratio > max_null_ratio:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} missing ratio {ratio:.1%} exceeds {max_null_ratio:.0%} (aggregate)",
                        {
                            "field": field_name,
                            "missing_count": missing,
                            "total_count": total,
                            "null_ratio": round(ratio, 4),
                            "threshold": max_null_ratio,
                            "execution": "aggregate_soql",
                        },
                    )
                )
    return findings


def handle_aggregate_picklist_value_invalid(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    explicit_fields = params.get("fields") or []
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.02))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        target_fields = explicit_fields or picklist_field_names(meta)
        for field_name in target_fields:
            fmeta = meta.field_map().get(field_name)
            if not fmeta or not fmeta.picklist_values:
                continue
            allowed = set(fmeta.picklist_values)
            records = ctx.client.query(picklist_distribution_soql(obj, field_name))
            rows = distribution_rows(records, field_name)
            present = sum(count for _, count in rows)
            if present <= 0:
                continue
            invalid = sum(count for value, count in rows if value not in allowed)
            ratio = _ratio(invalid, present)
            if ratio > max_invalid_ratio:
                invalid_values = [v for v, _ in rows if v not in allowed][:10]
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} invalid picklist ratio {ratio:.1%} exceeds {max_invalid_ratio:.0%} (aggregate)",
                        {
                            "field": field_name,
                            "invalid_count": invalid,
                            "present_count": present,
                            "invalid_ratio": round(ratio, 4),
                            "threshold": max_invalid_ratio,
                            "invalid_value_examples": invalid_values,
                            "execution": "aggregate_soql",
                        },
                    )
                )
    return findings


def handle_aggregate_orphan_lookup(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    lookup_field = params.get("lookup_field")
    parent_object = params.get("parent_object")
    max_orphan_ratio = float(params.get("max_orphan_ratio", 0.0))
    if not obj or not lookup_field or not parent_object:
        return []

    total_records = ctx.client.count_records(obj)
    if total_records <= 0:
        return []

    records = ctx.client.query(orphan_lookup_count_soql(obj, lookup_field, parent_object))
    orphans = parse_single_count(records, "orphan_count")
    ratio = _ratio(orphans, total_records)
    if orphans > 0 and ratio > max_orphan_ratio:
        return [
            _finding(
                rule,
                obj,
                f"{obj}.{lookup_field} has {orphans} orphan references ({ratio:.1%} of records, aggregate)",
                {
                    "lookup_field": lookup_field,
                    "parent_object": parent_object,
                    "orphan_count": orphans,
                    "total_count": total_records,
                    "orphan_ratio": round(ratio, 4),
                    "threshold": max_orphan_ratio,
                    "execution": "aggregate_soql",
                },
            )
        ]
    return []


def handle_aggregate_stale_records(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    max_stale_ratio = float(params.get("max_stale_ratio", 0.4))
    stale_days = int(params.get("stale_days", 365))
    findings: list[Finding] = []

    for obj in objects:
        total = ctx.client.count_records(obj)
        if total <= 0:
            continue
        records = ctx.client.query(stale_count_soql(obj, stale_days))
        stale = parse_single_count(records, "stale_count")
        ratio = _ratio(stale, total)
        if ratio > max_stale_ratio:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} stale ratio {ratio:.1%} (>{stale_days}d) exceeds {max_stale_ratio:.0%} (aggregate)",
                    {
                        "stale_count": stale,
                        "total_count": total,
                        "stale_ratio": round(ratio, 4),
                        "stale_days": stale_days,
                        "threshold": max_stale_ratio,
                        "execution": "aggregate_soql",
                    },
                )
            )
    return findings


def handle_aggregate_country_vocabulary_variance(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or []
    fields = params.get("fields") or []
    max_forms = int(params.get("max_distinct_raw_forms", 3))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        for field_name in fields:
            if field_name not in meta.field_map():
                continue
            records = ctx.client.query(vocabulary_distribution_soql(obj, field_name))
            raw_forms = {value for value, _ in distribution_rows(records, field_name)}
            if len(raw_forms) <= max_forms:
                continue
            canonical = {COUNTRY_CANONICAL.get(v.lower(), v.upper()) for v in raw_forms}
            if len(canonical) <= max_forms:
                continue
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj}.{field_name} has {len(raw_forms)} country spellings (max {max_forms}, aggregate)",
                    {
                        "field": field_name,
                        "raw_form_count": len(raw_forms),
                        "canonical_form_count": len(canonical),
                        "threshold": max_forms,
                        "examples": sorted(raw_forms)[:15],
                        "execution": "aggregate_soql",
                    },
                )
            )
    return findings


def handle_aggregate_field_usage_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    """Flag low-usage custom fields (metadata_validation) via aggregate population counts."""
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    min_population_ratio = float(params.get("min_population_ratio", 0.01))
    custom_only = bool(params.get("custom_only", True))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta or not ctx.tiering:
            continue
        tiers = ctx.tiering.for_object(obj)
        field_map = meta.field_map()
        for field_name, tier_info in tiers.items():
            fmeta = field_map.get(field_name)
            if custom_only and (not fmeta or not fmeta.custom):
                continue
            if tier_info.always_check:
                continue
            if tier_info.population_ratio is None:
                continue
            if tier_info.population_ratio >= min_population_ratio:
                continue
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj}.{field_name} populated in {tier_info.population_ratio:.2%} of records (below {min_population_ratio:.0%})",
                    {
                        "field": field_name,
                        "population_ratio": round(tier_info.population_ratio, 4),
                        "threshold": min_population_ratio,
                        "tier": tier_info.tier,
                        "execution": "aggregate_soql",
                    },
                )
            )
    return findings


def handle_aggregate_owner_null_ratio(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    """Governance: unassigned owner detection via aggregate OwnerId null counts."""
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    max_null_ratio = float(params.get("max_null_ratio", 0.0))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta or "OwnerId" not in meta.field_map():
            continue
        records = ctx.client.query(count_pair_soql(obj, "OwnerId"))
        total, present = parse_count_pair(records)
        if total <= 0:
            continue
        missing = total - present
        ratio = _ratio(missing, total)
        if ratio > max_null_ratio:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} has {missing} records without OwnerId ({ratio:.1%}, aggregate)",
                    {
                        "field": "OwnerId",
                        "missing_count": missing,
                        "total_count": total,
                        "null_ratio": round(ratio, 4),
                        "threshold": max_null_ratio,
                        "execution": "aggregate_soql",
                    },
                )
            )
    return findings


def _field_is_checkable(meta: ObjectMeta, field_name: str, ctx: AggregateContext) -> bool:
    if field_name not in meta.field_map():
        return False
    if ctx.tiering is None:
        return True
    tier_info = ctx.tiering.for_object(meta.api_name).get(field_name)
    if tier_info is None:
        return True
    return tier_info.always_check or tier_info.tier <= 2


def handle_aggregate_numeric_range(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    field_name = params.get("field")
    min_value = params.get("min_value")
    max_value = params.get("max_value")
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.0))
    if not obj or not field_name:
        return []

    meta = ctx.metadata.get(obj)
    if not meta or field_name not in meta.field_map():
        return []

    total = ctx.client.count_records(obj)
    if total <= 0:
        return []

    soql = numeric_violation_count_soql(
        obj,
        field_name,
        min_value=float(min_value) if min_value is not None else None,
        max_value=float(max_value) if max_value is not None else None,
    )
    invalid = parse_single_count(ctx.client.query(soql), "invalid_count")
    ratio = _ratio(invalid, total)
    if invalid > 0 and ratio > max_invalid_ratio:
        return [
            _finding(
                rule,
                obj,
                f"{obj}.{field_name} has {invalid} out-of-range values ({ratio:.1%}, aggregate)",
                {
                    "field": field_name,
                    "invalid_count": invalid,
                    "total_count": total,
                    "invalid_ratio": round(ratio, 4),
                    "min_value": min_value,
                    "max_value": max_value,
                    "threshold": max_invalid_ratio,
                    "execution": "aggregate_soql",
                },
            )
        ]
    return []


def handle_aggregate_date_range(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    field_name = params.get("field")
    max_years_future = params.get("max_years_future")
    min_years_past = params.get("min_years_past")
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.0))
    if not obj or not field_name:
        return []

    meta = ctx.metadata.get(obj)
    if not meta or field_name not in meta.field_map():
        return []

    total = ctx.client.count_records(obj)
    if total <= 0:
        return []

    soql = date_violation_count_soql(
        obj,
        field_name,
        max_years_future=int(max_years_future) if max_years_future is not None else None,
        min_years_past=int(min_years_past) if min_years_past is not None else None,
    )
    invalid = parse_single_count(ctx.client.query(soql), "invalid_count")
    ratio = _ratio(invalid, total)
    if invalid > 0 and ratio > max_invalid_ratio:
        return [
            _finding(
                rule,
                obj,
                f"{obj}.{field_name} has {invalid} implausible dates ({ratio:.1%}, aggregate)",
                {
                    "field": field_name,
                    "invalid_count": invalid,
                    "total_count": total,
                    "invalid_ratio": round(ratio, 4),
                    "max_years_future": max_years_future,
                    "min_years_past": min_years_past,
                    "threshold": max_invalid_ratio,
                    "execution": "aggregate_soql",
                },
            )
        ]
    return []


def handle_aggregate_value_normalization(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or []
    fields = params.get("fields") or []
    max_forms = int(params.get("max_distinct_raw_forms", 3))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        for field_name in fields:
            if field_name not in meta.field_map():
                continue
            records = ctx.client.query(vocabulary_distribution_soql(obj, field_name))
            raw_forms = {value for value, _ in distribution_rows(records, field_name)}
            if len(raw_forms) > max_forms:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} has {len(raw_forms)} distinct values (max {max_forms}, aggregate)",
                        {
                            "field": field_name,
                            "raw_form_count": len(raw_forms),
                            "threshold": max_forms,
                            "examples": sorted(raw_forms)[:15],
                            "execution": "aggregate_soql",
                        },
                    )
                )
    return findings


def handle_aggregate_conditional_null_ratio(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    field_name = params.get("field")
    filter_clause = params.get("filter")
    max_null_ratio = float(params.get("max_null_ratio", 0.0))
    if not obj or not field_name or not filter_clause:
        return []
    meta = ctx.metadata.get(obj)
    if not meta or field_name not in meta.field_map():
        return []

    records = ctx.client.query(conditional_null_count_soql(obj, field_name, filter_clause))
    total, present = parse_count_pair(records)
    if total <= 0:
        return []
    missing = total - present
    ratio = _ratio(missing, total)
    if ratio > max_null_ratio:
        return [
            _finding(
                rule,
                obj,
                f"{obj}.{field_name} missing for {ratio:.1%} of filtered records (aggregate)",
                {
                    "field": field_name,
                    "filter": filter_clause,
                    "missing_count": missing,
                    "filtered_total": total,
                    "null_ratio": round(ratio, 4),
                    "threshold": max_null_ratio,
                    "execution": "aggregate_soql",
                },
            )
        ]
    return []


def handle_aggregate_cross_field_rule(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    violation_clause = params.get("violation")
    max_violation_ratio = float(params.get("max_violation_ratio", 0.0))
    if not obj or not violation_clause:
        return []
    if obj not in ctx.metadata:
        return []

    total = ctx.client.count_records(obj)
    if total <= 0:
        return []
    violations = parse_violation_count(
        ctx.client.query(cross_field_violation_count_soql(obj, violation_clause))
    )
    ratio = _ratio(violations, total)
    if violations > 0 and ratio > max_violation_ratio:
        return [
            _finding(
                rule,
                obj,
                f"{obj} has {violations} cross-field violations ({ratio:.1%} of records, aggregate)",
                {
                    "violation_clause": violation_clause,
                    "violation_count": violations,
                    "total_count": total,
                    "violation_ratio": round(ratio, 4),
                    "threshold": max_violation_ratio,
                    "execution": "aggregate_soql",
                },
            )
        ]
    return []


def handle_metadata_field_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    custom_only = bool(params.get("custom_only", True))
    max_missing_ratio = float(params.get("max_missing_description_ratio", 0.5))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        candidates = [f for f in meta.fields if (not custom_only or f.custom) and f.api_name != "Id"]
        if not candidates:
            continue
        missing = [f.api_name for f in candidates if not (f.description or f.inline_help_text)]
        ratio = _ratio(len(missing), len(candidates))
        if ratio > max_missing_ratio:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} has {len(missing)}/{len(candidates)} custom fields without description ({ratio:.0%})",
                    {
                        "missing_description_count": len(missing),
                        "custom_field_count": len(candidates),
                        "missing_ratio": round(ratio, 4),
                        "threshold": max_missing_ratio,
                        "examples": missing[:15],
                        "execution": "metadata_describe",
                    },
                )
            )
    return findings


def handle_naming_pattern_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    patterns = params.get("patterns") or ["_OLD", "_deprecated", "_backup", "_temp"]
    max_matches = int(params.get("max_matching_fields", 0))
    findings: list[Finding] = []
    compiled = [re.compile(p, re.IGNORECASE) for p in patterns]

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        matches = [
            f.api_name
            for f in meta.fields
            if f.custom and any(p.search(f.api_name) for p in compiled)
        ]
        if len(matches) > max_matches:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} has {len(matches)} custom fields matching legacy naming patterns",
                    {
                        "matching_fields": matches[:20],
                        "match_count": len(matches),
                        "threshold": max_matches,
                        "patterns": patterns,
                        "execution": "metadata_describe",
                    },
                )
            )
    return findings


def handle_owner_status_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    max_ratio = float(params.get("max_inactive_owner_ratio", 0.01))
    findings: list[Finding] = []

    for obj in objects:
        if obj not in ctx.metadata:
            continue
        total = ctx.client.count_records(obj)
        if total <= 0:
            continue
        inactive = parse_single_count(
            ctx.client.query(inactive_owner_count_soql(obj)),
            "inactive_owner_count",
        )
        ratio = _ratio(inactive, total)
        if inactive > 0 and ratio > max_ratio:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} has {inactive} records owned by inactive users ({ratio:.1%})",
                    {
                        "inactive_owner_count": inactive,
                        "total_count": total,
                        "inactive_owner_ratio": round(ratio, 4),
                        "threshold": max_ratio,
                        "execution": "aggregate_soql",
                    },
                )
            )
    return findings


def handle_distribution_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    max_concentration = float(params.get("max_owner_concentration_ratio", 0.6))
    min_records = int(params.get("min_records", 50))
    if not obj or obj not in ctx.metadata:
        return []

    total = ctx.client.count_records(obj)
    if total < min_records:
        return []

    rows = ctx.client.query(owner_concentration_soql(obj))
    if not rows:
        return []
    top = rows[0]
    top_count = int(top.get("cnt") or top.get("expr1") or 0)
    ratio = _ratio(top_count, total)
    if ratio > max_concentration:
        return [
            _finding(
                rule,
                obj,
                f"{obj} ownership concentrated: top OwnerId holds {ratio:.1%} of records",
                {
                    "top_owner_id": top.get("OwnerId"),
                    "top_owner_count": top_count,
                    "total_count": total,
                    "concentration_ratio": round(ratio, 4),
                    "threshold": max_concentration,
                    "execution": "aggregate_soql",
                },
            )
        ]
    return []


def handle_owd_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or ["Account", "Contact", "Case", "Opportunity"]
    forbidden = set(params.get("forbidden_sharing_models") or ["ReadWrite", "Edit"])
    models = ctx.entity_sharing_models
    if models is None:
        return [
            _finding(
                rule,
                None,
                "Could not retrieve org-wide default sharing models (Tooling API unavailable)",
                {"objects_checked": objects, "execution": "metadata_tooling"},
            )
        ]

    findings: list[Finding] = []
    for obj in objects:
        model = models.get(obj)
        if model and model in forbidden:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} org-wide default is '{model}' (overly permissive for sensitive objects)",
                    {
                        "internal_sharing_model": model,
                        "forbidden_models": sorted(forbidden),
                        "execution": "metadata_tooling",
                    },
                )
            )
    return findings


def handle_permission_sprawl_check(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    params = rule.condition.get("params") or {}
    max_profiles_per_100_users = float(params.get("max_profiles_per_100_users", 25))
    counts = ctx.profile_user_counts
    if counts is None:
        return [
            _finding(
                rule,
                None,
                "Could not retrieve profile/user counts for permission sprawl check",
                {"execution": "metadata_tooling"},
            )
        ]
    users, profiles = counts
    if users <= 0:
        return []
    ratio = (profiles / users) * 100
    if ratio > max_profiles_per_100_users:
        return [
            _finding(
                rule,
                None,
                f"Profile sprawl: {profiles} profiles for {users} active users ({ratio:.1f} per 100 users)",
                {
                    "profile_count": profiles,
                    "active_user_count": users,
                    "profiles_per_100_users": round(ratio, 2),
                    "threshold": max_profiles_per_100_users,
                    "execution": "metadata_tooling",
                },
            )
        ]
    return []


def handle_aggregate_email_format_invalid(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    """Email validity via aggregate SOQL LIKE heuristic (not full RFC regex)."""
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or []
    fields = params.get("fields") or ["Email"]
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.05))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        for field_name in fields:
            if field_name not in meta.field_map():
                continue
            total = ctx.client.count_records(obj)
            if total <= 0:
                continue
            pair = ctx.client.query(count_pair_soql(obj, field_name))
            _t, present = parse_count_pair(pair)
            if present <= 0:
                continue
            invalid = parse_single_count(
                ctx.client.query(invalid_email_count_soql(obj, field_name)),
                "invalid_count",
            )
            ratio = _ratio(invalid, present)
            if ratio > max_invalid_ratio:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} invalid email ratio {ratio:.1%} exceeds {max_invalid_ratio:.0%} (aggregate LIKE)",
                        {
                            "field": field_name,
                            "invalid_count": invalid,
                            "present_count": present,
                            "invalid_ratio": round(ratio, 4),
                            "threshold": max_invalid_ratio,
                            "execution": "aggregate_soql",
                            "heuristic": "NOT LIKE '%@%.%'",
                        },
                    )
                )
    return findings


def handle_aggregate_url_format_invalid(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    """Website/URL validity via aggregate SOQL LIKE prefixes (http/https/www)."""
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or []
    fields = params.get("fields") or ["Website"]
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.1))
    findings: list[Finding] = []

    for obj in objects:
        meta = ctx.metadata.get(obj)
        if not meta:
            continue
        for field_name in fields:
            if field_name not in meta.field_map():
                continue
            total = ctx.client.count_records(obj)
            if total <= 0:
                continue
            pair = ctx.client.query(count_pair_soql(obj, field_name))
            _t, present = parse_count_pair(pair)
            if present <= 0:
                continue
            invalid = parse_single_count(
                ctx.client.query(invalid_url_count_soql(obj, field_name)),
                "invalid_count",
            )
            ratio = _ratio(invalid, present)
            if ratio > max_invalid_ratio:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} invalid URL ratio {ratio:.1%} exceeds {max_invalid_ratio:.0%} (aggregate LIKE)",
                        {
                            "field": field_name,
                            "invalid_count": invalid,
                            "present_count": present,
                            "invalid_ratio": round(ratio, 4),
                            "threshold": max_invalid_ratio,
                            "execution": "aggregate_soql",
                            "heuristic": "NOT LIKE http%/https%/www.%",
                        },
                    )
                )
    return findings


def handle_native_dup_rule_status(rule: PlaybookRule, ctx: AggregateContext) -> list[Finding]:
    """
    Inconclusive when Tooling API / DuplicateRule access is missing (status is None):
    emits an explicit finding — never a silent pass.
    """
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(ctx.metadata.keys())
    require_active = bool(params.get("require_active", True))
    status = ctx.duplicate_rule_status
    if status is None:
        return [
            _finding(
                rule,
                None,
                "Could not verify Duplicate Rules (Tooling API / metadata access unavailable) — inconclusive, not a pass",
                {
                    "execution": "metadata_tooling",
                    "verification_status": "inconclusive",
                    "objects_checked": objects,
                    "note": (
                        "Requires Tooling API access to DuplicateRule "
                        "(typically View Setup / Modify Metadata-equivalent). "
                        "Absence of access is not treated as 'rules are healthy'."
                    ),
                },
            )
        ]

    findings: list[Finding] = []
    for obj in objects:
        info = status.get(obj) or {"active_rules": 0, "inactive_rules": 0, "rule_names": []}
        active = int(info.get("active_rules") or 0)
        if require_active and active == 0:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} has no active Salesforce Duplicate Rules configured",
                    {
                        "object": obj,
                        "active_rules": active,
                        "inactive_rules": int(info.get("inactive_rules") or 0),
                        "rule_names": list(info.get("rule_names") or [])[:10],
                        "execution": "metadata_tooling",
                        "verification_status": "checked",
                    },
                )
            )
    return findings


AGGREGATE_HANDLERS: dict[str, AggregateRuleHandler] = {
    "field_null_ratio": handle_aggregate_field_null_ratio,
    "conditional_null_ratio": handle_aggregate_conditional_null_ratio,
    "picklist_value_invalid": handle_aggregate_picklist_value_invalid,
    "orphan_lookup": handle_aggregate_orphan_lookup,
    "stale_records": handle_aggregate_stale_records,
    "staleness_check": handle_aggregate_stale_records,
    "country_vocabulary_variance": handle_aggregate_country_vocabulary_variance,
    "value_normalization_check": handle_aggregate_value_normalization,
    "field_usage_check": handle_aggregate_field_usage_check,
    "owner_null_ratio": handle_aggregate_owner_null_ratio,
    "owner_status_check": handle_owner_status_check,
    "distribution_check": handle_distribution_check,
    "numeric_range": handle_aggregate_numeric_range,
    "date_range": handle_aggregate_date_range,
    "cross_field_rule": handle_aggregate_cross_field_rule,
    "email_format_invalid": handle_aggregate_email_format_invalid,
    "url_format_invalid": handle_aggregate_url_format_invalid,
    "metadata_field_check": handle_metadata_field_check,
    "naming_pattern_check": handle_naming_pattern_check,
    "owd_check": handle_owd_check,
    "permission_sprawl_check": handle_permission_sprawl_check,
    "native_dup_rule_status": handle_native_dup_rule_status,
}

# Rule condition types that must use row sampling (never aggregate-only).
ROW_SAMPLE_CONDITION_TYPES = frozenset(
    {
        "exact_duplicate_keys",
        "fuzzy_duplicate",
        "semantic_duplicate_field",
        "field_format_invalid",
        "regex_format",
    }
)


def evaluate_aggregate_rules(rules: list[PlaybookRule], ctx: AggregateContext) -> list[Finding]:
    import logging

    log = logging.getLogger(__name__)
    findings: list[Finding] = []
    for rule in rules:
        if not rule.enabled:
            continue
        cond_type = str((rule.condition or {}).get("type") or "")
        if cond_type in ROW_SAMPLE_CONDITION_TYPES:
            continue
        handler = AGGREGATE_HANDLERS.get(cond_type)
        if not handler:
            continue
        try:
            findings.extend(handler(rule, ctx))
        except Exception as exc:  # noqa: BLE001 — continue assessment on single-rule failure
            log.warning("Aggregate rule %s failed: %s", rule.id, exc)
            findings.append(
                _finding(
                    rule,
                    None,
                    f"Rule execution failed (skipped): {exc}",
                    {"error": str(exc), "condition_type": cond_type, "execution": "aggregate_soql"},
                )
            )
    return findings
