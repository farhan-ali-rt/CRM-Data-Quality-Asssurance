from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

from crm_health.connectors.salesforce import SalesforceConnector
from dataclasses import replace

from crm_health.domain import AssessmentReport, ConnectionProfile, ObjectMeta, ObjectProfile, SamplingConfig
from crm_health.playbooks import default_playbook_stack, load_playbooks, merge_rules
from crm_health.profiling import discard_rows, profile_object
from crm_health.profiling.tiering import build_field_tiering, collect_rule_referenced_fields, low_usage_field_findings
from crm_health.reasoning import ReasoningProvider, apply_reasoning, build_reasoning_provider
from crm_health.rules import evaluate_aggregate_rules, evaluate_rules
from crm_health.rules.aggregate_runners import AggregateContext, ROW_SAMPLE_CONDITION_TYPES

logger = logging.getLogger(__name__)


@dataclass
class _ObjectWorkResult:
    object_name: str
    profile: ObjectProfile | None = None
    meta: ObjectMeta | None = None
    error: str | None = None


def _needs_row_sample(rules: list[Any]) -> bool:
    from crm_health.rules.aggregate_runners import ROW_SAMPLE_CONDITION_TYPES

    for rule in rules:
        if not rule.enabled:
            continue
        explicit = getattr(rule, "requires_row_sample", None)
        if explicit is True:
            return True
        if explicit is False:
            continue
        cond_type = str((rule.condition or {}).get("type") or "")
        if cond_type in ROW_SAMPLE_CONDITION_TYPES:
            return True
    return False


def _row_sample_record_cap(rules: list[Any]) -> int | None:
    """Tightest max_sample_records among enabled row-sample rules (YAML intentional caps)."""
    caps: list[int] = []
    for rule in rules:
        if not rule.enabled:
            continue
        params = (rule.condition or {}).get("params") or {}
        raw = params.get("max_sample_records")
        if raw is None:
            continue
        caps.append(int(raw))
    return min(caps) if caps else None


def _collect_preferred_fields(
    meta: ObjectMeta,
    field_hints: set[str],
    tiering_always: set[str],
) -> list[str]:
    available = {f.api_name for f in meta.fields}
    preferred = ["Id", "Name", "LastModifiedDate"]
    for hint in sorted(field_hints | tiering_always):
        if hint in available and hint not in preferred:
            preferred.append(hint)
    for f in meta.fields:
        if f.api_name in preferred:
            continue
        if f.picklist_values or f.data_type in {"email", "phone", "url", "picklist", "multipicklist"}:
            preferred.append(f.api_name)
        if f.reference_to and f.api_name.endswith("Id"):
            preferred.append(f.api_name)
        if len(preferred) >= 45:
            break
    return preferred


def _rule_field_hints(rules: list[Any]) -> dict[str, set[str]]:
    return collect_rule_referenced_fields(rules)


def _tier_always_fields(tiering_result, object_name: str) -> set[str]:
    tiers = tiering_result.for_object(object_name)
    return {name for name, info in tiers.items() if info.always_check}


def _process_object(
    connector: SalesforceConnector,
    object_name: str,
    rules: list[Any],
    field_hints: dict[str, set[str]],
    tiering_result,
    parent_id_cache: dict[str, set[str]],
    meta: ObjectMeta,
) -> _ObjectWorkResult:
    always_fields = _tier_always_fields(tiering_result, object_name)
    preferred = _collect_preferred_fields(
        meta,
        field_hints.get(object_name, set()),
        always_fields,
    )

    dup_keys: list[str] = []
    stale_days = 365
    lookup_fields: list[str] = []
    parent_sets_for_obj: dict[str, set[str]] = {}

    for rule in rules:
        params = (rule.condition or {}).get("params") or {}
        ctype = (rule.condition or {}).get("type")
        if ctype == "exact_duplicate_keys" and params.get("object") == object_name:
            dup_keys = list(params.get("key_fields") or [])
        if ctype == "stale_records" and object_name in (params.get("objects") or []):
            stale_days = int(params.get("stale_days", stale_days))
        if ctype == "orphan_lookup" and params.get("object") == object_name:
            lf = params.get("lookup_field")
            parent = params.get("parent_object")
            if lf:
                lookup_fields.append(lf)
                if parent and parent in parent_id_cache:
                    parent_sets_for_obj[lf] = parent_id_cache[parent]

    sampling_cfg: SamplingConfig = connector.profile.sampling
    sample_cap = _row_sample_record_cap(rules)
    if sample_cap is not None and sample_cap < sampling_cfg.max_records:
        sampling_cfg = replace(sampling_cfg, max_records=sample_cap)

    rows, strategy = connector.sample_object(
        meta, sampling=sampling_cfg, preferred_fields=preferred
    )
    try:
        obj_profile = profile_object(
            meta,
            rows,
            strategy,
            stale_days=stale_days,
            duplicate_key_fields=dup_keys or None,
            lookup_fields=lookup_fields or None,
            parent_id_sets=parent_sets_for_obj or None,
        )
        low_usage = low_usage_field_findings(
            tiering_result,
            min_population_ratio=connector.profile.sampling.low_usage_field_threshold,
        )
        obj_low_usage = [s for s in low_usage if s["object"] == object_name]
        if obj_low_usage:
            obj_profile.extras["low_usage_fields"] = obj_low_usage
    finally:
        discard_rows(rows)

    return _ObjectWorkResult(object_name=object_name, profile=obj_profile, meta=meta)


