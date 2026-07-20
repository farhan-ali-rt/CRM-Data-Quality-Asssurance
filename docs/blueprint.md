# CRM Health Assessment Platform — End-to-End Technical Blueprint (v3 — Enterprise Architecture)

**Prepared as:** Solution Architecture + AI Engineering + Product Design blueprint
**Status:** Living document
**Scope (this revision):** Full enterprise-grade platform architecture, multi-CRM from the start (Salesforce, SuiteCRM, HubSpot), API-first backend. Presentation layer is **not mandatory for v1** — if/when built, it is API-driven (FastAPI recommended) with a web UI as a later addition, not a prerequisite for the core engine to function.

---

## 1. Product Definition

**Product:** AI-Powered CRM Health Assessment Tool — a reusable enterprise product, not a client-specific script.

**Core objective:**

- Connect with multiple CRM platforms
- Discover CRM metadata
- Analyze actual CRM data quality
- Identify governance issues
- Generate recommendations
- Provide continuous CRM health monitoring
- Eventually automate remediation via Agentic AI (with human approval — see Section 15)

**Initially supported CRMs:** Salesforce, SuiteCRM, HubSpot — architecture must support future CRM integrations (Dynamics, Zoho, etc.) without redesigning the core platform.

---



## 2. Presentation & API Layer

**Clarification per your note:** a web portal is **not mandatory for v1**. The core product is the assessment engine itself; presentation is a consumption layer on top of it, decoupled enough that it can be added, replaced, or skipped entirely without touching the engine.

**Recommended approach:**

- **Backend: FastAPI** (Python) — exposes the platform's own REST API (`POST /assessments`, `GET /assessments/{id}`, `GET /findings`, `GET /health-score/{tenant}`, etc.). This is the real v1 deliverable — everything (a future web app, a CLI, a Slack bot, Power BI) consumes this API rather than talking to internals directly.
- **Web UI: optional, later.** When built, a React/Next.js frontend consuming the FastAPI backend — auth, CRM connection management, assessment execution/history, health-score dashboard, metadata explorer, data-quality explorer, findings management, recommendation viewer, AI assistant/chat, reports, scheduling, user/role management.
- **Power BI:** optional future export/reporting surface only (embed or feed via API) — never the primary interface, since it can't drive actions like "trigger a new assessment" or "approve a recommendation."

This keeps the immediate build effort on the FastAPI backend + engine, and the UI question becomes a later, lower-risk decision once the engine is proven.

---



## 3. Deployment Model

The platform is a **standalone AI-powered tool**, independent of any CRM vendor. The assessment engine must not depend on any specific deployment model.

**Deployment possibilities (in likely order of adoption):**

1. Standalone service exposing the FastAPI backend (initial deployment)
2. REST API Service consumed by other internal tools
3. CLI tool (useful for ad-hoc/dev use and CI-triggered assessments)
4. Salesforce App/Package, HubSpot App, SuiteCRM Module (native in-CRM surfaces — later, once the core product is proven; each would just be a thin client calling the same FastAPI backend)

---



## 4. Overall Architecture

```
                              User (optional UI / API client / CLI)
                                          │
                              Presentation / API Layer (FastAPI)
                                          │
                              Assessment Orchestrator
                                          │
                              Harness Runtime (Agent Execution)
                    ┌───────────┬───────────────┬───────────────┐
                    │           │               │               │
              CRM Connectors  Metadata      Data Quality      AI Agents
              (SF/HubSpot/    Discovery      Engine           (Metadata,
               SuiteCRM)      Engine                          EDA, DQ,
                    │           │               │              Recommendation,
                    │           │               │              Reporting,
                    │           │               │              Monitoring)
                    └───────────┴───────────────┴───────────────┘
                                          │
                                   Storage Layer
                       (Transaction DB · Metadata Store ·
                        Data Profile Store · Findings Store)
                                          │
                          Reports / Recommendations / Health Score
```



### Layer responsibilities at a glance

- **Presentation/API Layer** — entry point for any consumer (UI, CLI, other systems).
- **Assessment Orchestrator** — the business-workflow manager (Section 5) — distinct from the Harness.
- **Harness Runtime** — executes agents/tools deterministically (Section 6-7).
- **CRM Connectors** — the only layer with CRM-specific logic (Section 6).
- **Metadata Discovery / Data Quality Engines** — deterministic toolkit functions.
- **AI Agents** — the reasoning layer, never touching CRM APIs directly.
- **Storage Layer** — four distinct stores, not one shared blob (Section 20).

---



## 5. Assessment Orchestrator (New Dedicated Component)

