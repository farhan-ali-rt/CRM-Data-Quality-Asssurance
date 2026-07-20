from __future__ import annotations

from typing import Any, Callable

from crm_health.domain import Finding, ObjectProfile
from crm_health.playbooks import PlaybookRule
from crm_health.rules.aggregate_runners import AGGREGATE_HANDLERS, ROW_SAMPLE_CONDITION_TYPES

__all__ = [
    "AGGREGATE_HANDLERS",
    "ROW_SAMPLE_CONDITION_TYPES",
    "evaluate_rules",
    "evaluate_aggregate_rules",
]

from crm_health.rules.aggregate_runners import evaluate_aggregate_rules  # noqa: E402


RuleHandler = Callable[[PlaybookRule, dict[str, ObjectProfile]], list[Finding]]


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


def handle_field_null_ratio(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(profiles.keys())
    fields_map: dict[str, list[str]] = params.get("fields") or {}
    max_null_ratio = float(params.get("max_null_ratio", 0.2))
    findings: list[Finding] = []

    for obj in objects:
        profile = profiles.get(obj)
        if not profile or profile.sample_size == 0:
            continue
        field_names = fields_map.get(obj) or fields_map.get("*") or []
        for field_name in field_names:
            fp = profile.fields.get(field_name)
            if not fp:
                continue
            missing = fp.null_count + fp.blank_count
            ratio = _ratio(missing, profile.sample_size)
            if ratio > max_null_ratio:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} missing ratio {ratio:.1%} exceeds {max_null_ratio:.0%}",
                        {
                            "field": field_name,
                            "missing_count": missing,
                            "sample_size": profile.sample_size,
                            "null_ratio": round(ratio, 4),
                            "threshold": max_null_ratio,
                        },
                    )
                )
    return findings


def handle_field_format_invalid(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(profiles.keys())
    fields = params.get("fields") or []
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.05))
    findings: list[Finding] = []

    for obj in objects:
        profile = profiles.get(obj)
        if not profile or profile.sample_size == 0:
            continue
        for field_name in fields:
            fp = profile.fields.get(field_name)
            if not fp or fp.present_count == 0:
                continue
            ratio = _ratio(fp.invalid_format_count, fp.present_count)
            if ratio > max_invalid_ratio:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} invalid format ratio {ratio:.1%} exceeds {max_invalid_ratio:.0%}",
                        {
                            "field": field_name,
                            "invalid_format_count": fp.invalid_format_count,
                            "present_count": fp.present_count,
                            "invalid_ratio": round(ratio, 4),
                            "threshold": max_invalid_ratio,
                        },
                    )
                )
    return findings


def handle_exact_duplicate_keys(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    max_groups = int(params.get("max_duplicate_groups", 0))
    if not obj:
        return []
    profile = profiles.get(obj)
    if not profile:
        return []
    group_count = int(profile.extras.get("duplicate_group_count") or len(profile.duplicate_groups))
    if group_count > max_groups:
        return [
            _finding(
                rule,
                obj,
                f"{obj} has {group_count} exact duplicate key groups (threshold {max_groups})",
                {
                    "duplicate_group_count": group_count,
                    "threshold": max_groups,
                    "key_fields": params.get("key_fields"),
                    "sample_groups": dict(list(profile.duplicate_groups.items())[:10]),
                },
            )
        ]
    return []


def handle_country_vocabulary_variance(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or []
    fields = params.get("fields") or []
    max_forms = int(params.get("max_distinct_raw_forms", 3))
    findings: list[Finding] = []

    for obj in objects:
        profile = profiles.get(obj)
        if not profile:
            continue
        variants_map: dict[str, list[str]] = profile.extras.get("country_variants") or {}
        for field_name in fields:
            variants = variants_map.get(field_name) or []
            # Count distinct raw forms (left of ->)
            raw_forms = {v.split("->", 1)[0] for v in variants}
            if len(raw_forms) > max_forms:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} has {len(raw_forms)} country spellings (max {max_forms})",
                        {
                            "field": field_name,
                            "raw_form_count": len(raw_forms),
                            "threshold": max_forms,
                            "examples": sorted(raw_forms)[:15],
                        },
                    )
                )
    return findings


