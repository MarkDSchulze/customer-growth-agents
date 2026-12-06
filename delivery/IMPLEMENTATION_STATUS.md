# Implementation status — v1.0.0 (API 2.9.0, schema version 5)

Growth OS is a runnable, synthetic-data reference implementation of a governed four-domain growth platform. It is not production-certified. This file separates what was executed from what still needs external validation.

Verification for v1.0.0 (2026-12-06, this environment): `make lint` pass; `make test` 308 passed; `make test-e2e` 38 passed; Playwright 9 passed (axe WCAG 2.2 AA, 390px mobile); `make eval` gate passed (67/67 policy blocks); `make security` pass; `make test-integration` 3 passed on PostgreSQL, Kafka and Temporal; `demo_reset.py` standard and `--mature-cohort` verified and repeatable.

## Verified complete (executed in this release)

| Area | What works | Evidence |
|---|---|---|
| Four domains (ADR-011) | Marketing journeys and paid-media audiences (audience activation needs human approval), Sales tasks with Priority A/B/C and routing, Commerce recommendations with order/inventory/price checks, Service recovery tasks; domain-specific deterministic assessments | `tests/enterprise/test_workflows.py`, `test_scenarios.py` |
| Message personalization (ADR-012) | AI-written slots inside approved journey templates; deterministic content policy per slot with fallback to approved copy; message bound to the decision and approval; rechecked against current context before sending; minimized model brief with no personal data; deterministic baseline when no model is configured | `tests/enterprise/test_messaging.py` |
| Model choice (ADR-013) | Operator-approved, region-bound model catalog; tenant selects reasoning and content models (audited); deterministic baseline and deployment default always available; no credentials or endpoints exposed | `tests/enterprise/test_model_selection.py`, API test |
| Approved offers (ADR-014) | Business-defined offers in tenant policy; deterministic eligibility (consent, service case, order, audience, margin floor, budget, frequency, validity); AI chooses only an eligible offer; verbatim wording; approval for costly offers; send-time recheck; randomized offer holdout measured | `tests/enterprise/test_offers.py` |
| Agentic commerce (ADR-015) | Verified agent mandates (deterministic refusals with reason codes), agent-legible governed catalog, sealed quotes, simulated delegated-payment checkout, approval above threshold with seller task, critical-case policy, gateway recheck of mandate/quote/price/stock/offer, UCP/ACP-style mappings (mock), agent channel measurement, console panel | `tests/enterprise/test_agent_commerce.py`, Playwright |
| Agent identity (ADR-019) | Code-defined identity per domain agent and model (owner, tools, purposes, data classes, regions, approval limit, kill switch); tenant overrides narrow only; refusals at planning and before execution; actions attributed in the audit journal | `tests/enterprise/test_agent_identity.py`, Playwright |
| Context engineering (ADR-020) | Versioned glossary; per-source provenance; typed, minimized, hashed context bundles stored on each decision; stale or missing sources fail closed per domain | `tests/enterprise/test_context.py`, Playwright |
| AI unit economics (ADR-018) | Metered model usage (reported or estimated tokens, latency, cost); cost per decision, action and attributed conversion; cost per incremental conversion and ROI only from mature randomized holdouts, as ranges; manual-handling comparison | `tests/enterprise/test_economics.py`, Playwright |
| Customer trust (ADR-021) | Fixed AI or automation disclosure in every message; talk-to-a-person handoff with 72-hour suppression; plain-language data use; trust outcomes by arm with a harm signal | `tests/enterprise/test_trust.py`, Playwright |
| Agent evals (ADR-017) | 21 golden and 16 adversarial scenarios through the real pipeline per model profile and with degraded context; committed scorecard; gate on policy-block accuracy and safety regressions; CI enforced | `tests/enterprise/test_evals.py`, `make eval`, Playwright |
| Cross-domain decisions | Service suppresses promotion everywhere; Commerce informs Marketing; product interest informs Commerce and Sales; lead informs Sales and Marketing; case resolution re-enables retention only after the service system confirms recovery | Demo stories A–I, API journey test, browser flagship test |
| Policy gateway | Execution-time recheck of tenant, region, identity version, purpose, consent, critical case, orders, inventory, price, entitlement, frequency, approval, policy version, kill switches, tool allow-list; fail-closed on unknown or stale context | Revalidation, isolation and kill-switch tests |
| Reliability | Event and aggregate deduplication, stable action keys, transactional outbox, bounded retries, lost-ack and unknown-status reconciliation, replay without duplicate receipts, crash recovery | Fault and concurrency tests |
| Explanations | Every workflow view explains opportunity, lifecycle stage, participating domains, recommendations, reasons, approval, receipts and next step; all demo reason codes have catalog explanations | `test_scenarios.py` |
| Measurement | Outcome capture (idempotent, conflict-detecting, purpose-scoped); experiment report with evidence levels; incremental margin only for mature randomized samples | Outcome and measurement tests |
| PostgreSQL | Migrations 001–005 apply idempotently; forced RLS; NOSUPERUSER app role sees zero cross-tenant rows | `make test-integration` (2026-12-06) |
| Console | Overview, four domain workspaces, workflows + detail (context used) + trace, customer journeys (data used), governance, agents, measurement, value, evals, integrations, audit, v1 recovery | 9 Playwright tests incl. axe WCAG 2.2 AA and 390px mobile |
| Compatibility | v1 cart recovery API, events, experiment report and console view | Original v1 tests unchanged and passing |