Distinguishing this from the Harness is an important clarification: the **Orchestrator is the business-workflow manager**; the **Harness is the runtime that executes agents/tools**. Conflating the two was a gap in the earlier version of this document.

**Orchestrator responsibilities:**

- Start assessments (on user trigger, schedule, or metadata-change trigger)
- Decide execution order (metadata phase → data-quality phase → recommendation phase → report phase)
- Select the correct CRM connector for the tenant/org being assessed
- Load the correct Playbooks (generic + CRM-specific + company-specific — Section 15) for this run
- Load the correct Agent Skills for this run's phase
- Trigger metadata assessment, then data assessment
- Manage retries and handle failures (e.g., CRM API downtime mid-run — resume vs. restart logic)
- Maintain assessment status (`queued`, `running`, `partial_failure`, `complete`) so the API/UI always has a real-time state to report

**The Harness does not replace this.** The Harness is told *what* to run by the Orchestrator; it doesn't decide business sequencing itself.

---



## 6. CRM Connector Framework

**Rule: no CRM-specific logic inside AI agents, ever.** All Salesforce/HubSpot/SuiteCRM quirks live entirely inside their respective connectors, behind one common interface.

```
Assessment Engine
        │
CRM Connector Interface (common contract)
        │
   ┌────┴─────┬──────────────┬───────────────────┐
Salesforce   HubSpot      SuiteCRM         Future CRM
Connector    Connector    Connector        Connectors
```

**Every connector must implement:**

- Authentication + token refresh
- Metadata retrieval
- Record retrieval / query execution
- Relationship discovery
- Automation discovery (Flows/Workflows/Validation Rules/Triggers — Salesforce Tooling API; HubSpot Workflows API; SuiteCRM Workflow module)
- Security metadata retrieval (profiles/permissions/field-level security — Salesforce Profile/PermissionSet metadata; HubSpot user permissions API; SuiteCRM ACL/Roles)

**Salesforce-specific implementation notes** (carried over from the earlier Salesforce-only draft, now scoped correctly as *one connector's* internal detail, not the whole platform's):

- REST API (`/describe`) for schema; **Bulk API 2.0** for large-volume record extraction (far cheaper on API-call quota than REST pagination); **Tooling API** for automation/security metadata.
- Auth: JWT Bearer Flow for production (not the Username-Password flow used in early testing).
- Rate-limit governor tracking the rolling 24-hour API limit via the `Sforce-Limit-Info` header, with exponential backoff on `REQUEST_LIMIT_EXCEEDED`.
- API version pinned, with a periodic check against `/services/data/` to catch approaching deprecations.

This is the template every other connector (HubSpot, SuiteCRM) should follow — same contract, CRM-specific internals hidden behind it.

---



## 7. CRM API Interaction Rule (Core AI Safety Principle)

**The LLM must never directly communicate with a CRM API.** This is a hard architectural constraint, not a guideline.

```
LLM → Tool Call → Harness Runtime → CRM Connector → CRM API
```

- **LLM responsibilities:** reasoning, interpretation, recommendation generation, explanation.
- **Tools/components responsibilities:** API calls, data extraction, calculations, profiling, validation, detection algorithms.

This separation is what prevents hallucinated data (the LLM can't "remember" a wrong field value if it never touches raw API responses directly — it only reasons over structured tool output) and unsafe actions (the LLM has no code path that could ever write to a CRM, because that capability simply doesn't exist as a callable tool in v1).

---



## 8. Metadata Discovery Engine

**Phase 1 build target.** Responsibilities: authenticate, extract metadata, normalize it into one common schema across CRMs, store snapshots, detect changes, serve it to the assessment engine. light metadata discovery only that is more than enough for data quality.

### Metadata categories to capture (this is deliberately comprehensive — a shallow metadata model is the single biggest limiter on assessment quality later)


| Category                  | Fields to capture                                                                                                                                                             |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Object metadata**       | Object name, API name, type, description, created date, modified date, record count, ownership                                                                                |
| **Field metadata**        | Field name, API name, label, data type, length, required status, default value, formula (if any), unique constraint, indexed status, external ID flag, description, help text |
| **Relationship metadata** | Parent-child, lookup, master-detail relationships; cascade behavior                                                                                                           |
| **Automation metadata**   | Workflows, Flows, Validation Rules, Triggers                                                                                                                                  |
| **Security metadata**     | Permissions, Roles, Profiles, Field-level security                                                                                                                            |


Every one of these is a normalized field in the internal schema regardless of which CRM it came from — the connector's job is mapping each CRM's native concepts onto this common shape.

---