def run_assessment(
    profile: ConnectionProfile,
    playbook_refs: list[str] | None = None,
    *,
    reasoning_provider: ReasoningProvider | str | None = "noop",
) -> AssessmentReport:
    refs = playbook_refs or default_playbook_stack()
    playbooks = load_playbooks(refs)
    rules = merge_rules(playbooks)
    field_hints = _rule_field_hints(rules)
    needs_sample = _needs_row_sample(rules)

    objects = list(profile.objects) if profile.objects else ["Account", "Contact", "Opportunity"]
    object_set = set(objects)
    max_workers = max(1, profile.sampling.max_concurrent_objects)

    profiles: list[ObjectProfile] = []
    profiles_by_name: dict[str, ObjectProfile] = {}
    metadata_by_name: dict[str, ObjectMeta] = {}

    with SalesforceConnector(profile) as connector:
        connector.authenticate()

        # Describe all objects first (needed for tiering + aggregate rules).
        for object_name in objects:
            try:
                metadata_by_name[object_name] = connector.describe_object(object_name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not describe %s: %s", object_name, exc)

        tiering_result = build_field_tiering(
            metadata_by_name,
            rules,
            connector,
            low_usage_threshold=profile.sampling.low_usage_field_threshold,
        )

        dup_rule_status = connector.duplicate_rule_status()
        sharing_models = connector.entity_sharing_models(list(metadata_by_name.keys()))
        profile_user_counts = connector.profile_and_user_counts()

        aggregate_ctx = AggregateContext(
            client=connector,
            metadata=metadata_by_name,
            tiering=tiering_result,
            duplicate_rule_status=dup_rule_status,
            entity_sharing_models=sharing_models,
            profile_user_counts=profile_user_counts,
        )
        aggregate_findings = evaluate_aggregate_rules(rules, aggregate_ctx)

        parent_needs: dict[str, set[str]] = {}
        if needs_sample:
            for rule in rules:
                if (rule.condition or {}).get("type") != "orphan_lookup":
                    continue
                params = rule.condition.get("params") or {}
                child = params.get("object")
                parent = params.get("parent_object")
                if child in object_set and parent:
                    parent_needs.setdefault(parent, set())

        parent_id_cache: dict[str, set[str]] = {}
        for parent_obj in parent_needs:
            try:
                rows = connector.query(f"SELECT Id FROM {parent_obj} LIMIT 50000")
                parent_id_cache[parent_obj] = {str(r["Id"]) for r in rows if r.get("Id")}
                discard_rows(rows)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not load parent Ids for %s: %s", parent_obj, exc)
                parent_id_cache[parent_obj] = set()

        work_results: list[_ObjectWorkResult] = []
        if needs_sample:
            sample_objects = [o for o in objects if o in metadata_by_name]
            if max_workers == 1 or len(sample_objects) <= 1:
                for object_name in sample_objects:
                    work_results.append(
                        _process_object(
                            connector,
                            object_name,
                            rules,
                            field_hints,
                            tiering_result,
                            parent_id_cache,
                            metadata_by_name[object_name],
                        )
                    )
            else:
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    futures = {
                        pool.submit(
                            _process_object,
                            connector,
                            object_name,
                            rules,
                            field_hints,
                            tiering_result,
                            parent_id_cache,
                            metadata_by_name[object_name],
                        ): object_name
                        for object_name in sample_objects
                    }
                    for future in as_completed(futures):
                        work_results.append(future.result())

        for result in work_results:
            if result.profile:
                profiles.append(result.profile)
                profiles_by_name[result.object_name] = result.profile

    sample_findings = evaluate_rules(rules, profiles_by_name, sample_only=True) if needs_sample else []
    findings = aggregate_findings + sample_findings

    report = AssessmentReport(
        connection_id=profile.id,
        playbook_ids=[p.id for p in playbooks],
        profiles=profiles,
        findings=findings,
        status="complete",
    )

    if reasoning_provider is None:
        return report

    provider = (
        reasoning_provider
        if isinstance(reasoning_provider, ReasoningProvider)
        else build_reasoning_provider(str(reasoning_provider))
    )
    return apply_reasoning(report, provider)
