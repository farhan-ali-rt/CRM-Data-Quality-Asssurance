# Playbook Calibration Notes (Enterprise Thresholds)

**Purpose:** Document severity/weight calibration for `salesforce/data_quality_v1.yml` (v1.2.0). Thresholds are set for **production Salesforce orgs** with real data volume, governance expectations, and Duplicate Management configured — not for empty Developer Edition scratch orgs.

**Calibration run:** `sf-dev-testing` (Developer Edition, 2026-07-20) — used only to detect false-positive patterns, **not** to loosen production thresholds.

---

## Design principle

| Situation | Action |
|-----------|--------|
| Rule fires on 80%+ of records in a **production** org | Review threshold — likely too strict OR genuinely critical |
| Rule fires heavily on **Dev Edition only** | Document as expected dev noise; keep production threshold |
| Rule fires on standard optional fields (e.g. `MasterRecordId`) | Fix rule scope (e.g. custom fields only) — not a threshold change |

---

## Rules validated for production (thresholds unchanged)

| Rule ID | Severity | Rationale |
|---------|----------|-----------|
| `SF_DQ_COMP_*` | critical–medium | Required fields and relationship completeness are non-negotiable in production |
| `SF_DQ_VALID_*` | high–medium | Picklist/format/range checks use 0–10% invalid tolerances appropriate for governed orgs |
| `SF_DQ_UNI_*` | high | Duplicate detection thresholds remain strict; sample-based |
| `SF_DQ_REF_*` | critical–medium | Orphan lookups at 0–2% tolerance |
| `SF_DQ_BIZ_*` | critical–medium | Closed Won / Case business rules reflect standard CRM process |
| `SF_DQ_GOV_*` | critical–medium | Owner assignment and inactive-owner checks |
| `SF_DQ_TIME_*` | medium–low | Object-specific staleness (Lead 90d, Account 365d, open Opp 180d) |

---

## Dev Edition expected findings (not mis-calibrated)

These rules **correctly fire** on a fresh Developer Edition org but are **not** indicators that production thresholds should change:

| Rule ID | Dev Edition behavior | Production expectation |
|---------|---------------------|------------------------|
| `SF_DQ_NATIVE_DUP_RULE_STATUS_001` | Duplicate Rules often not configured | Production orgs should enable Duplicate Management — keep **high** severity |
| `SF_DQ_META_FIELD_DESCRIPTION_001` | 100% of sample custom fields lack descriptions | Common in dev; production orgs should improve — keep **medium**, 60% missing threshold |
| `SF_DQ_VALID_PICKLIST_001` (Lead.Salutation) | High invalid ratio on seeded dev data | Re-calibrate on production org; may indicate inactive picklist values in dev only |
| `SF_DQ_GOV_ACCOUNT_OWNERSHIP_CONCENTRATION_001` | Single user owns all Accounts in tiny orgs | Rule gated at `min_records: 50` — skips small orgs |
| `SF_DQ_SEC_PROFILE_SPRAWL_001` | May fire when profile count >> user count in dev | Valid governance signal in production |

---

## Calibration adjustment made (Phase 4)

| Rule ID | Change | Reason |
|---------|--------|--------|
| `SF_DQ_META_LOW_USAGE_FIELDS_001` | Scope narrowed to **`custom_only: true`** | Was flagging 90 standard optional fields (e.g. `BillingLatitude`, `MasterRecordId`) — expected low usage in any org. Optimizer-style unused-field checks apply to **custom** fields. |

---

## Possibly review on first production org run

Run `crm-health assess --connection <production-profile>` and compare:

| Rule ID | Flag if… | Notes |
|---------|----------|-------|
| `SF_DQ_COMP_KEY_CONTACT_CHANNELS_001` | >50% of Contacts/Leads missing Email+Phone | May need client-specific threshold in Company Governance Playbook |
| `SF_DQ_ACC_CLOSED_OPP_FUTURE_CLOSE_001` | >10% violation rate | Sample-data issue in dev (14.3%); verify on production |
| `SF_DQ_CONS_COUNTRY_*` | Fires on most Accounts | May indicate free-text country instead of picklist — valid finding |
| `SF_DQ_SEC_OWD_SENSITIVE_OBJECTS_001` | Always fires | Confirm OWD policy — `ReadWrite` on Contact/Case is common in dev |

---

## Out of scope (Phase C / Company Playbook)

- `semantic_duplicate_field`, `fuzzy_duplicate` — require Phase B ReasoningProvider
- `stage_duration_outlier`, `latency_check` — require historical Memory/snapshots
- Client-specific Business Rules — extend `business_rules` module per engagement in `playbooks/company/`

---

## Re-calibration workflow

1. Run assessment against each production connection profile.
2. For any rule firing on **>50% of records**, check evidence ratios in `out/assessment_*.json`.
3. If genuinely org-wide data debt → keep severity; if threshold too tight → adjust in YAML and note here.
4. Layer **Company Governance Playbook** overrides for client-specific mandatory fields (Module 9).
