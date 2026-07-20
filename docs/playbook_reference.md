# CRM Health Assessment — Comprehensive Playbook Reference (Salesforce)

**Purpose:** Companion reference to the main blueprint's Addendum Section D. Provides concrete, grounded rule templates per module so your YAML playbooks can be systematically expanded from the current seed rule set toward a production-credible inventory. The **12 modules** named here are the schema/framework dimensions; template lists below are targets — they are not a claim that every template is already implemented.

**Grounding:** Completeness, Validity, Consistency, Accuracy, Uniqueness, and Timeliness are the widely-used "core six" data quality dimensions found across major frameworks (DAMA-DMBOK, ISO 8000, and tools like Great Expectations). Referential Integrity, Standardization, Metadata Validation, Business Rules, Governance & Ownership, and Security & Compliance are the correct CRM/enterprise-governance extensions layered on top. Salesforce-specific rule ideas are grounded in Salesforce's own Optimizer report categories (Field Usage, Duplicate Management, Customization Cleanup, Validation Rules) and native Duplicate/Matching Rule mechanisms.

**How to read each module below:** each is a *rule template* (parametrized), not a single hardcoded check — apply it across the relevant fields/objects to reach real-world rule counts, exactly as your existing `SF_DQ_REQUIRED_NAME_001` rule already does.

---

## Module 1: Completeness (~20 rules)
*Is the required data actually present?*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Required field null ratio | `field_null_ratio` | Key fields per object (Name, Email, Phone, CloseDate) — `max_null_ratio` per field, not one blanket threshold |
| Conditionally-required field completeness | `conditional_null_ratio` | e.g., `Amount` required when `StageName = 'Closed Won'` |
| Completeness by record-type cohort | `field_null_ratio` + `segment_by: RecordTypeId` | Same field, different expected completeness per record type |
| Completeness by ownership cohort | `field_null_ratio` + `segment_by: OwnerId/Team` | Surfaces if one team's data entry is worse than another's |
| Completeness trend (requires Memory/history — Phase C) | `completeness_trend` | Is null ratio improving or worsening run over run |
| Relationship completeness | `field_null_ratio` on lookup fields | e.g., `Opportunity.AccountId`, `Contact.AccountId` never blank |

**Aggregate-query implementation note:** implement via `SELECT COUNT(Id), COUNT(FieldX) FROM Object` style aggregate SOQL (see blueprint Addendum C) — no row extraction needed for this entire module.

---

## Module 2: Validity (~25 rules)
*Does the data conform to expected format/type/rules?*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Picklist value validity | `picklist_value_invalid` | Value present in sample but not in `describe`'s active value set (your existing `SF_DQ_PICKLIST_001`) |
| Email format validity | `regex_format` | Standard RFC-approximate email pattern |
| Phone format validity | `regex_format` | Configurable per locale (client-specific — layer into Company Governance Playbook) |
| URL/Website format validity | `regex_format` | Valid URL structure |
| Numeric range validity | `numeric_range` | e.g., `Opportunity.Amount >= 0`, `Probability` between 0–100 |
| Date range sanity | `date_range` | e.g., `CloseDate` not more than N years in the future |
| Field length within schema max | `length_check` | Compare sampled value length against `describe`'s declared max length |
| Currency/ISO code validity | `enum_check` | `CurrencyIsoCode` against valid ISO 4217 list |
| Cross-field date logic | `cross_field_rule` | `CloseDate >= CreatedDate`; `Contract.EndDate > StartDate` |
| Geolocation bounds | `numeric_range` | Latitude -90..90, Longitude -180..180 (if geolocation fields used) |

---

## Module 3: Consistency (~20 rules)
*Is the same concept represented the same way everywhere?*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Controlled vocabulary consistency | `value_normalization_check` | `USA` / `US` / `United States` should collapse to one value |
| Casing/whitespace consistency | `format_consistency` | Detect mixed-case or leading/trailing whitespace variants of the same logical value |
| Cross-object field consistency | `cross_object_match` | `Account.BillingCountry` vs `Contact.MailingCountry` where business logic expects alignment |
| Unit-of-measure consistency | `value_normalization_check` | Currency/quantity fields using consistent units across records |
| Naming convention consistency (custom fields) | `naming_pattern_check` | Custom field API names following agreed convention (this overlaps with Module 8 — kept here when assessing *data* label consistency, not schema) |

---

