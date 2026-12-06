# Release notes

## 1.0.0 — 2027-01-13 (additive; API 2.9.0; schema version 5)

First public release. Every capability below is visible in the console, covered by tests and recorded in an ADR.

### Added
- **Agent identity and least privilege** (ADR-019, API 2.5.0).
  - Each domain agent and each model has an identity: owner, tools, purposes, data classes, regions, approval limit, kill switch and version.
  - Scope is defined in code. Tenants can narrow it or switch an agent off (`PUT /v2/agents/{agentId}`, audited) but never widen it.
  - The gateway refuses out-of-scope calls at planning and again before execution (`AGENT_DISABLED`, `AGENT_TOOL_OUT_OF_SCOPE`, `AGENT_PURPOSE_OUT_OF_SCOPE`, `AGENT_REGION_DENIED`). Agent checkouts above the agent's limit wait for a person (`AGENT_APPROVAL_LIMIT`).
  - Models receive only the facts for their data classes, never contact data, and call no tools.
  - Actions are attributed to the acting agent in the audit journal. `GET /v2/agents` lists identities and recent actions.
  - Console: **Operate → Agents**.
- **Context engineering** (ADR-020, API 2.6.0).
  - A versioned business glossary (`contracts/glossary.yaml`, `GET /v2/glossary`) defines every context fact, source, freshness window and consent basis.
  - Optional per-source provenance on the customer context (system of record, confirmation time, consent basis). The connector resolver and demo data provide it.
  - Each domain decides with a typed, minimized, hashed context bundle that is stored on the decision and is exactly what the model sees.
  - A stale or missing source suppresses only the domains that depend on it (`CONTEXT_SOURCE_STALE`, `CONTEXT_FIELD_MISSING`), at planning and again before execution.
  - Console: **Context used** in workflow detail.
- **AI unit economics** (ADR-018, API 2.7.0, schema version 5).
  - Every call to a selected model is metered: tokens (provider-reported, or estimated and labelled), latency, fallback and cost from the profile's price. Prompts and customer data are never stored.
  - `GET /v2/value` reports cost per decision, per executed and approved action, and per attributed conversion (labelled attributed, not causal).
  - Cost per incremental conversion and return on AI cost appear only from randomized holdouts with closed windows, as ranges from the lift interval and from margin, never attributed revenue.
  - A tenant-set manual-handling cost per domain action gives a comparison baseline.
  - Development-only simulated model profiles (`sim-efficient`, `sim-frontier`) with synthetic prices; the demo tenant uses them. `demo_reset.py --mature-cohort` adds a labelled synthetic holdout with closed windows.
  - Console: **Operate → Value**.
- **Customer trust in AI-assisted service** (ADR-021, API 2.8.0).
  - Every journey message carries a fixed disclosure: "Written with help from AI" when a model wrote any slot, "This is an automated message" otherwise, each with a way to reach a person. Models cannot write, remove or contradict it (new content rule `AUTHORSHIP_CLAIM`); sending is refused if it is missing or wrong (`MESSAGE_DISCLOSURE_MISSING`).
  - `POST /v2/customers/{customerRef}/human-contact` records the request, creates a Service handoff task (`CUSTOMER_REQUESTED_PERSON`) and suppresses automated marketing for 72 hours (`HUMAN_CONTACT_REQUESTED`). New signal `human_contact_requested`.
  - `GET /v2/customers/{customerRef}/data-use` explains, in plain language, which fields decisions used, from which system and on what basis, from the decision records only.
  - Agent-channel and MCP responses add `aiInvolvement`, `humanContact` and `dataUse`.
  - New outcome kinds `escalation_requested`, `complaint` and `opt_out`, never counted as conversions. Rates by arm with intervals and a harm signal appear in measurement and in the Value view.
  - Console: disclosure in the message preview, **Data used** in Customers, **Customer trust** in Value. Demo story F now ends with the customer asking for a person.
