# Growth OS

**Growth OS is a governed AI decision layer for customer growth.** *Rules you can trust. Reasoning that scales. People in control.*

- **What it is:** a decision and governance layer above the CRM, CDP, marketing, commerce and service platforms a business already runs.
- **What it proves:** AI recommends and rules decide, so every action can be explained, approved, audited, measured against a holdout and costed.
- **How it's verified:** 308 automated tests (`make test`, including 38 end-to-end pipeline tests), 9 browser tests with accessibility checks (Playwright), an agent evaluation gate (`make eval`, 100% policy-block accuracy required), plus lint, type, contract and security gates.

I defined the product, architecture and design decisions, and used AI coding agents to implement them behind automated test, evaluation, security and contract gates.

*Personal project. Not affiliated with or endorsed by Accenture or any vendor named here. Product names are trademarks of their respective owners.*

https://github.com/user-attachments/assets/9d2f81ba-5b37-4d6f-b88d-0c7d1dc7c802

### Films

| Film | What it shows | Length |
|---|---|---|
| **Growth OS: Introduction** (above) | The product walkthrough: decisions, governance, agentic commerce, value and evals | [Watch](docs/media/growth-os-intro.mp4) |
| **Growth OS: Better Decisions Across the Customer Relationship** | The launch film (4:5). One customer's problem, why rules alone can't solve it, and how Growth OS combines contextual AI reasoning with deterministic business rules and human oversight | 1 min 40 s · [Watch](docs/media/growth-os-launch-film.mp4) |

<a href="docs/media/growth-os-launch-film.mp4"><img src="docs/media/growth-os-launch-film-poster.jpg" alt="Growth OS: Better Decisions Across the Customer Relationship (launch film)" width="360"></a>

## What it proves in 60 seconds

1. **One customer, four agents, one decision.** Marketing, Sales, Commerce and Service assess each signal together. A critical service case suppresses a promotion before anyone sends it.
2. **Rules decide; AI only recommends.** Deterministic policy authorizes every action and rechecks it immediately before execution. Models write only inside the marked slots of approved templates, and offers are chosen from an approved list, never invented.
3. **Every agent has an identity and a limit.** Each domain agent and model has an owner, tools, purposes, data classes, regions, an approval limit and a kill switch. Out-of-scope calls are refused with a reason.
4. **Every decision shows its context.** The fields used, their source, freshness, consent basis and glossary definition. Stale or missing sources fail closed.
5. **Customers know when AI is involved and can reach a person.** Messages carry a fixed disclosure; asking for a person creates a Service task and pauses automated contact for 72 hours.
6. **Value is measured, not claimed.** AI cost per decision and per action is metered; cost per incremental conversion and ROI are shown only when a randomized holdout supports them, next to trust and harm signals.
7. **Agents are evaluated before they ship.** Golden and adversarial scenarios run through the real pipeline for every model profile; a regression in a safety metric fails the build.

All data is synthetic. Actions execute only through a simulation adapter: no message is sent, no audience activated, and no spend, price or pipeline is changed.

## Capabilities