def handle_stale_records(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(profiles.keys())
    max_stale_ratio = float(params.get("max_stale_ratio", 0.4))
    stale_days = int(params.get("stale_days", 365))
    findings: list[Finding] = []

    for obj in objects:
        profile = profiles.get(obj)
        if not profile or profile.sample_size == 0:
            continue
        ratio = _ratio(profile.stale_count, profile.sample_size)
        if ratio > max_stale_ratio:
            findings.append(
                _finding(
                    rule,
                    obj,
                    f"{obj} stale ratio {ratio:.1%} (>{stale_days}d) exceeds {max_stale_ratio:.0%}",
                    {
                        "stale_count": profile.stale_count,
                        "sample_size": profile.sample_size,
                        "stale_ratio": round(ratio, 4),
                        "stale_days": stale_days,
                        "threshold": max_stale_ratio,
                    },
                )
            )
    return findings


def handle_picklist_value_invalid(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    objects = params.get("objects") or list(profiles.keys())
    fields = params.get("fields") or []
    max_invalid_ratio = float(params.get("max_invalid_ratio", 0.02))
    findings: list[Finding] = []

    for obj in objects:
        profile = profiles.get(obj)
        if not profile or profile.sample_size == 0:
            continue
        target_fields = fields or [
            name for name, fp in profile.fields.items() if fp.invalid_picklist_count > 0
        ]
        for field_name in target_fields:
            fp = profile.fields.get(field_name)
            if not fp or fp.present_count == 0:
                continue
            ratio = _ratio(fp.invalid_picklist_count, fp.present_count)
            if ratio > max_invalid_ratio:
                findings.append(
                    _finding(
                        rule,
                        obj,
                        f"{obj}.{field_name} invalid picklist ratio {ratio:.1%} exceeds {max_invalid_ratio:.0%}",
                        {
                            "field": field_name,
                            "invalid_picklist_count": fp.invalid_picklist_count,
                            "present_count": fp.present_count,
                            "invalid_ratio": round(ratio, 4),
                            "threshold": max_invalid_ratio,
                        },
                    )
                )
    return findings


def handle_orphan_lookup(rule: PlaybookRule, profiles: dict[str, ObjectProfile]) -> list[Finding]:
    params = rule.condition.get("params") or {}
    obj = params.get("object")
    lookup_field = params.get("lookup_field")
    max_orphan_ratio = float(params.get("max_orphan_ratio", 0.0))
    if not obj or not lookup_field:
        return []
    profile = profiles.get(obj)
    if not profile or profile.sample_size == 0:
        return []
    orphans = int(profile.orphan_lookup_counts.get(lookup_field, 0))
    # Denominator: records where lookup is present is not stored separately; use sample_size upper bound
    ratio = _ratio(orphans, profile.sample_size)
    if orphans > 0 and ratio > max_orphan_ratio:
        return [
            _finding(
                rule,
                obj,
                f"{obj}.{lookup_field} has {orphans} orphan references in sample",
                {
                    "lookup_field": lookup_field,
                    "parent_object": params.get("parent_object"),
                    "orphan_count": orphans,
                    "sample_size": profile.sample_size,
                    "orphan_ratio": round(ratio, 4),
                    "threshold": max_orphan_ratio,
                },
            )
        ]
    return []


HANDLERS: dict[str, RuleHandler] = {
    "field_null_ratio": handle_field_null_ratio,
    "field_format_invalid": handle_field_format_invalid,
    "regex_format": handle_field_format_invalid,
    "exact_duplicate_keys": handle_exact_duplicate_keys,
    "country_vocabulary_variance": handle_country_vocabulary_variance,
    "stale_records": handle_stale_records,
    "picklist_value_invalid": handle_picklist_value_invalid,
    "orphan_lookup": handle_orphan_lookup,
}


def evaluate_rules(
    rules: list[PlaybookRule],
    profiles: dict[str, ObjectProfile],
    *,
    sample_only: bool = True,
) -> list[Finding]:
    findings: list[Finding] = []
    for rule in rules:
        if not rule.enabled:
            continue
        cond_type = str((rule.condition or {}).get("type") or "")
        if sample_only and cond_type in AGGREGATE_HANDLERS and cond_type not in ROW_SAMPLE_CONDITION_TYPES:
            continue
        handler = HANDLERS.get(cond_type)
        if not handler:
            if sample_only and cond_type in AGGREGATE_HANDLERS:
                continue
            findings.append(
                _finding(
                    rule,
                    None,
                    f"No handler registered for condition type '{cond_type}'",
                    {"condition": rule.condition},
                )
            )
            continue
        findings.extend(handler(rule, profiles))
    return findings