## Module 4: Accuracy (~20 rules)
*Does the data reflect reality?* — genuinely hardest to test without an external source of truth, so most practical "accuracy" rules are really **format/rule-based proxies**, per your ADR-010 scoping (accuracy = format/rule only in this system; a rule "passing" here does not guarantee real-world truth, only internal plausibility).

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Semantic field-overlap check | `semantic_duplicate_field` | The `Name` vs `text_name` case — flag likely-duplicated concept fields for review (Phase B / LLM-assisted — see Addendum Section E) |
| Plausibility bounds | `numeric_range` / `statistical_outlier` | Z-score/IQR outliers on Amount, Quantity — a proxy for "probably wrong" rather than confirmed wrong |
| Cross-field plausibility | `cross_field_rule` | `Closed Won` Opportunity with `Amount = 0` — internally implausible |
| External reference check (optional, later) | `external_lookup` | e.g., domain/website resolves — genuinely validates against reality, but adds an external dependency; treat as an opt-in advanced rule, not core |

---

## Module 5: Uniqueness (~20 rules)
*No unintended duplication.*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Exact duplicate key detection | `exact_duplicate` | e.g., `Account.Name + Website`, `Contact.Email` |
| Fuzzy/near-duplicate detection | `fuzzy_duplicate` | Levenshtein or embedding similarity above threshold — sample-based, per Addendum C's row-level sampling scope |
| Native Duplicate/Matching Rule health check | `native_dup_rule_status` | Is Salesforce's own Duplicate Rule feature even **enabled** for this object? (Optimizer explicitly flags orgs that haven't enabled this — a governance-of-the-governance-mechanism check, distinct from checking the data itself) |
| Duplicate rule bypass detection | `native_dup_bypass_check` | Records created via Quick Create / Lead Convert / API bulk load can bypass native duplicate rules — worth flagging high-bypass-risk ingestion paths if identifiable from record metadata |
| Merge history sanity | `merge_audit` | If merge history is trackable, are known duplicates actually being resolved over time (ties into trend analysis, Phase C) |

---

## Module 6: Referential Integrity (~15 rules)
*Do relationships actually resolve?*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Orphan lookup detection | `orphan_lookup` | Your existing `SF_DQ_REF_CONTACT_ACCOUNT_001` pattern — apply across every meaningful lookup relationship in the org, not just Contact/Opportunity → Account |
| Circular hierarchy detection | `circular_reference` | e.g., `Account.ParentId` chains that loop back on themselves |
| Broken master-detail rollup consistency | `rollup_consistency_check` | Rollup summary field value vs. actual aggregate of child records (cheap to compute via aggregate SOQL, per Addendum C) |
| Cascade-delete impact check | `cascade_field_check` | For master-detail relationships, confirm child record counts align with expectations before/after a parent-object change — most useful as a pre-deployment/change-monitoring check (ties into the CRM Evolution Engine, Phase C) |

---

## Module 7: Standardization (~15 rules)
*Is data entered in a consistent, expected shape (distinct from Consistency, which is about matching across records — Standardization is about matching an expected external standard)?*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Phone number standard format | `regex_format` | E.164 or client-specified standard |
| Address format standardization | `format_pattern` | Street/City/State/Zip structural conformance |
| Date/time format standardization | `format_pattern` | Ensures no mixed format artifacts from legacy imports |
| Industry/vertical standardization | `enum_normalization` | Free-text industry values mapped against a standard taxonomy |

---

## Module 8: Metadata Validation (~20 rules)
*Is the schema itself well-governed?* (This module checks the CRM's configuration, not its data — closest to the earlier blueprint's Metadata Discovery Engine, kept in-scope here for DQ-relevant metadata only, per your Phase A scoping decision.)

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Field description presence | `metadata_field_check` | Custom fields missing a description (your earlier `META_FIELD_001` example) |
| Field usage / unused field detection | `field_usage_check` | Field populated in < X% of records — modeled directly on Salesforce Optimizer's Field Usage Report concept; computed via the cheap aggregate `COUNT()` approach from Addendum C |
| Excessive fields per page layout | `layout_field_count` | Optimizer-style check — too many fields hurts usability/performance |
| Deprecated/legacy field flag | `naming_pattern_check` | Fields named with legacy suffixes (`_OLD`, `_deprecated`) still active |
| API naming convention compliance | `naming_pattern_check` | Custom fields following org's naming standard |
| Duplicate-purpose field detection | `semantic_duplicate_field` | Schema-level version of the Accuracy module's semantic check — two fields that appear to serve the same purpose |
| Storage/performance flags | `storage_efficiency_check` | Large text/long-text-area fields with low usage; excessive custom object count relative to standard objects (both are real Optimizer-adjacent concerns worth encoding as rules) |