| Capability | What it does | Where in the console | ADR |
|---|---|---|---|
| Regional enterprise core | Typed, tenant-isolated decisions, durable workflows, policy gateway, hash-chained audit | Workflows, Governance, Audit | [008](architecture/adr/008-regional-enterprise-core.md) |
| Explanations and measurement | Business explanation for every decision; outcomes; randomized holdouts with evidence levels | Workflows → *Inspect*, Measurement | [009](architecture/adr/009-explanations-and-outcome-measurement.md) |
| Connector contract | Vendor-neutral, allow-listed integrations with declared maturity | Integrations | [010](architecture/adr/010-connector-contract.md) |
| Four domains | Marketing (incl. paid media), Sales, Commerce, Service assess every signal together | Domain views, Overview | [011](architecture/adr/011-four-domains-paid-media-in-marketing.md) |
| Governed personalization | AI writes only marked template slots; deterministic content policy; fallback to approved copy | Workflows → message preview | [012](architecture/adr/012-governed-message-personalization.md) |
| Model selection | Each tenant picks a reasoning and a content model from an approved, region-bound catalog | Integrations → AI models | [013](architecture/adr/013-tenant-model-selection.md) |
| Approved offers | Business-defined offers with margin floor, budget and holdout; AI may choose one or none | Governance → Offers | [014](architecture/adr/014-approved-offers.md) |
| Agentic commerce | Customers' AI agents buy within verified mandates; large orders wait for a person | Commerce → Agent channel | [015](architecture/adr/015-agentic-commerce.md) |
| MCP server | Agent-commerce tools for customer-side agents, under the same rules and limits | `make mcp` | [016](architecture/adr/016-mcp-server.md) |
| Agent evals | Golden and adversarial scenarios per model; scorecard and safety gate in CI | Evals | [017](architecture/adr/017-agent-evals.md) |
| AI unit economics | Metered model usage; cost per decision, action and incremental conversion; ROI with uncertainty | Value | [018](architecture/adr/018-ai-unit-economics.md) |
| Agent identity | Owner, tools, purposes, data classes, regions, approval limit and kill switch per agent | Agents | [019](architecture/adr/019-agent-identity.md) |
| Context engineering | Typed, minimized context bundles with provenance, freshness and a versioned glossary | Workflows → *Context used* | [020](architecture/adr/020-context-engineering.md) |
| Customer trust | AI disclosure, talk to a person, data-use transparency, trust and harm measures | Customers → *Data used*, Value → *Customer trust* | [021](architecture/adr/021-customer-trust.md) |

## The product

| | |
|---|---|
| ![Enterprise overview](docs/media/console-overview.png) | ![Decision flow for one customer](docs/media/console-decision.png) |
| **Overview.** Rules, AI reasoning, orchestration and people, counted from the workspace. | **Decision flow.** Every signal from origin through domain assessment, policy, approval, execution and outcome. |
| ![Context used for a decision](docs/media/console-context.png) | ![Agent registry](docs/media/console-agents.png) |
| **Context used.** Each field with its source, age, consent basis and definition. | **Agent registry.** Who each agent and model is, who owns it and the most it may do. |
| ![Value and AI cost](docs/media/console-value.png) | ![Agent evaluations](docs/media/console-evals.png) |
| **Value.** AI cost per outcome, incremental lift with its interval, and trust signals. | **Evals.** Per-model scorecard and the safety gate. |
| ![Personalized message with AI disclosure](docs/media/console-message.png) | ![Data used for one customer](docs/media/console-trust.png) |
| **Governed personalization.** AI-adapted lines are highlighted; the disclosure, call to action and footer stay fixed. | **Data used.** In plain language, what was used for this customer's decisions and on what basis. |
| ![Message with an approved offer](docs/media/console-offer.png) | ![Agent channel](docs/media/console-agent-commerce.png) |
| **Approved offers.** When an offer fits, its approved wording goes in verbatim. | **Agent channel.** Verified mandates, governed quotes; big B2B orders wait for a person. |
| ![Approved offers and their guardrails](docs/media/console-offers-policy.png) | ![Choose the AI models for reasoning and content](docs/media/console-models.png) |
| **Offer guardrails.** Audience, margin floor, budget, frequency, validity and a measurement holdout, set by the business. | **AI models.** Choose the approved model that reasons and the one that writes. |

## How a decision works