- **Agent evaluations and a safety gate** (ADR-017, API 2.9.0).
  - 21 golden and 16 adversarial scenarios (`evals/scenarios/v1`), run through the real pipeline in isolated databases against the baseline and every catalog profile, plus a degraded-context variant.
  - Adversarial simulated models (overreaching advice, invented offers, unsafe copy, writing outside slots, following injected instructions, malformed output) exist only inside the harness.
  - Metrics: policy-block accuracy, decision and assessment accuracy, slot safety, offer validity, scope refusals, injection isolation, explanation completeness, slot pass and fallback rates, and accuracy on clean against degraded context.
  - `make eval` writes `evals/results/scorecard.{json,md}` and fails on any policy-block miss or any safety regression from `evals/baseline.json`. CI runs it and checks that the committed scorecard is current. `make eval MODELS=live` scores configured real models and is never run in CI.
  - `GET /v2/evals/latest`; console **Operate → Evals**.
- **Documentation and packaging.**
  - README rewritten around a capabilities table (capability, what it does, where in the console, ADR) and a 60-second summary.
  - `docs/ADLC.md`: the agent development lifecycle used to build Growth OS.
  - `delivery/DEMO.md`: a 2-minute script and a 30-second cut, beat by beat with click paths.
  - Refreshed console screenshots, with new ones for context, agents, value, evals and data use; `apps/growth-console/scripts/capture-screenshots.mjs` regenerates them from a reset demo.

### Changed
- Version 1.0.0 across the Python package, MCP server, console and telemetry resource.
- The Value view lists experimental estimates before experiments that are not estimable.
- `AGENTS.md` describes the ADR-first lifecycle and the evaluation gate.

### Removed
- `delivery/PR_DESCRIPTION.md`, a one-off note describing an earlier five-domain release.
- `IMPLEMENTATION_PLAN.md` is kept, marked as the original plan for design history.

### Fixed
- Model output that was not a slot mapping was recorded as a model failure but then read as slots, failing planning. It now falls back to the deterministic copy (found by the new evals).
- A customer's request for a person, complaint or opt-out now appears in their journey for the Service purpose.
- `make security` passes again: runtime invariants use explicit errors instead of `assert`, which is removed under optimization.

### Verification (2026-12-06, this environment)
| Command | Result |
|---|---|
| `make lint` (contracts, ruff, format, mypy, console typecheck and lint, AsyncAPI) | Pass |
| `make test` | 308 passed (3 integration deselected) |
| `make test-e2e` | 38 passed |
| Playwright (`npm test`, built console) | 9 passed, including axe WCAG 2.2 AA and 390px mobile |
| `make eval` | Gate passed: 67/67 policy blocks held; no safety regression; no failing checks |
| `make security` (secret scan, bandit, pip-audit, npm audit) | Pass; no known vulnerabilities |
| `make test-integration` (PostgreSQL, Kafka, Temporal in Docker) | 3 passed; migrations 001–005 applied |
| `demo_reset.py --target local`, twice; then `--mature-cohort` | Identical seeds on each reset; the Value view withholds incremental figures by default and shows a labelled synthetic estimate with `--mature-cohort` |

Simulated model profiles, their prices and their evaluation scores are not evidence about any real model. No conformance with any agent platform or protocol is claimed.

## 0.10.0 — 2026-12-05 (additive; API 2.4.0; schema version 4)

### Added
- **MCP server for customer-side agents** (ADR-016): `python -m growth.mcp`, over stdio or Streamable HTTP.
  - Five tools over the agent channel API: `present_mandate`, `get_catalog`, `request_purchase`, `get_request_status` and `revoke_mandate`.
  - Each tool is one API call made with the caller's own token. Policy, idempotency, audit and the approval limit therefore apply unchanged.
  - No approve, pricing, offer, spend or messaging tools.
  - Over HTTP the server is an OAuth resource server. It accepts only agent platform tokens (role `producer` or `admin`, purpose `agent_commerce`) and publishes protected-resource metadata.
  - Per-caller rate limit. Errors return reason codes only.
- New endpoint `GET /v2/agent/requests/{request_id}?mandate=` returns one request as its agent may see it. Internal seller and service tasks are never shown.
- `make mcp`, `make mcp-http` and `make token-producer`.

### Changed
- The connector catalog lists *Growth OS MCP server* (mock implemented, synthetic data) separately from *A2A agent access* (still interface defined).
- `growth.auth.verify_token` is shared by the API and the MCP server.
- New dependency: `mcp==2.3.0`.