Executed commands and results are recorded in [RELEASE_NOTES.md](RELEASE_NOTES.md) and the final handoff.

## Demonstration environment (v0.5.0)

| Area | Status | Evidence |
|---|---|---|
| Deterministic synthetic enterprise (Summit & Pine) | Complete | 14 named stories, catalog, accounts, cases, campaigns, 240-customer cohort; `test_demo_policy_cohort_reset_and_deterministic_reseed` |
| Reset and reseed | Complete | `make demo-reset` verified on SQLite (tests) and on the Docker PostgreSQL/Kafka/Temporal stack (identical decisions, fresh workflow IDs, audit kept) |
| Lifecycle coverage | All six stages | New `order_fulfilled` signal (fulfillment and onboarding) |
| Domain workspaces | Distinct panels for all four domains (paid media inside Marketing) | Browser tests and screenshots from a clean seed |
| Business model visibility | Overview counts rules, AI assessments, orchestration and people from real data | Browser test |
| Durable stack | Verified in Docker | `make test-integration` 3 passed; smoke 256 workflows; load 100 workflows |
| Infrastructure checks | Verified in Docker | `make infrastructure-docker`: Helm lint/template/invariants, Terraform fmt/init/validate |

## Integrations (v0.4.0)

| Connector | Maturity | Evidence in this repository |
|---|---|---|
| Salesforce, Adobe Experience Platform, Shopify | Sandbox integrated | Contract tests; end-to-end governed workflow with mock transports |
| Adobe Journey Optimizer | Sandbox integrated | Trigger, reconciliation, delivery evidence, consent and outage tests |
| Google Ads, Meta, LinkedIn reporting | Sandbox integrated | Normalization and prohibited-mutation tests |
| Microsoft Foundry | Sandbox integrated | Structured output, retry, Entra, fallback and region-binding tests |
| Microsoft Dynamics 365 | Sandbox integrated | Context, consent, sandbox upsert and pipeline-unreachable tests |
| Operational context bridge | Mock implemented | Overlay fail-closed tests |
| Braze, SFMC, Customer Insights, RT-CDP activation, commercetools, Adobe Commerce, SFCC, SAP, Oracle | Interface defined | Descriptor only |

No connector has been executed against a real vendor account; promotion requires retained evidence (see [CONNECTORS.md](CONNECTORS.md)).

## Incomplete or partial

- **CG-017 Sales**: qualification, duplicate-task check and routing rationale are implemented; the Salesforce Task upsert exists for sandboxes. Account-team assignment in the CRM (owner routing) is not implemented.
- **CG-018 Paid media (Marketing)**: approved audience membership via the synthetic adapter or HTTP bridge, plus read-only Google Ads/Meta/LinkedIn reporting. Native audience activation and delivery evidence for audiences are not implemented.
- **Marketing**: three approved journey templates; campaign planning, journey design and content recommendation are roadmap.
- **Ranking**: candidates are ordered by deterministic score; there is no optimization across competing actions or customer-level contact budgets beyond the frequency cap.
- **Demo measurement**: the demo policy has a 30% holdout and the cart cohort yields real treatment/control data, but it is labelled *insufficient sample* (control under 100, open 72-hour windows). Cohort outcomes come from a seeded synthetic model. `demo_reset.py --mature-cohort` adds a larger, backdated synthetic holdout so the incremental path can be shown; its lift is generated, not observed.
- **Simulated model profiles**: `sim-efficient` and `sim-frontier` reproduce the deterministic baseline under synthetic prices and estimated tokens. They demonstrate metering and the evaluation harness; they are not evidence of any real model's cost, quality or safety. `make eval MODELS=live` has not been run against a real model.
- **Trust measures**: escalation, complaint and opt-out rates are computed from synthetic outcomes; no real customer feedback has been measured.

## Verification environment notes

- The durable stack, integration tests, smoke, load and infrastructure checks were executed in Docker for v0.5.0 (see [RELEASE_NOTES.md](RELEASE_NOTES.md)). Terraform provider download required allowing `registry.terraform.io` and `releases.hashicorp.com` in the build environment's network policy.
- Load results are synthetic workload measurements, not production capacity or SLO evidence.

## Requires external validation (unchanged release gates)

Account-specific Salesforce/Adobe/Shopify sandbox acceptance; native Adobe activation bridge with delivery evidence; OIDC issuer and role governance; regional provider residency; production telemetry routing; workload-specific capacity, SLO, chaos and restore evidence; manual accessibility assessment; evaluation of real model profiles (`make eval MODELS=live`) and real provider token pricing; AI-disclosure wording reviewed against applicable law in each market; a staffed human-contact channel behind the handoff task; security, privacy and business sign-off; controlled rollout. No live messaging, media spend, pricing, discounts or CRM pipeline mutation is implemented or enabled. No AWS resources were deployed.