1. A signal arrives (cart abandoned, lead submitted, audience requested, product interest, order fulfilled, service risk, case resolved, customer asked for a person) and is deduplicated.
2. Identity, purpose and context are resolved from systems of record (synthetic fixtures locally), each source stamped with its freshness and consent basis.
3. Service and Commerce assess constraints first; Sales and Marketing propose within them. Each agent sees only the data classes it is granted.
4. Each candidate gets deterministic eligibility, reason codes and a rationale. Optional model advice is bounded and never authorizes anything. Eligible journeys get a message written inside the approved template, checked by deterministic content policy and disclosed as AI-assisted or automated.
5. Customers are assigned to treatment or control; tenant policy may require human approval.
6. Immediately before execution the policy gateway rechecks everything: identity, purpose, consent, service state, stock, price freshness, contact frequency, the agent's scope and limit, context freshness and the stored message. Only typed tools with fixed payloads and stable idempotency keys reach an adapter.
7. Receipts, audit records, model usage and later outcomes are recorded; measurement labels evidence strength and reports cost only against incremental results.

## How Growth OS relates to agentic AI platforms

Enterprise agentic AI platforms provide the models, agent runtimes, tools and connectors that build and run agents. Growth OS is not another agent platform. It is a decision and governance pattern for the customer-facing front office that sits above those platforms and the systems of record:

- **Across domains.** It coordinates Marketing, Sales, Commerce and Service decisions for the same customer, so one team's agent doesn't act against another's.
- **Rules decide, AI recommends.** Deterministic policy authorizes every action and rechecks it before execution; models reason and write only inside approved boundaries.
- **Agents as customers.** It verifies the mandates of outside shopping and procurement agents and gives them governed facts, quotes and checkout.
- **Measured and costed.** Randomized holdouts separate incremental impact from attribution, and AI cost is reported against it.

Agents built on any platform can act as domain executors or advisors behind the Growth OS policy gateway, and the gateway's typed tools can be exposed to them, for example through MCP ([ADR-016](architecture/adr/016-mcp-server.md)). The connector contract keeps the core vendor-neutral.

```
Customer and their agents  →  Growth OS (rules · AI reasoning · orchestration · approvals · audit · evals)
                                 →  agent platforms and systems of record (CRM, CDP, marketing, commerce, service, ERP)
```

## Run

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/) and Node.js 24.

**Quickstart (SQLite, no Docker):**

```bash
make setup                                          # frozen dependencies and private local configuration
make local                                          # API on http://localhost:8000 (SQLite, inline execution)
npm run dev --prefix apps/growth-console            # console on http://localhost:3000, in a second terminal
uv run python scripts/demo_reset.py --target local  # seed the Summit & Pine scenarios, in a third terminal
make token                                          # short-lived development admin token
```

Open **http://localhost:3000** and enter the token. The [demonstration guide](delivery/DEMO.md) has a 2-minute script, a 30-second cut, the stories, disclosures and troubleshooting. A reset returns the tenant to an identical known state; add `--mature-cohort` to seed a larger, clearly synthetic holdout so the Value view can show an incremental estimate. API docs: http://localhost:8000/docs.

**Full durable stack (Docker Engine and Compose v2; allow at least 12 GB free disk):**

```bash
make dev          # PostgreSQL, Kafka, Temporal, API, workers, sandbox and console
make demo-reset   # reset the synthetic demo tenant and seed the scenarios
make token
```

**Connect a customer-side AI agent over MCP**, with the quickstart API running:

```bash
GROWTH_API_TOKEN=$(make -s token-producer) make mcp   # stdio: point your MCP client at this command
```

Five tools (`present_mandate`, `get_catalog`, `request_purchase`, `get_request_status`, `revoke_mandate`) call the agent channel API with the caller's token, so every rule, limit and approval still applies, and every response says how AI is involved and how to reach a person. `make mcp-http` serves Streamable HTTP on port 8100.

Temporal UI: http://localhost:8233. `make down` preserves volumes. Demos enable simulated execution for the synthetic tenant only and never contact a vendor. Tokens stay in browser memory.

Docker helpers: `make docker-start` starts a daemon where only the binaries are installed; `BUILD_CA_BUNDLE=/path/ca.pem make dev-proxy` builds every image behind an inspecting HTTPS proxy; `make infrastructure-docker` runs the Terraform and Helm checks with pinned images.

## Domain workflows