## 9. Metadata Storage & Versioning — Snapshot System

**Metadata must never simply overwrite previous data.** Every assessment run creates a new **snapshot**, not an update-in-place.

```
Snapshot 001 — Account Object — 20 fields
Snapshot 002 — Account Object — 25 fields
```

The system compares consecutive snapshots and detects:

- New objects / deleted objects
- New fields / removed fields / modified fields
- Changed automation
- Changed security rules

This snapshot history is what makes trend analysis, change auditing, and "what changed since last quarter" reporting possible — none of that works if metadata is overwritten in place.

---



## 10. Metadata Change Detection — CRM Evolution Engine

A dedicated engine that tracks how the CRM evolves over time by diffing snapshots (Section 9) and turning diffs into findings.

Example:

```
Detected: New Field — Customer_Status__c
Issue: Description missing
Result: Naming convention passed
```

**Generates:** change history, new findings, resolved findings (an issue that existed in Snapshot 003 but is gone in Snapshot 004 — closed automatically, not left stale), and trend analysis (is metadata health improving or degrading release over release).

---



## 11. Actual Data Assessment Engine

**Hard constraint: the platform must never permanently copy an entire CRM database.** This is both a cost control and a data-governance requirement (see Section 29).

Use **sampling, profiling, and aggregation** instead of full replication:

- Full scan (small objects only, where cost is negligible)
- Random sampling
- Stratified sampling (by record type, owner, creation cohort — avoids a sample that's accidentally 90% one Account type)
- Incremental scan (only new/changed records since last run)
- Recently-modified-record analysis (weight the sample toward what's actually being actively used)

---



## 12. Data Quality Assessment Dimensions

The system assesses data quality across these standard dimensions — a well-established data-governance framework, not something invented for this project, which makes findings easy to explain to any client regardless of CRM familiarity:


| Dimension                 | What it means                           | Example                                    |
| ------------------------- | --------------------------------------- | ------------------------------------------ |
| **Completeness**          | Required/expected data present          | Missing email addresses                    |
| **Accuracy**              | Values are correct                      | Incorrect or invalid values                |
| **Consistency**           | Same concept represented the same way   | `USA` / `US` / `United States` all present |
| **Validity**              | Values conform to expected format/rules | Invalid email/phone format                 |
| **Uniqueness**            | No unintended duplication               | Duplicate Account records                  |
| **Timeliness**            | Data is current                         | Stale, long-unmodified records             |
| **Referential Integrity** | Relationships resolve correctly         | Broken parent-child links                  |
| **Anomaly Detection**     | Unexpected statistical patterns         | Outlier values, sudden distribution shifts |


---



## 13. EDA Engine (Exploratory Data Analysis)

The EDA engine is the deterministic toolkit underneath the Data Quality Agent — it computes, the LLM interprets. Capabilities:

- Missing-value analysis (null ratios, segmented by cohort)
- Distribution analysis (shape, skew, dominant-value detection)
- Cardinality analysis (dead fields, over-free-text fields)
- Outlier detection (Z-score/IQR for numeric fields)
- Pattern detection (format/regex consistency, casing/whitespace issues)
- Correlation analysis (cross-field logical consistency, e.g., Close Date earlier than Created Date)
- Frequency analysis (value distribution, mode dominance)

*(Carried forward from the earlier draft: fuzzy/near-duplicate detection and semantic field-overlap comparison — e.g., the* `Name` *vs* `Full_Name__c` *case — remain the two highest-value checks for real-world CRM health and should be prioritized early within this engine, alongside completeness and format-consistency checks, before the more statistically involved correlation/distribution-shape analyses.)*

---



## 14. Playbook System

Playbooks are the foundation of governance — they define what "good" and "bad" look like, in a form both humans and the LLM can read.

**A Playbook rule defines:** rule ID, condition/trigger, severity, expected behavior, recommendation.

```
Rule ID: META_FIELD_001
Condition: Field description missing
Severity: Medium
Recommendation: Add business description
```

---



## 15. Playbook Types

Multiple playbook categories, loaded selectively per run by the Orchestrator:


| Playbook                        | Contains                                                                                                                 |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| **Generic CRM Playbook**        | Governance rules that apply regardless of which CRM (e.g., "every custom field needs a description")                     |
| **Salesforce Playbook**         | Salesforce-specific best practices (`__c` naming, Record Type usage, sharing rule patterns)                              |
| **HubSpot Playbook**            | HubSpot-specific rules (property groups, association label conventions)                                                  |
| **SuiteCRM Playbook**           | SuiteCRM-specific rules (module customization patterns)                                                                  |
| **Company Governance Playbook** | Customer-specific rules layered on top (e.g., "this client requires all Opportunities to have a Region field populated") |


This layered structure is what lets the same engine serve multiple clients with different governance standards without forking the codebase per client.

---



## 16. Rule Engine vs LLM — Clean Separation


| Rule Engine (deterministic) | LLM (judgment)                         |
| --------------------------- | -------------------------------------- |
| Deterministic checks        | Explaining findings in plain language  |
| Metric calculation          | Finding relationships between findings |
| Threshold validation        | Generating recommendations             |
| Rule execution              | Prioritizing actions                   |


The Rule Engine decides *whether a threshold was crossed*; the LLM decides *what that means and what to do about it*. Keeping these separate is what makes the system's output reproducible (Section 27 — same input always yields the same rule-engine result) while still getting natural-language judgment where it adds value.

---



## 17. Agentic AI Architecture — Named Agents

Harness-based agentic architecture with distinct agents, each with a narrow, well-defined responsibility (rather than one monolithic "assessment agent" trying to do everything):

- **Metadata Discovery Agent** — discovers CRM metadata via connectors
- **Metadata Assessment Agent** — evaluates metadata quality against Playbook rules
- **Data Profiling Agent** — runs EDA/profiling over sampled data
- **EDA Agent** — performs deeper exploratory analysis on profiling output
- **Data Quality Agent** — detects and classifies quality issues across the 8 dimensions (Section 12)
- **Recommendation Agent** — generates improvement recommendations from confirmed findings
- **Reporting Agent** — compiles assessment summaries into the final report
- **Monitoring Agent** — runs continuously (or on schedule) to track CRM changes between full assessments (feeds the CRM Evolution Engine, Section 10)

Each agent loads only the Playbook rules and Agent Skills relevant to its own job — keeping context small and behavior predictable per agent, rather than one agent trying to hold the entire Playbook in context at once.

---



## 18. Memory vs Knowledge Base — Clean Separation

These were previously conflated; keeping them distinct matters because they update on completely different cadences and serve different purposes.


| Knowledge Base (relatively static) | Memory (dynamic, per-tenant) |
| ---------------------------------- | ---------------------------- |
| CRM documentation                  | Previous assessment results  |
| Best practices                     | User feedback                |
| Governance standards               | Accepted exceptions          |
| Industry rules                     | False positives              |
|                                    | Historical context per org   |


The Knowledge Base is shared across all tenants (general CRM/data-governance expertise); Memory is tenant-specific and private (Section 26 — multi-tenant isolation applies here specifically).

---



## 19. MCP Integration

Evaluate MCP servers to standardize tool exposure to agents:

- **CRM MCP** — metadata retrieval, data querying (wraps the CRM Connector Framework, Section 6)
- **Analytics MCP** — profiling functions, EDA functions (wraps Section 13)
- **Knowledge MCP** — documentation, governance knowledge (wraps Section 18's Knowledge Base)

**Recommendation:** for Salesforce specifically, evaluate existing community/official Salesforce MCP servers before building a custom wrapper from scratch — likely shortens Phase 1 meaningfully. For HubSpot/SuiteCRM, assess similarly once the Salesforce connector pattern is proven.

---



## 20. Storage Architecture — Four Distinct Stores

Storage is deliberately split by data sensitivity/purpose rather than one shared database — this directly supports the "never copy the full CRM database" constraint (Section 11) and the multi-tenant isolation requirement (Section 26).


| Store                    | Contains                                                                                        | Recommended tech                                                                                                         |
| ------------------------ | ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| **Transaction Database** | Users, tenants, CRM connections, assessments, findings, recommendations                         | PostgreSQL                                                                                                               |
| **Metadata Store**       | CRM schemas, objects, fields, relationships, snapshots                                          | PostgreSQL (structured) or a document store if schema variability across CRMs makes a flexible shape easier              |
| **Data Profile Store**   | **Never raw CRM data** — only null %, unique counts, distributions, statistics, quality metrics | PostgreSQL or a lightweight analytics store (e.g., DuckDB for local profiling, aggregated results persisted to Postgres) |
| **Findings Store**       | Issues, evidence, severity, confidence, recommendations, status                                 | PostgreSQL (part of or alongside the Transaction DB)                                                                     |


---



## 21. Health Score Engine

Produces a single composite score plus category breakdowns:

```
CRM Health Score = 85%
```

**Categories contributing to the score:** Metadata Health, Data Quality, Security, Automation, Governance, Documentation.

*(Open decision — flagged in Section 30: the exact weighting formula across these categories needs to be defined and agreed, e.g., is Data Quality weighted higher than Documentation completeness? This should be configurable per Company Governance Playbook, not hardcoded, since different clients will value these differently.)*

---



## 22. Recommendation Engine

Every recommendation includes:

- Recommended action
- Priority
- Business impact
- Technical impact
- Estimated effort

This structure is what lets the Recommendation Agent (Section 17) prioritize a backlog of findings into something an admin can actually action, rather than a flat list of issues with no sense of what to fix first.

---



## 23. Human Approval Workflow

**AI recommendations never directly modify CRM systems** — this reinforces the Section 7 constraint at the workflow level, not just the API level.

```
Finding → Recommendation → Admin Review → Approve/Reject → Execution → Verification
```

Even once "Agentic remediation" (Section 1's long-term goal) is built, this workflow doesn't disappear — execution still requires explicit human approval, and a verification step confirms the change had the intended effect before the finding is marked resolved.

---



## 24. Scheduler & Continuous Monitoring

Support multiple trigger types, not just manual runs:

- Manual assessments (on-demand)
- Daily / weekly / monthly scheduled assessments
- Metadata-change-triggered assessments (the Monitoring Agent, Section 17, detects a schema change and kicks off a targeted re-assessment of just the affected object, rather than waiting for the next full scheduled run)

---



## 25. Notification System

- Email
- Microsoft Teams
- Slack
- In-app notifications
- Webhooks (for integrating into whatever else a client already uses — e.g., auto-filing a Jira ticket for a high-severity finding)

---



## 26. Multi-Tenant Architecture

Each tenant (client org) must have fully isolated:

- CRM connections
- Metadata
- Data profiles
- Assessments
- Memory
- Reports

**Isolation approach:** tenant_id scoping enforced at the database layer (row-level security in PostgreSQL is a strong option here) rather than relying purely on application-layer filtering — this is a meaningful security hardening point worth calling out explicitly, since application-layer-only isolation is a common source of cross-tenant data leaks in multi-tenant SaaS products.

---



## 27. Observability

Track, per run and in aggregate:

- API calls (per CRM, per tenant — feeds rate-limit governance)
- Agent execution (which agents ran, in what order, how long each took)
- Tool execution (every tool call an agent made, and its result)
- Token usage (per agent, per run — feeds cost control and per-tenant cost allocation, see Section 30)
- Errors
- Performance
- Assessment duration

This data should feed a standard observability stack (whatever Rolustech/the team already uses) rather than a bespoke logging solution.

---



## 28. CI/CD Development Strategy

**Source control:** Git, branch strategy, pull requests, mandatory code review.

**CI pipeline (automatic on every PR):** build, unit tests, integration tests, static code analysis, security scanning, dependency vulnerability checks. *(Additionally: Playbook YAML files should be schema-validated in CI, and ideally dry-run against a small seeded test dataset — a malformed or overly broad rule should fail the pipeline before merging, not surface as noisy false positives in production.)*

**CD pipeline:**

```
Development → QA → UAT → Production
```

Includes: environment-specific configuration, secrets management (never hardcoded), database migrations, automated deployment, and a defined rollback strategy for each environment stage.

---



## 29. Infrastructure & Security

- Secrets Manager (Vault / AWS Secrets Manager / Azure Key Vault) for all CRM credentials and API keys — never in code or `.env` files committed to a repo
- Encryption at rest and in transit
- Authentication and Authorization at the platform API level (distinct from each CRM's own auth)
- Role-based access control (platform-level roles: admin, analyst, viewer — distinct from CRM-level roles)
- Audit logs (who ran what assessment, who approved what recommendation)
- Tenant isolation (Section 26)

---



## 30. Gaps I'm Flagging (Not in the Original Spec — My Own Additions)

A few things a commercial-grade version of this product will need that weren't explicit in the discussion, worth deciding on early rather than retrofitting later:

1. **Health Score weighting methodology** — Section 21 defines the categories but not how they combine into one number. This should be a configurable weighting (per Company Governance Playbook) rather than a hardcoded formula, since different clients will reasonably disagree on what matters most.
2. **Per-tenant cost allocation / usage metering** — if this becomes a real commercial product serving multiple clients, LLM token usage and API call volume need to be tracked per tenant (Section 27 already tracks this technically) and tied into whatever pricing/billing model the product eventually has.
3. **Data residency & compliance** — since sampled CRM data may include PII, and this is explicitly multi-tenant, GDPR/data-residency questions (where is the Data Profile Store hosted, how long is Memory retained, right-to-deletion handling per tenant) need an explicit answer before any real client data flows through this, not an implicit assumption.
4. **Evaluation/regression testing for the AI layer specifically** — beyond standard CI/CD (Section 28) for code, the Playbook + Agent behavior needs its own test suite: a seeded sandbox CRM org with known, labeled issues, run through the pipeline regularly to catch prompt/rule regressions before they reach a real client — this is a different discipline from normal software testing and deserves its own line item in the roadmap.
5. **Disaster recovery / backup strategy** for the four storage layers (Section 20) — not mentioned in the original spec, but standard for anything called "enterprise-grade."
6. **A versioned Tool Registry** — as the number of toolkit functions grows (EDA checks, connector methods, MCP-exposed tools), a central registry of what tools exist, their input/output contracts, and which agents are permitted to call which tools keeps the Harness's tool-routing logic maintainable as the system scales past the initial handful of functions.

---



## 31. Development Roadmap


| Phase              | Deliverable                                                                                                                                                     |
| ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Phase 0 (Done)** | API authentication tested for Salesforce, HubSpot, SuiteCRM                                                                                                     |
| **Phase 1**        | FastAPI backend skeleton + CRM Connector Framework (common interface) with Salesforce connector fully built first; Metadata Discovery Engine + snapshot storage |
| **Phase 2**        | HubSpot + SuiteCRM connectors against the same interface; Metadata Playbook v1 (generic + per-CRM) + Metadata Assessment Agent                                  |
| **Phase 3**        | Actual Data Assessment Engine (sampling strategies) + EDA Engine + Data Profiling/EDA/Data Quality Agents                                                       |
| **Phase 4**        | Assessment Orchestrator formalized (workflow sequencing, retries, status tracking) + Harness hardening (structured output, guardrails, idempotency)             |
| **Phase 5**        | Memory + Knowledge Base separation implemented; Recommendation Agent + Human Approval Workflow                                                                  |
| **Phase 6**        | Health Score Engine + Reporting Agent + basic report export via API                                                                                             |
| **Phase 7**        | Scheduler + Monitoring Agent (continuous/change-triggered assessments) + Notification System                                                                    |
| **Phase 8**        | Multi-tenant hardening (row-level isolation), Observability stack integration, CI/CD pipeline maturity (including Playbook validation)                          |
| **Phase 9**        | Optional web UI (React/Next.js) consuming the FastAPI backend; Power BI export as an additional reporting surface                                               |
| **Phase 10**       | Evaluation/regression test suite for the AI layer (seeded sandbox); address Section 30 gaps (cost metering, compliance posture, DR strategy, Tool Registry)     |


---



## 32. Summary

This is now a genuine platform architecture, not a script: a **CRM Connector layer** that isolates all vendor-specific logic, a **deterministic toolkit** (Metadata Discovery, EDA, Data Quality checks) that the Rule Engine runs and the LLM only interprets, a **layered Playbook system** (generic → per-CRM → per-company) that lets one engine serve many clients with different governance standards, a **named multi-agent architecture** with each agent narrowly scoped, a **four-way split storage model** that never copies raw CRM data, and a **human-approval gate** that stays in place even once agentic remediation exists. The FastAPI backend is the real v1 deliverable; the web UI is a later, optional layer on top of it.

---



# ADDENDUM (v4) — Reconciling Phase A Implementation, Scaling Strategy, Playbook Framework, and LLM/Skills Decoupling

*This addendum reconciles the actual Phase A build (SF DQ Tool Foundation — CLI-first, no FastAPI, Salesforce-only, deterministic rule engine, zero LLM dependency) with the enterprise architecture above, and answers the open questions raised: packaging/distribution, scaling data access, the comprehensive Playbook module framework, and where Agent Skills actually plug in.*

## A. Where Phase A Sits in the Bigger Picture

Phase A is not a detour from the blueprint — it **is** the blueprint's Rule Engine + CRM Connector layers (Sections 6, 13, 16), built standalone and correctly with zero LLM/Orchestrator/Harness dependency before those layers exist. This is the right build order: prove the deterministic core works and produces trustworthy findings, *then* wrap reasoning, orchestration, and multi-tenancy around it.

**Revised phase mapping:**

- **Phase A (current):** CRM Connector (Salesforce) + Sampling/Profiling + Playbook engine + deterministic Rule Runners → findings JSON. No LLM anywhere in this phase.
- **Phase B (next):** Add the LLM reasoning layer *on top of* Phase A's findings — explanation, prioritization, semantic comparisons (e.g. `Name` vs `text_name`) — via Agent Skills (Section E below). Still CLI-first; LLM becomes one more pluggable dependency, not a rewrite.
- **Phase C:** Orchestrator, Harness formalization, multi-CRM (HubSpot/SuiteCRM), FastAPI, multi-tenancy, storage split — this is where the rest of the original blueprint (Sections 1-29) becomes relevant.

You are not behind schedule or off-track — Phase A is exactly the right first slice.

## B. Packaging & Distribution ("npx-style" plug-and-play) — and the LLM Dependency Question

**Clarifying the actual dependency:** Cursor is only the IDE you used to *write* the code — it is not, and must never become, a runtime dependency of the shipped tool. Right now, Phase A has **zero LLM dependency at all** — the rule engine is pure deterministic Python (playbook YAML → rule runners → findings). This is worth stating plainly because it resolves the core confusion: the tool works completely standalone today, with no AI model involved anywhere.

**Distribution approach (Python equivalent of** `npx`**):**

- Package as a proper Python package with a console-script entry point (`pyproject.toml` → `[project.scripts] crm-health = "crm_health.cli:main"`), published to PyPI.
- Anyone installs via `pipx install crm-health-assessment` (pipx is the Python-world equivalent of `npx` — installs a CLI tool in an isolated environment without polluting the user's global Python) or `pip install` inside a virtualenv.
- They then create their own `configs/connections.yaml` (from your `.example.yaml` template) with their org credentials, and run `crm-health assess --connection their-org --playbook salesforce/data_quality_v1` — exactly your current Phase A pattern, just installable instead of clone-and-run.

**When Phase B adds the LLM layer, keep it exactly as pluggable as auth already is:**

```
ReasoningProvider (interface)
  ├── NoOpReasoning        ← default; Phase A behavior, pure deterministic findings
  ├── AnthropicReasoning   ← user supplies their own Claude API key via env var
  ├── OpenAIReasoning      ← user supplies their own OpenAI key
  └── LocalModelReasoning  ← optional, for orgs that require on-prem/no-external-API
```

The tool never bundles or depends on a specific LLM vendor — it's a config choice (`reasoning.provider: anthropic`, `reasoning.api_key_env: ANTHROPIC_API_KEY`), exactly the same pattern your `AuthProvider` interface already establishes for Salesforce auth (Client Credentials → JWT). Running `crm-health assess` with no reasoning provider configured still works and just skips the explanation/prioritization layer — deterministic findings only. This is the cleanest way to make the LLM layer genuinely optional rather than a hard dependency.

## C. Scaling Data Access — Millions of Records, Hundreds of Fields, All Objects

This is the most important open technical question, so treating it directly and concretely:

**1. Never pull raw rows for aggregate questions — push computation into SOQL itself.**
Most of your rule types (null ratio, picklist distribution, duplicate key counts) don't actually need row-level data transferred at all. Salesforce SOQL supports aggregate functions directly:

```sql
SELECT COUNT(Id), Industry FROM Account GROUP BY Industry
SELECT COUNT(Id) FROM Contact WHERE AccountId = null
```

A null-ratio check across a million-row object becomes **one aggregate query returning a handful of numbers**, not a million-row extract. This should be the default strategy for every rule type that's fundamentally a count/ratio/distribution question (completeness, most of validity, most of consistency) — reserve actual row sampling only for checks that genuinely need to inspect individual record content (fuzzy duplicate matching, semantic field comparison, format-pattern inspection).

**2. For checks that do need row-level sampling, scale the sampling strategy by object size**, not a single fixed threshold:

- **Small objects (< 5k):** full scan, as you already have.
- **Medium (5k–500k):** stratified/random sample capped at your existing 10k row default.
- **Large (500k–millions):** use **Bulk API 2.0 with PK Chunking** (splits the query into ID-range chunks server-side) so large extracts don't hit REST timeout/row limits — pull only the sample size needed per chunk, not the whole object, and discard after profiling exactly as your current design already does.

**3. Hundreds of fields per object → prioritize, don't brute-force every field.**
Not every field deserves the same DQ attention. Use `describe` metadata to auto-prioritize which fields get row-level checks:

- Required fields, unique/external-ID fields, and fields referenced by other Playbook rules (e.g. any field a Business Rule depends on) → always checked.
- Fields with very low usage (via an aggregate `COUNT()` where the field is non-null, computed cheaply as in point 1) → deprioritized or flagged separately as a "possibly unused field" finding (this doubles as your Metadata Validation / field-usage checks — see Section D, Module 8).
- This turns "hundreds of fields" from a brute-force problem into a **tiered check strategy** driven by metadata, not a fixed loop over every field with equal cost.

**4. All objects → object-level worker pool, not sequential brute force.**
Process objects in parallel (bounded worker pool, respecting the Salesforce rate-limit governor from Section 6) rather than one at a time; prioritize by configured allow-list + record count, so a run against a huge org still completes in reasonable time by working on multiple objects concurrently within the API rate budget.

**Net effect:** the tool scales to millions of records not by ever holding them in memory, but by (a) doing most quality math as aggregate queries computed server-side by Salesforce itself, (b) sampling only where row-level content genuinely matters, and (c) tiering field/object coverage by metadata-driven priority rather than treating every field/object as equally expensive to check.

## D. Comprehensive Playbook Module Framework

Your proposed 12-module structure is sound and matches how real data-quality frameworks (DAMA-DMBOK, Great Expectations' dimension model, ISO 8000) organize rules — completeness, validity, consistency, accuracy, uniqueness, and timeliness are the widely-recognized "core six" data quality dimensions across these sources; referential integrity, standardization, metadata validation, business rules, governance/ownership, and security/compliance are the correct CRM-specific and enterprise-governance extensions on top of that core six.

A **separate companion document** (`CRM_Health_Assessment_Playbook_Reference.md`, provided alongside this blueprint) contains the full module-by-module breakdown with concrete, runnable rule examples grounded in these frameworks plus Salesforce-specific mechanisms (Optimizer's Field Usage Report, native Duplicate/Matching Rules, `describe` metadata) — see that file for the complete reference used to seed your YAML playbooks.

**One important structural clarification worth internalizing now:** most of the "20 rules" or "35 rules" per module are not 20 hand-written distinct rule bodies — they're typically **one parametrized rule template applied across many field/object combinations** (e.g., one `field_null_ratio` rule type, instantiated once per required field across every object = many "rules" in your count, one code path in the rule engine). This is exactly the pattern your current `SF_DQ_REQUIRED_NAME_001` rule already demonstrates with its `fields: {Account: [Name], Contact: [LastName], ...}` structure. Reaching the target counts is mostly a matter of systematically enumerating field/object/threshold combinations per module using this pattern, not writing 250 bespoke rule bodies from scratch — the companion document's rule templates make this concrete per module.

**Business Rules (35) is intentionally the largest module** because it's inherently the "Company Governance Playbook" layer from Section 15 — client/org-specific logic that can't be generic (e.g., "Closed Won Opportunities must have Amount > 0", "Region is required on Opportunity for this client's reporting"). Expect this module to keep growing per client engagement; it's structurally different from the other 11 (which are largely reusable across any Salesforce org).

**On your specific examples** (test_score, cascade field check, duplicate check, storage efficiency, field usage): these map cleanly onto the module structure — field usage and storage/performance checks belong in **Metadata Validation** (Module 8) and are directly modeled on Salesforce's own Optimizer Field Usage Report concept; cascade/lookup integrity belongs in **Referential Integrity** (Module 6); duplicate detection belongs in **Uniqueness** (Module 5), and should include both your own fuzzy-matching logic *and* a check on whether the org's native Salesforce Duplicate/Matching Rules are even enabled and correctly configured — checking the governance mechanism itself, not just its output, is a distinct and valuable rule in its own right. I did not find a standard "Salesforce test_score" as an official metric — it's possible this refers to Salesforce's own **Health Check score** (a security-configuration score, separate from Optimizer) — worth clarifying if you have a specific source for that term, since it may warrant its own module rather than being folded into an existing one.

## E. Where Agent Skills Fit (Answering Your Question Directly)

**Skills are irrelevant to Phase A** — there is no agent yet, so there's nothing for a Skill to be loaded into. They become relevant starting in **Phase B**, once the `ReasoningProvider` (Section B) is wired in. At that point:

- `salesforce-dq-interpretation` **skill** — how to read Phase A's findings JSON and produce human-readable explanations/prioritization (the first and most immediate use).
- `duplicate-review` **skill** — specifically for judging fuzzy-match candidates from the Uniqueness module (is "Acme Corp" vs "Acme Corporation" really the same company, using sampled context beyond just string similarity).
- `semantic-field-comparison` **skill** — the `Name` vs `text_name` case; only meaningful once the LLM layer exists.
- `playbook-rule-authoring` **skill** — for the later capability of the agent proposing new Playbook rules from repeated findings patterns (Section 7 governance workflow).

Each of these would live as a `SKILL.md` (+ helper scripts if needed) loaded by the `ReasoningProvider` only when Phase B's reasoning step runs — completely decoupled from Phase A's deterministic core, exactly like the LLM dependency itself.