# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Post-Audit Fixes (2026-07-21)

- **Fix 1 — Validity aggregate SOQL:** Converted email/URL format checks to aggregate `COUNT` + `LIKE` heuristics (`email_format_invalid`, `url_format_invalid`). Phone / `regex_format` remain intentional row-sample rules (`requires_row_sample: true`, `max_sample_records: 2000` enforced as a sampling cap). Aggregate runner tests cover the new handlers.
- **Fix 2 — Business rules:** Moved invented rules `SF_DQ_BIZ_OPP_CLOSED_WON_AMOUNT_001`, `CASE_CLOSED_NO_CONTACT`, `LEAD_UNCONVERTED_STALE` to `playbooks/company/example_business_rules.yml` (`enabled: false`). Salesforce playbook Module 9 is a disabled template placeholder only.
- **Fix 3 — README honesty:** Documented current / target rule counts per module from the Salesforce YAML vs `docs/playbook_reference.md`; removed comprehensive-coverage wording.
- **Fix 4 — `native_dup_rule_status`:** Documented Tooling API / DuplicateRule permission dependency in README and `governance.py`; missing access yields an inconclusive finding (not a silent pass).
- **Fix 5 — Pre-Phase-3 baseline:** Added `tests/fixtures/baseline_pre_reasoning_output.json` (mocked assess, reasoning disabled) and a test that NoOp findings/profiles match that baseline (ignoring `reasoning_provider` metadata).
- **Fix 6 — Rule-count language:** Clarified “12 modules supported by the schema” vs “full rule coverage per module” in README, tests, and changelog wording. No live-org testing in this pass.

### Phase 1 — Scaling refactor (2026-07-20)

- **Aggregate SOQL rule runners** for completeness, validity, consistency, referential integrity, metadata validation, governance/ownership, and timeliness — rules in these categories now prefer `COUNT` / `GROUP BY` queries instead of row-level extraction where possible.
- **Bulk API 2.0 PK-Chunking** for large-object sampling (configurable via `pk_chunking_threshold` / `pk_chunk_size` in connection profiles).
- **Metadata-driven field tiering** — required, unique, external-id, and playbook-referenced fields are always checked; low-usage fields are classified separately and surfaced via `field_usage_check` / profile `extras.low_usage_fields`.
- **Bounded worker pool** for concurrent multi-object processing (`max_concurrent_objects`), with thread-safe Salesforce client requests respecting the existing rate-limit governor.
### Phase 2 — Playbook schema + rule expansion (2026-07-20)

- Extended `playbooks/schema/playbook.schema.json` with all **12 playbook modules** as `dimension` values (schema support for the module framework — not a claim of full rule enumeration per module), a formal `condition.type` enum, and optional `requires_row_sample` + `weight` fields on each rule.
- Expanded `playbooks/salesforce/data_quality_v1.yml` (v1.1.0) with parametrized rules across **Account, Contact, Opportunity, Lead, Case** for Completeness, Validity, Uniqueness, and Referential Integrity.
- Added **`native_dup_rule_status`** rule runner (Tooling API `DuplicateRule` query) plus aggregate **`numeric_range`** and **`date_range`** validity runners.
### Phase 3 — ReasoningProvider stub (2026-07-20)

- Added pluggable `reasoning/` module with `ReasoningProvider` interface mirroring `AuthProvider`.
- Implemented `NoOpReasoningProvider` (passes findings through unchanged; zero LLM calls).
### Phase 4 — Remaining playbook modules (2026-07-20)

- Schema/playbook structure for all **12 modules** present in `salesforce/data_quality_v1.yml` v1.2.0 (seed rule set — not full per-module coverage; see Post-Audit Fixes for current/target counts).
- New aggregate/metadata runners: `conditional_null_ratio`, `cross_field_rule`, `value_normalization_check`, `metadata_field_check`, `naming_pattern_check`, `owner_status_check`, `distribution_check`, `owd_check`, `permission_sprawl_check`, `staleness_check` alias.
- Extended `FieldMeta` with `custom`, `description`, `inline_help_text` from describe.
- Field existence checks before aggregate SOQL; resilient per-rule error handling for production org variance.
- **`docs/playbook_calibration.md`** — enterprise thresholds documented; Dev Edition used for false-positive detection only (not threshold loosening).
- Calibrated `SF_DQ_META_LOW_USAGE_FIELDS_001` to **custom fields only** after dev run flagged 90 standard optional fields.
