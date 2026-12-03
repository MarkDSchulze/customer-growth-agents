# Implementation status — 2026-12-03 (v0.9.0: agentic commerce, ADR-015; v0.8.0: approved offers, ADR-014; governed message personalization, ADR-012; tenant model choice, ADR-013; four domains, ADR-011)

Growth OS is a runnable, synthetic-data reference implementation of a governed four-domain growth platform. It is not production-certified. This file separates what was executed from what still needs external validation.

## Verified complete (executed in this release)

| Area | What works | Evidence |
|---|---|---|
| Four domains (ADR-011) | Marketing journeys and paid-media audiences (audience activation needs human approval), Sales tasks with Priority A/B/C and routing, Commerce recommendations with order/inventory/price checks, Service recovery tasks; domain-specific deterministic assessments | `tests/enterprise/test_workflows.py`, `test_scenarios.py` |
| Message personalization (ADR-012) | AI-written slots inside approved journey templates; deterministic content policy per slot with fallback to approved copy; message bound to the decision and approval; rechecked against current context before sending; minimized model brief with no personal data; deterministic baseline when no model is configured | `tests/enterprise/test_messaging.py` |
| Model choice (ADR-013) | Operator-approved, region-bound model catalog; tenant selects reasoning and content models (audited); deterministic baseline and deployment default always available; no credentials or endpoints exposed | `tests/enterprise/test_model_selection.py`, API test |
| Approved offers (ADR-014) | Business-defined offers in tenant policy; deterministic eligibility (consent, service case, order, audience, margin floor, budget, frequency, validity); AI chooses only an eligible offer; verbatim wording; approval for costly offers; send-time recheck; randomized offer holdout measured | `tests/enterprise/test_offers.py` |
| Agentic commerce (ADR-015) | Verified agent mandates (deterministic refusals with reason codes), agent-legible governed catalog, sealed quotes, simulated delegated-payment checkout, approval above threshold with seller task, critical-case policy, gateway recheck of mandate/quote/price/stock/offer, UCP/ACP-style mappings (mock), agent channel measurement, console panel | `tests/enterprise/test_agent_commerce.py`, Playwright |
| Cross-domain decisions | Service suppresses promotion everywhere; Commerce informs Marketing; product interest informs Commerce and Sales; lead informs Sales and Marketing; case resolution re-enables retention only after the service system confirms recovery | Demo stories A–I, API journey test, browser flagship test |
| Policy gateway | Execution-time recheck of tenant, region, identity version, purpose, consent, critical case, orders, inventory, price, entitlement, frequency, approval, policy version, kill switches, tool allow-list; fail-closed on unknown or stale context | Revalidation, isolation and kill-switch tests |
| Reliability | Event and aggregate deduplication, stable action keys, transactional outbox, bounded retries, lost-ack and unknown-status reconciliation, replay without duplicate receipts, crash recovery | Fault and concurrency tests |
| Explanations | Every workflow view explains opportunity, lifecycle stage, participating domains, recommendations, reasons, approval, receipts and next step; all demo reason codes have catalog explanations | `test_scenarios.py` |
| Measurement | Outcome capture (idempotent, conflict-detecting, purpose-scoped); experiment report with evidence levels; incremental margin only for mature randomized samples | Outcome and measurement tests |
| PostgreSQL | Migrations 001–003 idempotent; forced RLS on outcomes; NOSUPERUSER app role sees zero cross-tenant rows; demo results identical to SQLite | Manual run against PostgreSQL 16 (2026-11-29) |
| Console | Overview, four domain workspaces, workflows + detail + trace, customer journeys, governance (approve/reject, kill switch, suppressions), measurement, integrations, audit, v1 recovery | 4 Playwright tests incl. axe WCAG 2.2 AA and 390px mobile |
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
- **Demo measurement**: the demo policy has a 30% holdout and the cart cohort yields real treatment/control data, but it is labelled *insufficient sample* (control under 100, open 72-hour windows). Cohort outcomes come from a seeded synthetic model. Incremental estimation is covered by tests, not by the demo.

## Verification environment notes

- The durable stack, integration tests, smoke, load and infrastructure checks were executed in Docker for v0.5.0 (see [RELEASE_NOTES.md](RELEASE_NOTES.md)). Terraform provider download required allowing `registry.terraform.io` and `releases.hashicorp.com` in the build environment's network policy.
- Load results are synthetic workload measurements, not production capacity or SLO evidence.

## Requires external validation (unchanged release gates)

Account-specific Salesforce/Adobe/Shopify sandbox acceptance; native Adobe activation bridge with delivery evidence; OIDC issuer and role governance; regional provider residency; production telemetry routing; workload-specific capacity, SLO, chaos and restore evidence; manual accessibility assessment; security, privacy and business sign-off; controlled rollout. No live messaging, media spend, pricing, discounts or CRM pipeline mutation is implemented or enabled. No AWS resources were deployed.