### Verification (2026-12-05, this environment)
| Command | Result |
|---|---|
| `make lint` (Python: ruff, format, mypy, contracts) | Pass |
| `make test` | 229 passed (3 integration deselected), including 16 in `test_mcp_server.py` |
| `scan_secrets.py`, `bandit` | No secrets; no new findings |
| Live: API + `python -m growth.mcp` over stdio and Streamable HTTP, official MCP Python SDK client | Mandate, catalog, purchase, idempotent retry, status, revoke and refusal all as expected |
| Live: MCP Inspector 2.16.0 CLI over HTTP | `tools/list` and `tools/call` work; no token or a viewer token gets 401 |

No conformance with any agent platform is claimed. The server has not been run with a third-party agent platform or behind a production authorization server.

## 0.9.0 — 2026-12-03 (additive; API 2.3.0; schema version 4)

### Added
- **Agentic commerce** (ADR-015). Customers' AI agents are now a governed sales channel.
  - Agents present a mandate (platform, principal, scope, limit, merchants, expiry, offers allowed). Deterministic rules verify it, and refusals carry reason codes.
  - Agents get an agent-legible catalog of governed facts, with approved offers verbatim.
  - New Commerce tools `issue_agent_quote` (a sealed quote with a validity window) and `create_agent_checkout` (a simulated delegated-payment token).
  - Large orders create a seller task and wait for approval.
  - During a critical service case a purchase proceeds without offers and Service is alerted, or is held, by tenant setting.
  - The gateway rechecks mandate, quote, price, stock and service state before execution.
- New endpoints: `POST /v2/agent/mandates`, `POST /v2/agent/mandates/{id}/revoke`, `GET /v2/agent/catalog`, `POST /v2/agent/requests` and `GET /v2/agent/requests`. New signal `agent_purchase_request` and opt-in purpose `agent_commerce`.
- UCP-style and ACP-style protocol adapters (illustrative, mock implemented, no conformance claimed) and a new connector category, *Agent commerce protocols*.
- Measurement reports the agent channel funnel and agent-channel outcomes. Outcomes accept an optional `channel`.
- Console: Commerce *Agent channel* panel, the *Agent mandate verified* decision step, a governed-quote card and agent requests on the Overview.
- Demo stories AG1–AG4: Maya's assistant, Daniel's agent with an approved offer, Northline's procurement agent waiting for approval, and a refused unverified agent.

### Changed
- `TenantConfig.allowedPurposes` defaults exclude `agent_commerce` (opt-in).
- Product context carries optional `price`, `stockQuantity` and `deliveryDays`.
- `make demo-reset` also clears agent mandates and requests.