| Signal | Governed tools |
|---|---|
| Cart abandoned | Approved Marketing journey and Commerce recommendation |
| Lead submitted | Qualified Sales follow-up task and approved nurture journey |
| Audience requested | Marketing: approved paid-media audience membership; human approval required by default |
| Product interest | Eligible Commerce recommendation and qualified Sales task |
| Agent purchase request | Verified agent mandate → governed quote and agent checkout; seller task and human approval above the threshold; Service task during a critical case |
| Service risk | Internal Service recovery task; severe cases suppress promotion |
| Order fulfilled | Approved onboarding journey; a delayed fulfillment instead creates a proactive Service task and holds promotion |
| Case resolved | Service follow-up and approved retention journey |
| Customer asked for a person | Service handoff task; automated marketing contact paused for 72 hours |

No model grants eligibility, modifies budgets, sets prices, invents or changes offers, or sends free-form messages. Paid-media budget drafts are descriptive and have no execution endpoint. Ambiguous acknowledgements reconcile authoritative receipts. Audit chains, idempotency keys, a transactional outbox and stable Temporal workflow generations survive retries and replay.

## Console

| View | Answers |
|---|---|
| Overview | What is Growth OS doing, across which domains, with what protections and outcomes? |
| Marketing (incl. paid media) · Sales · Commerce · Service | What did this domain recommend, what was executed or suppressed and why, which controls apply? |
| Workflows | For any signal: origin, domains, context used, decision, policy reasons, approval, receipt, audit trace |
| Customers | One customer's signals, decisions, outcomes, experiment assignments and the data used about them |
| Governance | Kill switch, tenant policy, offers, pending approvals, suppression reasons, audit export |
| Agents | Each agent's and model's owner, tools, purposes, data classes, regions, limit, kill switch and recent actions |
| Measurement | Operational metrics separated from business outcomes; evidence level per experiment |
| Value | AI cost per decision, action and incremental conversion; ROI range; human baseline; trust and harm signals |
| Evals | Per-model scorecard, safety gate and failing scenarios |
| Integrations | AI model choice, connector capabilities and limits, execution mode |
| Audit | Hash-chained tenant audit trail |

## Measurement and value

`POST /v2/outcomes` accepts authoritative outcomes from bound sources; `GET /v2/measurement` reports per-experiment cohorts with Wilson/Newcombe intervals and an evidence level (`not_randomized`, `insufficient_sample`, `experimental_estimate`). Incremental contribution margin is reported only for randomized samples of at least 100 customers per arm with complete 72-hour windows. `GET /v2/value` reports metered AI cost; cost per incremental conversion and ROI appear only where the evidence level is `experimental_estimate`, as a range from the interval, and attributed revenue never feeds ROI. Escalations, complaints and opt-outs after AI contact are compared by arm, and a harm signal is raised when treatment is worse than control beyond its interval. Synthetic data and simulated model prices are never presented as realized performance.

## Enterprise integrations

Integrations are optional, vendor-neutral and allow-listed. The core product runs with every provider disabled. Every connector declares a typed contract (scope, authentication, operations, purposes, limits, freshness, retry, idempotency, audit, sandbox status) and an honest maturity level; see the [integration strategy and register](delivery/CONNECTORS.md) and [ADR-010](architecture/adr/010-connector-contract.md).

| Category | Implemented (sandbox integrated unless noted) | Interface defined |
|---|---|---|
| AI runtimes | Microsoft Foundry, OpenAI-compatible endpoint (advice and in-template copy; per-tenant model choice; deterministic fallback) | — |
| CRM and Sales | Salesforce **or** Dynamics 365 per tenant: context and opt-in sandbox task upsert; no pipeline mutation | — |
| Identity and CDP | Adobe Experience Platform purpose and consent | Real-Time CDP activation, Customer Insights - Data |
| Marketing execution | Adobe Journey Optimizer (approved journeys, reconciliation, delivery evidence); synthetic adapter (mock) | Salesforce Marketing Cloud, Braze, Customer Insights - Journeys |
| Advertising intelligence | Google Ads, Meta, LinkedIn read-only reporting; no spend, bid, budget or targeting mutation | — |
| Commerce | Shopify read-only context and signed order webhook | commercetools, Adobe Commerce, Salesforce Commerce Cloud |
| ERP, OMS, PIM | Read-only operational bridge contract with synthetic ERP (mock) | SAP S/4HANA, Oracle via the bridge |
| Analytics | Outcome ingestion and measurement API (mock producers) | — |

