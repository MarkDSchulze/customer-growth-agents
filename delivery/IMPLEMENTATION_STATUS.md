# Implementation status — 2026-11-30 (v0.4.0)

Growth OS is a runnable, synthetic-data reference implementation of a governed five-domain growth platform. It is not production-certified. This file separates what was executed from what still needs external validation.

## Verified complete (executed in this release)

| Area | What works | Evidence |
|---|---|---|
| Five domains | Marketing journeys, Advertising audience (human approval), Sales tasks with Priority A/B/C and routing, Commerce recommendations with order/inventory/price checks, Service recovery tasks; domain-specific deterministic assessments | `tests/enterprise/test_workflows.py`, `test_scenarios.py` |
| Cross-domain decisions | Service suppresses promotion everywhere; Commerce informs Marketing; product interest informs Commerce and Sales; lead informs Sales and Marketing; case resolution re-enables retention only after the service system confirms recovery | Demo stories A–I, API journey test, browser flagship test |
| Policy gateway | Execution-time recheck of tenant, region, identity version, purpose, consent, critical case, orders, inventory, price, entitlement, frequency, approval, policy version, kill switches, tool allow-list; fail-closed on unknown or stale context | Revalidation, isolation and kill-switch tests |
| Reliability | Event and aggregate deduplication, stable action keys, transactional outbox, bounded retries, lost-ack and unknown-status reconciliation, replay without duplicate receipts, crash recovery | Fault and concurrency tests |
| Explanations | Every workflow view explains opportunity, lifecycle stage, participating domains, recommendations, reasons, approval, receipts and next step; all demo reason codes have catalog explanations | `test_scenarios.py` |
| Measurement | Outcome capture (idempotent, conflict-detecting, purpose-scoped); experiment report with evidence levels; incremental margin only for mature randomized samples | Outcome and measurement tests |
| PostgreSQL | Migrations 001–003 idempotent; forced RLS on outcomes; NOSUPERUSER app role sees zero cross-tenant rows; demo results identical to SQLite | Manual run against PostgreSQL 16 (2026-11-29) |
| Console | Overview, five domain workspaces, workflows + detail + trace, customer journeys, governance (approve/reject, kill switch, suppressions), measurement, integrations, audit, v1 recovery | 4 Playwright tests incl. axe WCAG 2.2 AA and 390px mobile |
| Compatibility | v1 cart recovery API, events, experiment report and console view | Original v1 tests unchanged and passing |

Executed commands and results are recorded in [RELEASE_NOTES.md](RELEASE_NOTES.md) and the final handoff.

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
- **CG-018 Advertising**: approved audience membership via the synthetic adapter or HTTP bridge, plus read-only Google Ads/Meta/LinkedIn reporting. Native audience activation and delivery evidence for audiences are not implemented.
- **Marketing**: three approved journey templates; campaign planning, journey design and content recommendation are roadmap.
- **Lifecycle**: no fulfillment/onboarding signal type yet.
- **Ranking**: candidates are ordered by deterministic score; there is no optimization across competing actions or customer-level contact budgets beyond the frequency cap.
- **Demo measurement**: the demo tenant uses a zero holdout, so all experiments show "not randomized". Incremental estimation is covered by tests, not by the demo.

## Not verified in this environment

- Kafka/Temporal durable stack (`make dev`, `make test-integration`, `scripts/smoke_stack.py`, `scripts/load_test.py`): no Docker daemon was available. These passed for v0.2 in CI; v0.3 changes are in the shared service layer used by both runners, but the durable path was not re-executed here. Run CI or the commands in README before release.
- `make infrastructure` (Terraform/Helm): binaries not installed here; only version strings changed in the chart.

## Requires external validation (unchanged release gates)

Account-specific Salesforce/Adobe/Shopify sandbox acceptance; native Adobe activation bridge with delivery evidence; OIDC issuer and role governance; regional provider residency; production telemetry routing; workload-specific capacity, SLO, chaos and restore evidence; manual accessibility assessment; security, privacy and business sign-off; controlled rollout. No live messaging, media spend, pricing, discounts or CRM pipeline mutation is implemented or enabled. No AWS resources were deployed.