---

## Module 9: Business Rules (~35 rules — expected to grow, client-specific)
*This is the "Company Governance Playbook" layer (blueprint Section 15) — inherently client/org-specific, not generic.*

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Stage-conditional field requirement | `conditional_null_ratio` | "Closed Won requires Amount > 0" |
| Process-conformance check | `cross_field_rule` | "Opportunities can't skip from Prospecting directly to Closed Won without passing through Negotiation" (requires stage-history data if tracked) |
| Client-specific mandatory field | `field_null_ratio` | "Region required on every Opportunity for this client's reporting" |
| Territory/ownership alignment | `cross_field_rule` | Account's assigned territory matches Owner's territory assignment |

*This module is the one you should expect to keep expanding per client engagement — treat the other 11 modules as broadly reusable across any Salesforce org, and this one as the customization layer on top.*

---

## Module 10: Governance & Ownership (~15 rules)

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Unassigned/null owner detection | `field_null_ratio` on `OwnerId` | Records with no owner |
| Inactive-user ownership | `owner_status_check` | Records owned by a deactivated Salesforce user |
| Ownership concentration risk | `distribution_check` | One user/team owning a disproportionate % of records — single-point-of-failure signal |
| Stale ownership after role change | `owner_activity_check` | Owner hasn't logged in / touched the record in N months while still assigned |

---

## Module 11: Security & Compliance (~10 rules)

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Sensitive field FLS check | `field_level_security_check` | PII-designated fields (SSN-like, financial) have appropriate Field-Level Security restrictions, not open to all profiles |
| Org-wide default exposure | `owd_check` | Sensitive objects not left at Public Read/Write |
| Profile/permission sprawl | `permission_sprawl_check` | Number of distinct profiles/permission sets relative to user count — a governance smell, not a hard failure |
| Sharing rule review | `sharing_rule_audit` | Sharing rules that appear overly broad relative to object sensitivity |

*Note: this module reads security **metadata**, not data — same "DQ-relevant metadata only" scoping as Module 8; full security posture auditing is a larger discipline than this tool's Phase A/B scope.*

---

## Module 12: Timeliness (~15 rules)

| Rule Template | Condition Type | Example Params |
|---|---|---|
| Stale `LastModifiedDate` | `staleness_check` | Records not touched in N months, thresholds varying sensibly by object (a stale Lead ≠ a stale Closed Opportunity) |
| Stage-duration outlier | `stage_duration_outlier` | Record sitting in a given stage far longer than that stage's typical distribution (statistically requires a baseline — Phase C candidate once historical data accumulates) |
| Creation-to-first-activity latency | `latency_check` | Time between record creation and first logged Activity/Task |
| Data-sync freshness (if applicable) | `sync_freshness_check` | For integrated fields (marketing sync, etc.), time since last successful sync |

---

## Practical Notes on Implementation

1. **Aggregate-first, sample-second.** As covered in the blueprint Addendum, the majority of Modules 1, 2, 3, 6, 8, 10, and 12 can be implemented almost entirely via aggregate SOQL (`COUNT`, `GROUP BY`) without ever pulling row-level data. Reserve row-level sampling specifically for Modules 4 and 5's fuzzy/semantic checks, where actual field content must be inspected.

2. **Rule count realism.** Reaching ~250 total rules is achieved by parametrizing the ~40-50 distinct *rule template types* above across your org's actual objects and fields — not by writing 250 unique rule bodies. Your playbook YAML structure already supports this (see `SF_DQ_REQUIRED_NAME_001`'s per-object field mapping) — extending it is a matter of enumeration, not new engineering.

3. **Severity/weight calibration.** As you build out each module, calibrate `severity` and `weight` per rule against real findings from a test org run — a rule that fires on 80% of records in every org you test against is probably mis-calibrated (too strict) or genuinely represents a widespread real issue worth a "critical" severity; either way, this should be a deliberate calibration pass, not a default guess left unchanged.

4. **What's out of scope for this reference.** True "Accuracy" against external ground truth, deep security penetration-style auditing, and process-mining-style stage analysis all require either external data sources or historical trend data this tool doesn't yet have (Phase C's Memory/snapshot system) — the templates above mark these as later-phase or optional where relevant, rather than promising more than Phase A/B can currently deliver.