No connector has been run against a real vendor account, so none is above *sandbox integrated*. AWS: Terraform for private regional EKS, PostgreSQL, MSK Serverless, KMS, Secrets Manager and immutable S3 audit storage, plus Helm workloads; not applied to any account. See [AWS deployment](infrastructure/aws/README.md) and the [operator runbook](delivery/RUNBOOK.md).

## Verify

```bash
make lint test test-e2e eval security
# Browser tests, require Chromium:
npm run build --prefix apps/growth-console
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/path/to/chromium npm test --prefix apps/growth-console -- --trace off
# With infrastructure running:
docker compose up -d postgres temporal broker
make test-integration
uv run python scripts/smoke_stack.py
uv run python scripts/load_test.py --requests 100 --concurrency 8
# Deployment templates (Terraform 1.13.4 and Helm 3.19, or their pinned images):
make infrastructure        # or: make infrastructure-docker
```

`make eval` runs the golden and adversarial scenarios against the deterministic baseline and the simulated model profiles, writes `evals/results/scorecard.{json,md}` and fails if policy-block accuracy is below 100% or any safety metric regresses from `evals/baseline.json`. `make eval MODELS=live` scores configured real models and is never run in CI. [CI](.github/workflows/ci.yml) runs quality, evaluation, security, browser, PostgreSQL/Kafka/Temporal, infrastructure validation and complete-container/load jobs. [Implementation status](delivery/IMPLEMENTATION_STATUS.md) separates executed evidence from release gates that need external validation. How this was built is described in the [agent development lifecycle](docs/ADLC.md).

## Repository

| Path | Purpose |
|---|---|
| `src/growth/enterprise/` | Regional typed core, planners and domain assessments, context bundles, agent registry, policy gateway, explanations, outcomes, measurement, economics, trust, worker, sandbox and audit archive |
| `src/growth/evals/` | Evaluation harness, simulated adversaries and scorecard gate |
| `src/growth/connectors/` | Connector contract and catalog, allow-listed vendor adapters, tenant composition and identity resolution |
| `src/growth/mcp/` | MCP server for customer-side agents |
| `src/growth/engine.py`, `agents.py`, `policy.py` | Compatible v1 recovery workflow |
| `apps/growth-console/` | Responsive TypeScript operator console |
| `contracts/`, `packages/contracts/` | Versioned OpenAPI/AsyncAPI/JSON Schema, glossary and generated TypeScript |
| `evals/` | Versioned scenarios, baseline and the committed scorecard |
| `schemas/`, `scripts/migrate.py` | Additive migrations, forced RLS, immutable audit and indexes |
| `deployment/helm/`, `infrastructure/aws/` | Regional deployment foundation |
| `tests/`, `delivery/` | Verification, demo guide, operating procedures and acceptance evidence |

Design context: [PRD](PRD.md), [architecture](ARCHITECTURE.md), [data model](DATA_MODEL.md) and [repository guidance](AGENTS.md). [ADR-007](architecture/adr/007-local-reference-runtime.md) through [ADR-021](architecture/adr/021-customer-trust.md) record the implementation decisions and their production boundaries. [Release notes](delivery/RELEASE_NOTES.md) list changes by version.

## License

Copyright © 2026 Mark Schulze. All rights reserved. The source is published for viewing and evaluation only; no license is granted. See [LICENSE](LICENSE).
