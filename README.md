# Salesforce Data Quality Tool (Phase A)

CLI-first tool that connects to **any** Salesforce org via a connection profile + env secrets, runs **aggregate SOQL** data-quality checks at scale, samples rows only when a rule genuinely needs row-level content, profiles aggregates in memory (never stores raw CRM rows), and evaluates layered **Data Quality Playbooks**.

FastAPI / multi-CRM / metadata-quality scoring are intentionally out of scope for this phase.

## Quick start

```powershell
cd $env:USERPROFILE\Desktop\crm-health-assessment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

copy .env.example .env
copy configs\connections.example.yaml configs\connections.yaml
# Edit .env with SF_CLIENT_ID / SF_CLIENT_SECRET
# Edit configs\connections.yaml objects list if needed

crm-health validate-playbooks
crm-health assess --connection sf-dev-sandbox
# Optional reasoning layer (default noop — no LLM, findings unchanged):
crm-health assess --connection sf-dev-sandbox --reasoning-provider noop
```

Report JSON is written under `out/` (profiles + findings only). When the reasoning layer runs, the report includes `"reasoning_provider": "noop"`; omit the flag's effect by using the default, or pass `reasoning_provider=None` when calling `run_assessment()` from code to skip the field entirely.

## Add a new Salesforce account

1. Create a Connected App in that org (or reuse one) with the OAuth flow you need.
2. Add a new entry under `connections:` in `configs/connections.yaml` with a unique `id`.
3. Point `client_id_env` / `client_secret_env` (and `refresh_token_env` if used) at **new** env var names.
4. Put those secrets in `.env` (never commit them).
5. Run:

```powershell
crm-health assess --connection <your-new-id>
```

Same code path for every org — only the profile + secrets change.

## Auth modes

| `auth.type` | Status | Notes |
|-------------|--------|-------|
| `client_credentials` | Phase A | Connected App client credentials |
| `refresh_token` | Phase A | Postman / web-server refresh token |
| `jwt` | Stub for Phase B | Same `AuthProvider` interface; returns the same `access_token` + `instance_url` once implemented |

JWT can be added later without changing sampling, playbooks, or the REST client.

## Reasoning layer (Phase 3 — optional)

| Provider | Status | Notes |
|----------|--------|-------|
| `noop` (default) | Phase 3 | Passes rule-engine findings through unchanged; **no LLM calls** |
| `anthropic` / `openai` | Planned | User-supplied API keys; same pluggable interface |

```powershell
crm-health assess --connection sf-dev-sandbox --reasoning-provider noop
```

The reasoning step runs after deterministic rule evaluation. With `noop`, findings are identical to Phase A/B output; the report JSON adds `"reasoning_provider": "noop"` for traceability.

## How assessment works

1. Authenticate via the selected `AuthProvider`.
2. `describe` each allow-listed object (field types, picklists, lookups) — for DQ support and field tiering.
3. **Aggregate-first:** run completeness, validity (picklist), consistency (vocabulary), referential integrity, timeliness, governance, and field-usage rules via SOQL `COUNT` / `GROUP BY` (no row transfer).
4. **Sample when needed:** row-level sampling only for rules that require record content (exact duplicates, format regex checks, fuzzy/semantic checks). Strategy by object size:
   - ≤ `small_object_threshold` → full scan
   - medium → REST sample (default max 10,000 rows)
   - ≥ `pk_chunking_threshold` → Bulk API 2.0 with PK-Chunking (falls back to REST on failure)
5. Profile aggregates in memory; **discard raw rows**.
6. Load playbooks (`generic` then `salesforce` by default) and merge findings from aggregate + sample rule paths.
7. Emit findings JSON (profiles + findings only).

Objects are processed concurrently up to `max_concurrent_objects` (default 3), with thread-safe API calls and existing rate-limit backoff.

### Sampling & scaling config (`connections.yaml` → `sampling:`)

| Key | Default | Purpose |
|-----|---------|---------|
| `max_records` | 10000 | Max rows pulled per object when sampling is required |
| `small_object_threshold` | 5000 | Full scan when record count ≤ this |
| `pk_chunking_threshold` | 500000 | Use Bulk API PK-Chunking when count exceeds this |
| `pk_chunk_size` | 250000 | PK chunk size header for Bulk API jobs |
| `max_concurrent_objects` | 3 | Parallel object processing worker pool size |
| `low_usage_field_threshold` | 0.01 | Fields populated below this ratio are tier-3 / flagged as possibly unused |

## Playbooks

- Schema: `playbooks/schema/playbook.schema.json`
- Generic DQ: `playbooks/generic/data_quality_v1.yml`
- Salesforce DQ: `playbooks/salesforce/data_quality_v1.yml`
- Company examples (disabled): `playbooks/company/example_business_rules.yml`

Each rule has: `id`, `category`, `dimension` (playbook module), `condition.type` + `params`, `severity`, `expected`, `recommendation`, `weight`, optional `requires_row_sample`, `enabled`.

The JSON schema supports **12 modules** as `dimension` values. That is schema/structure support — **not** full rule coverage per module. Targets below are from [`docs/playbook_reference.md`](docs/playbook_reference.md); current counts are counted from `playbooks/salesforce/data_quality_v1.yml` (including disabled placeholders).

| Module | Current / target |
|--------|------------------|
| Completeness | 5 / ~20 (seed set, expanding) |
| Validity | 7 / ~25 (seed set, expanding) |
| Consistency | 3 / ~20 (seed set, expanding) |
| Accuracy | 2 / ~20 (seed set, expanding) |
| Uniqueness | 5 / ~20 (seed set, expanding) |
| Referential Integrity | 5 / ~15 (seed set, expanding) |
| Standardization | 1 / ~15 (seed set, expanding) |
| Metadata Validation | 3 / ~20 (seed set, expanding) |
| Business Rules | 1 / ~35 (disabled template only; client rules in `company/`) |
| Governance & Ownership | 3 / ~15 (seed set, expanding) |
| Security & Compliance | 2 / ~10 (seed set, expanding) |
| Timeliness | 3 / ~15 (seed set, expanding) |

**Total:** 40 rules in the Salesforce playbook (39 enabled). Do not treat this as comprehensive coverage until current counts approach the targets.

**`native_dup_rule_status`:** Requires Tooling API access to `DuplicateRule` (typically View Setup / Modify Metadata-equivalent). When that access is missing, the rule reports an explicit **inconclusive** / “could not verify” finding — not a silent pass.

**Calibration:** Thresholds target production orgs. See [`docs/playbook_calibration.md`](docs/playbook_calibration.md) for severity rationale and Dev Edition vs production notes.

Validate:

```powershell
crm-health validate-playbooks
```

## Project layout

```
configs/           connection profiles (example committed; local yaml gitignored)
playbooks/         DQ YAML + JSON schema
src/crm_health/    connector, sampling/bulk, profiling/tiering, rules, reasoning, CLI
tests/             unit tests (no live SF required)
out/               assessment reports (gitignored)
CHANGELOG.md       phase completion notes
```

## Tests

```powershell
pytest
```