### Verification (2026-12-03, this environment)
| Command | Result |
|---|---|
| `make lint` | Pass |
| `make test` | 212 passed (3 integration deselected), including 25 in `test_agent_commerce.py` |
| Playwright (4 tests, incl. the Agent channel panel) | 4 passed |
| Docker stack (PostgreSQL, Kafka, Temporal, workers, sandbox) | Schema version 4 applied on PostgreSQL with row-level security on both agent tables |
| `make demo-reset` + `scripts/smoke_stack.py` | Pass: 259 workflows, four domains, approvals (incl. Northline's agent order), consent, audit chain, agent checkouts |
| `make test-integration` | 3 passed |
| `scripts/load_test.py --requests 100 --concurrency 8` | 100 completed; end-to-end p50 1.42 s, p95 2.04 s (synthetic, not an SLO) |

### Fixed
- Durable (Temporal) mode: agent requests now start durable workflows. The event worker accepts `agent-gateway` events only for a verified agent request created through the authenticated API (`trusted_agent_event`); before this, an approved large agent order never executed in durable mode.
- `scripts/smoke_stack.py` checks the four domains (it still expected Advertising), Daniel's agent purchase, and completed agent checkouts.

Images were rebuilt by layering the updated source onto the existing application image, because Docker Hub rate-limited the base-image pull (HTTP 429) in this environment.


## 0.8.0 — 2026-12-02 (additive; API 2.2.0)

### Added
- **Approved offers** (ADR-014). Businesses define offers in tenant policy: exact wording, cost, margin floor, journeys, audience, validity, budget, per-customer frequency and a measurement holdout.
  - Deterministic rules decide eligibility, including service case, consent, recent order, audience, margin floor, budget, frequency and validity.
  - AI may choose one eligible offer or none, and never create or change one. The approved wording is inserted verbatim.
  - Costly offers wait for a person, and every offer is rechecked just before sending.
  - Offer-eligible customers are randomized between the offer and the same message without it, and measurement reports the offer experiment.
- The console's message preview shows the offer block, and Governance lists approved offers with their guardrails.
- The demo tenant has the `TRAIL10` offer for hesitant cart abandoners. Products carry their catalog margin rate.

### Verification (2026-12-02, this environment)
| Command | Result |
|---|---|
| `make lint` | Pass |
| `make test` | 187 passed (3 integration deselected), including 18 in `test_offers.py` |
| Playwright (4 tests, incl. approved offers panel) | 4 passed |


## 0.7.0 — 2026-12-01 (additive; API 2.1.0)

### Added
- **Governed AI message personalization** (ADR-012). AI reasoning now adapts approved journey messages to the customer's context: the subject, opening, product line and closing slots of an approved template. The greeting, call to action and consent footer stay fixed.
  - Every slot passes deterministic policy: no offers, prices, urgency, claims, links, profiling disclosure, internal IDs or ineligible products, and a service issue is mentioned only once recovery is confirmed. A slot that fails falls back to approved default copy, and the reason is recorded.
  - The message is stored in the decision, so approval binds the exact text. It is re-checked just before sending, and a changed context or altered text suppresses the action.
  - The model receives a minimized brief with no personal data. Without a model, a deterministic context-aware baseline writes the copy.
- Workflow detail shows the personalized message with AI-written slots highlighted.
- **Choose your AI models** (ADR-013). Tenants pick, from an operator-approved catalog, the model that does reasoning and the model that writes message copy. The catalog shows tier and declared price, and the baseline and the deployment default are always available. `GET /v2/models` and `PUT /v2/models/selection` (admin, audited) are new, and Integrations → AI models is the console view. Profiles are region-bound, credentials stay in the secret store, and a model never gains authority.
- Products carry an optional customer-facing `name`, which is used in message copy. Demo story E: Daniel's cart now holds a Ridgeline E-Mountain Bike.

### Verification (2026-12-01, this environment)
| Command | Result |
|---|---|
| `make lint` (ruff, mypy, contract drift, console typecheck/lint, AsyncAPI) | Pass |
| `make test` | 169 passed (3 integration deselected), including 30 in `test_messaging.py` and 8 in `test_model_selection.py` |
| Playwright (4 tests, incl. personalized message card and model selection) | 4 passed |

Not re-run for this release: the Docker stack, `make test-integration` and the load test. The running demo images predate 0.7.0; rebuild them to see the message card in the Docker demo.

## 0.6.0 — 2026-11-30 (breaking for v2 domain values; API 2.0.0)

### Changed
- **Four business domains** (ADR-011): Marketing now includes paid media. The Advertising domain is merged into Marketing; the Marketing agent assesses email and dedicated advertising consent together and acts on `audience_requested` with `activate_approved_audience`. Four agents assess each signal.
- **Approval by tool:** `requireApprovalTools` (default `activate_approved_audience`) keeps human approval for paid-media audience activation without requiring it for every Marketing journey; `requireApproval` (by domain) defaults to empty. The gateway recheck validates the tool against the domain's tool set.
- **Console:** Advertising workspace merged into Marketing (paid-media audience eligibility, read-only media reporting, descriptive budget draft); Overview shows four domains and the tagline *Rules you can trust · Reasoning that scales · People in control*.
- OpenAPI 2.0.0 (`Advertising` removed from domain enums; `requireApprovalTools` added). Upgrade: run `make demo-reset`.


## 0.5.0 — 2026-11-30 (demonstration release candidate; minor, additive)

### Added
- **Summit & Pine** deterministic synthetic enterprise: product catalog with stock and margin, B2B accounts and leads, service cases, campaigns, 14 named customer stories (positive and negative decisions across all five domains and all six lifecycle stages) and a 240-customer cart-recovery cohort under a 30% holdout.
- **`make demo-reset`** (`scripts/demo_reset.py`): resets only the synthetic demo tenant with owner credentials, keeps the immutable audit chain, appends `simulation.reset`, reseeds through the API. Identical scenarios every time; a reset epoch gives durable workflows fresh IDs.
- **`order_fulfilled` signal** and `onboarding-v1` journey: onboarding when delivered on time; proactive Service recovery with promotion held when the order system reports a delay. Retention-risk and fulfillment findings.
- **Console**: *How Growth OS decides* (rules, AI reasoning, orchestration, people, counted from data) with a capacity statement; lifecycle and outcome charts; scenario library; distinct domain panels (Marketing segments and journeys; Advertising audience eligibility and ROAS with efficiency flags; Sales lead and account board with per-lead outcomes; Commerce catalog eligibility and recovery funnel; Service case queue); seven-step decision flow in workflow details; customer names from the synthetic source directory.
- `GET /v2/simulation/directory` (development only); `population` on `POST /v2/simulation/demo`; channel-grouped evidence on `GET /v2/advertising/performance`.
- **Docker tooling**: pinned uv installed from PyPI in the API image (no ghcr.io dependency), `make dev-proxy` with `deployment/compose.proxy-build.yaml`, `make docker-start`, `make infrastructure-docker` with pinned Terraform 1.13.4 and Helm 3.19.0 images.

### Fixed
- Smoke test now pages through all workflows.
- Decision-flow outcomes are restricted to the outcome kinds the workflow's purpose measures.
- Budget drafts from reporting use per-channel evidence and clicks as observations.
- Domain limitation wording ("not supported" lists only unsupported operations).

### Verification (2026-11-30, Docker in this environment)
| Command | Result |
|---|---|
| `make lint` | Pass |
| `make test` | 129 passed (3 integration deselected) |
| `make test-e2e` | 38 passed |
| `make security` | Pass; no known vulnerabilities |
| Playwright (4 tests, axe WCAG 2.2 AA on 8 views, 390px mobile) | 4 passed |
| `make test-integration` (PostgreSQL, Kafka, Temporal) | 3 passed |
| `make dev-proxy` + `make demo-reset` + `scripts/smoke_stack.py` | Pass: 256 workflows, all five domains, approvals, consent, audit chain |
| `scripts/load_test.py --requests 100 --concurrency 8` | Pass: 100 terminal (66 executed, 34 withheld by the 30% holdout); p50 0.88 s, p95 1.35 s (synthetic, not an SLO) |
| `make infrastructure-docker` | Pass: Helm lint/template/invariants; Terraform fmt, init, validate |


## 0.4.0 — 2026-11-30 (recommended version: minor, additive)

Integrations release. All changes are additive: existing tenant templates, identity bindings, APIs and events remain valid. Identity binding provider identifiers became individually optional (a relaxation), and `CustomerContext` gained two informational fields.

### Added
- **Connector contract** (`connectors/contract.py`): typed descriptors for every integration and an `OperationGuard` allow-list on every new adapter's HTTP calls. Maturity at or above *sandbox validated* is rejected without evidence. Catalog of 24 connectors across eight categories at `GET /v2/connectors/catalog`.
- **Composable tenants**: exactly one CRM (Salesforce or Dynamics 365), an explicit consent source, optional Shopify, ERP/OMS bridge and Journey Optimizer; commerce purposes fail closed without a commerce source.
- **Adobe Journey Optimizer** execution adapter: explicit journey/event mappings, stable event IDs, evidence-lookup reconciliation, delivery evidence, re-entry must be disabled. `GET /v2/workflows/{id}/delivery`.
- **Google Ads, Meta and LinkedIn** read-only reporting normalized to one row contract; `GET /v2/advertising/performance`; reporting can feed the descriptive budget draft.
- **Microsoft Foundry** model gateway: approved deployments, strict JSON schema, Entra ID or API key, region binding, bounded retry, deterministic fallback, model metadata and telemetry.
- **Microsoft Dynamics 365** (Dataverse) CRM/service adapter with consent attributes and sandbox task upsert by verified alternate key.
- **ERP/OMS/PIM** read-only bridge contract with synthetic ERP and authoritative overlay; commerce provider interface.
- Console: live connector catalog by category with maturity and contract details; read-only media performance in Advertising; delivery-evidence check on workflows.
- 24 connector contract tests (mock transports, no credentials), including end-to-end governed execution through Salesforce + Adobe + Shopify + Journey Optimizer, consent revocation and connector outage.

### Maturity
Nothing has been run against a real vendor account. Salesforce, Adobe Experience Platform, Shopify, Journey Optimizer, Google Ads, Meta, LinkedIn, Dynamics 365, Foundry and the OpenAI-compatible gateway are **sandbox integrated**; the bridge, synthetic adapters and outcome ingestion are **mock implemented**; Braze, Salesforce Marketing Cloud, Customer Insights, Real-Time CDP activation, commercetools, Adobe Commerce, Salesforce Commerce Cloud, SAP and Oracle are **interface defined**.

### Verification (2026-11-30, this environment)
| Command | Result |
|---|---|
| `make lint` (contracts, ruff, mypy, tsc, eslint, AsyncAPI) | Pass |
| `make test` | 128 passed, 3 integration tests deselected |
| `make test-e2e` | 38 passed |
| `make security` (secret scan, Bandit, pip-audit, npm audit) | Pass; no known vulnerabilities |
| Playwright (4 tests incl. axe WCAG 2.2 AA, mobile) | 4 passed |
| Kafka/Temporal stack, `make infrastructure` | Not run: no Docker daemon; Terraform/Helm not installed |


## 0.3.0 — 2026-11-29 (recommended version: minor, additive)

A minor version is appropriate: all changes are additive. No existing v1 or v2 field, endpoint or event was removed or retyped; schema migration 003 only adds a table.

### Added
- **Domain assessments**: deterministic findings and domain-specific priorities for Marketing, Advertising, Sales, Commerce and Service (`deterministic-v3`), with conservative fallback for missing facts.
- **Sales qualification**: Priority A/B/C tiers and routing rationale (strategic account team vs inside sales). The CRM task payload is unchanged.
- **Decision explanations** on every workflow view (`explanation`), plus `GET /v2/catalog`.
- **Outcome capture**: `POST /v2/outcomes` (bound source, producer/admin), idempotent with conflict detection; order outcomes suppress recovery. `contracts/outcome-event.schema.json`.
- **Measurement**: `GET /v2/measurement` with evidence levels, intervals, attributed revenue, contribution margin and incremental margin per eligible customer for mature randomized samples only.
- **Investigation**: `GET /v2/customers/{ref}/journey`, `GET /v2/workflows/{id}/trace`; per-domain and per-signal operations metrics; deduplicated signal count.
- **Demo**: nine cross-domain synthetic stories (see [DEMO.md](DEMO.md)), idempotent on re-run.
- **Console**: rebuilt around an enterprise overview, five domain workspaces, workflows with explanations and operator trace, customer journeys, governance (approvals, kill switch, suppression reasons), measurement, integrations, audit and the preserved v1 recovery view. New accessible design system.
- 22 new scenario tests (out-of-order resolution, late signals, approval rejection, unauthorized approvers, vendor unavailable, unknown status, replay safety, global kill switch, lead routing, reason-code coverage, outcomes, measurement evidence levels).

### Changed
- Deterministic advice priorities are now domain-specific (previously every domain reported lead fit).
- Demo customer stories replace the seven isolated demo signals; customer references `cust-enterprise-000..008`.
- Console domain descriptions now match implemented tools (v0.2 cards said Sales/Commerce/Service were "recommendations only").

### Migration
Run `scripts/migrate.py` (records schema version 3; enables forced RLS on `enterprise_outcome`; grants the app role SELECT/INSERT only). Rollback is application rollback; keep the table.

### Verification executed for 0.3.0 (2026-11-29, this environment)

| Command | Result |
|---|---|
| `make lint` (contracts check, ruff, ruff format, mypy, tsc, eslint, AsyncAPI validation) | Pass |
| `make test` | 104 passed, 3 integration tests deselected |
| `make test-e2e` | 34 passed |
| `make security` (secret scan, Bandit, pip-audit, npm audit) | Pass; no known vulnerabilities |
| `npm run build` + Playwright (4 tests, axe WCAG 2.2 AA, 390px mobile) | 4 passed |
| `scripts/migrate.py` twice on PostgreSQL 16, demo + RLS check as app role | Pass; idempotent; zero cross-tenant outcome rows |
| Fault drill via HTTP (unknown status → review → replay) | Pass; single receipt |
| `make test-integration`, `scripts/smoke_stack.py`, `scripts/load_test.py`, `make dev` | Not run: no Docker daemon |
| `make infrastructure` | Not run: Terraform/Helm not installed |

### Known limitations
See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md). The Kafka/Temporal durable stack was not re-run for 0.3.0 in this environment (no Docker daemon); PostgreSQL migration and RLS were verified directly.

## 0.2.0 — 2026-11-11
Regional five-domain core, connectors, AWS/Helm foundation. See ADR-008.
