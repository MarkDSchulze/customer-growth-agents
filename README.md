# Growth OS

**Growth OS is the AI growth layer for the enterprise.** *Rules you can trust. Reasoning that scales. People in control.*

- **What it is:** a governed decision layer above the CRM, CDP, marketing, commerce and service platforms a business already runs.
- **What it proves:** AI recommends and rules decide, so every action can be explained, approved, audited and measured.
- **How it’s verified:** 212 automated tests (`make test`) and 4 end-to-end browser tests with accessibility checks on 8 views (Playwright), plus lint, type, contract and security gates.

I defined the product, architecture and design decisions, and used AI coding agents to implement them behind automated test, security and contract gates.

*Personal project. Not affiliated with or endorsed by Accenture or any vendor named here. Product names are trademarks of their respective owners.*

https://github.com/user-attachments/assets/3cbaf4d5-61b5-4e13-abc9-738c39c4c701

Growth OS is a vendor-neutral intelligence, decisioning and orchestration layer that sits above an enterprise's existing CRM, CDP, marketing, advertising, commerce and service platforms. Four domain agents (**Marketing** including paid media, **Sales, Commerce, Service**) assess each customer signal together; deterministic rules decide what is allowed; durable workflows coordinate execution; people approve what matters. Systems of record stay authoritative.

Version 0.9 adds **agentic commerce**: customers' own AI agents (consumer assistants and B2B procurement agents) become a governed sales channel. Growth OS verifies each agent's mandate with deterministic rules, shows it only governed facts (price, stock, delivery promise, return policy and approved offers verbatim), issues a sealed quote and completes checkout through the simulation adapter; large orders create a seller task and wait for a person, and the gateway rechecks mandate, quote, price, stock and service state before execution ([ADR-015](architecture/adr/015-agentic-commerce.md)). The introduction film above now covers agentic commerce and where Growth OS sits relative to agent platforms. Version 0.8 added **approved offers**: the business defines its offers (wording, cost, margin floor, audience, budget, frequency), deterministic rules decide who qualifies, AI may choose one eligible offer or none but never create or change one, costly offers wait for a person, and a randomized holdout measures whether the offer actually drives the sale ([ADR-014](architecture/adr/014-approved-offers.md)). Version 0.7 added **governed AI message personalization**: AI adapts approved journey messages to each customer's context inside the template's marked slots, every line is checked by deterministic policy before it can be approved or sent, and anything that fails falls back to approved copy ([ADR-012](architecture/adr/012-governed-message-personalization.md)). Each business also **chooses its AI models**, one for reasoning and one for writing, from an operator-approved, region-bound catalog, trading intelligence against price without giving any model authority ([ADR-013](architecture/adr/013-tenant-model-selection.md)). Earlier releases added the four-domain model with paid media in Marketing (0.6), a deterministic demo enterprise with fourteen customer stories and one-command reset (0.5), a vendor-neutral connector contract and integrations (0.4), and decision explanations, outcome capture and honest measurement (0.3). The implementation is runnable and tested with synthetic data; account-specific sandbox acceptance, production load, recovery and business approvals remain release gates. See [implementation status](delivery/IMPLEMENTATION_STATUS.md) and [release notes](delivery/RELEASE_NOTES.md).

## The product

| | |
|---|---|
| ![Enterprise overview](docs/media/console-overview.png) | ![Decision flow for one customer](docs/media/console-decision.png) |
| **Overview.** Rules, AI reasoning, orchestration and people, counted from the workspace. | **Decision flow.** Every signal from origin through domain assessment, policy, approval, execution and outcome. |
| ![Personalized message inside an approved template](docs/media/console-message.png) | ![Choose the AI models for reasoning and content](docs/media/console-models.png) |
| **Governed personalization.** AI-adapted lines are highlighted; the greeting, call to action and footer stay fixed. | **AI models.** Choose the approved model that reasons and the one that writes, for the intelligence and price you want. |
| ![Message with an approved offer](docs/media/console-offer.png) | ![Approved offers and their guardrails](docs/media/console-offers-policy.png) |
| **Approved offers.** When an offer fits, its approved wording goes in verbatim; AI never writes offer terms. | **Offer guardrails.** Audience, margin floor, budget, frequency, validity and a measurement holdout, set by the business. |
| ![Agent channel: verified mandates, governed quotes and checkout](docs/media/console-agent-commerce.png) | |
| **Agent channel.** Customers' AI agents buy within verified mandates; big B2B orders wait for a person; unverified agents are refused with a reason. | |

## How a decision works

1. A signal arrives (cart abandoned, lead submitted, audience requested, product interest, order fulfilled, service risk, case resolved) and is deduplicated.
2. Identity, purpose and context are resolved from systems of record (synthetic fixtures locally).
3. Service and Commerce assess constraints first; Sales and Marketing propose within them.
4. Each candidate gets deterministic eligibility, reason codes and positive rationale; optional model advice is bounded and never authorizes anything. Eligible journeys get a personalized message written inside the approved template and checked by deterministic content policy.
5. Customers are assigned to treatment or control; tenant policy may require human approval.
6. Immediately before execution the policy gateway rechecks everything, including the stored message against current context; only typed tools with fixed payloads and stable idempotency keys reach an adapter.
7. Receipts, audit records and later outcomes are recorded; measurement labels evidence strength.

## How Growth OS relates to agentic AI platforms

Enterprise agentic AI platforms (for example Salesforce Agentforce, Google, AWS, Microsoft, IBM, ServiceNow and SAP) provide the models, agent runtimes, tools and connectors that build and run agents. Growth OS is not another agent platform. It is a decision and governance pattern for the customer-facing front office that sits above those platforms and the systems of record:

- **Across domains.** It coordinates Marketing, Sales, Commerce and Service decisions for the same customer, so one team's agent doesn't act against another's (for example, no promotion while a critical service case is open).
- **Rules decide, AI recommends.** Deterministic policy authorizes every action and rechecks it before execution; models reason and write only inside approved boundaries.
- **Agents as customers.** It verifies the mandates of outside shopping and procurement agents and gives them governed facts, quotes and checkout.
- **Measured.** Randomized holdouts separate incremental impact from attribution.

In practice, agents built on any of these platforms can act as domain executors or advisors behind the Growth OS policy gateway, and the gateway's typed tools can be exposed to them (for example through MCP: the interface for customer-side agents is defined in [`growth.mcp`](architecture/adr/016-mcp-server.md) and tested on synthetic data, but not yet run with an AI agent host). The connector contract keeps the core vendor-neutral.

```
Customer and their agents  →  Growth OS (rules · AI reasoning · orchestration · approvals · audit)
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

Open **http://localhost:3000** and enter the token. The [demonstration guide](delivery/DEMO.md) lists the stories, a recording sequence, required disclosures and troubleshooting. A reset returns the tenant to an identical known state; the **Run cross-domain demo** button seeds the same data idempotently. API docs: http://localhost:8000/docs. The original v1 cart recovery demo is under **Recovery v1**.

**Full durable stack (Docker Engine and Compose v2; allow at least 12 GB free disk):**

```bash
make dev          # PostgreSQL, Kafka, Temporal, API, workers, sandbox and console
make demo-reset   # reset the synthetic demo tenant and seed the scenarios
make token
```

**Connect a customer-side AI agent over MCP** ([ADR-016](architecture/adr/016-mcp-server.md)), with the quickstart API running:

```bash
GROWTH_API_TOKEN=$(make -s token-producer) make mcp   # stdio: point your MCP client at this command
```

Five tools (`present_mandate`, `get_catalog`, `request_purchase`, `get_request_status`, `revoke_mandate`) call the agent channel API with the caller's token, so every rule, limit and approval still applies. `make mcp-http` serves Streamable HTTP on port 8100 for clients that bring their own tokens.

Temporal UI: http://localhost:8233. `make down` preserves volumes. Demos enable simulated execution for the synthetic tenant only and never contact a vendor. Tokens stay in browser memory.

Docker helpers: `make docker-start` starts a daemon where only the binaries are installed (for example a cloud container); `BUILD_CA_BUNDLE=/path/ca.pem make dev-proxy` builds every image behind an inspecting HTTPS proxy; `make infrastructure-docker` runs the Terraform and Helm checks with pinned official images when the CLIs are not installed.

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

Service and Commerce assess constraints before the other planners. Each agent records deterministic findings (for example "Critical service case open", "Priority A lead", "No eligible product"), and every workflow carries a business explanation: the opportunity, participating domains, recommendation, why it was eligible or suppressed, whether approval was needed, the receipt and the next step. Optional model advice receives bounded boolean/numeric facts and produces schema-validated recommendations; deterministic policy controls every tool. No model grants eligibility, modifies budgets, sets prices, invents or changes offers, or sends free-form messages; a model may only write the marked slots of an approved template, and every slot must pass deterministic content policy. Paid-media budget drafts are descriptive and have no execution endpoint.

Before effects, the gateway rechecks current identity version, purpose, consent, severe service cases, orders, inventory, entitlements, price freshness, contact frequency, policy version, approval and tenant/global switches. Ambiguous acknowledgements reconcile authoritative receipts. Audit chains, idempotency keys, transactional outbox and stable Temporal workflow generations survive retries and replay.

## Console

| View | Answers |
|---|---|
| Overview | What is Growth OS doing, across which domains, with what protections and outcomes? |
| Marketing (incl. paid media) · Sales · Commerce · Service | What did this domain recommend, what was executed or suppressed and why, which controls apply, which outcomes are measured? |
| Workflows | For any signal: origin, domains, decision, policy reasons, approval, receipt, audit trace; approve, reject, cancel, replay |
| Customers | One customer's signals, decisions, outcomes and experiment assignments over time |
| Governance | Kill switch, tenant policy, pending approvals, suppression reasons, gateway checks, audit export |
| Measurement | Operational metrics separated from business outcomes; evidence level per experiment |
| Integrations | AI model choice for reasoning and content, connector capabilities and limits, execution mode |
| Audit | Hash-chained tenant audit trail |

## Measurement

`POST /v2/outcomes` accepts authoritative outcomes from bound sources; `GET /v2/measurement` reports per-experiment cohorts with Wilson/Newcombe intervals and an evidence level (`not_randomized`, `insufficient_sample`, `experimental_estimate`). The north star, incremental contribution margin per eligible customer, is reported only for randomized samples of at least 100 customers per arm with complete 72-hour windows. Attributed revenue is never presented as incremental, and synthetic data is never presented as realized performance.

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

No connector has been run against a real vendor account, so none is above *sandbox integrated*. AWS: Terraform for private regional EKS, PostgreSQL, MSK Serverless, KMS, Secrets Manager and immutable S3 audit storage, plus Helm workloads; not applied to any account. Configure credentials server-side in an approved vault. See [AWS deployment](infrastructure/aws/README.md) and the [operator runbook](delivery/RUNBOOK.md).

## Verify

```bash
make lint test test-e2e security
# With infrastructure running:
docker compose up -d postgres temporal broker
make test-integration
# Complete synthetic stack:
uv run python scripts/smoke_stack.py
uv run python scripts/load_test.py --requests 100 --concurrency 8
# Deployment templates: Terraform 1.13.4 and Helm 3.19, or their pinned images via Docker:
make infrastructure        # or: make infrastructure-docker
# Browser, requires Chromium:
npm run build --prefix apps/growth-console
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm test --prefix apps/growth-console -- --trace off
```

[CI](.github/workflows/ci.yml) runs quality/security, browser, PostgreSQL/Kafka/Temporal, infrastructure validation and complete-container/load jobs, retaining execution artifacts. [Implementation status](delivery/IMPLEMENTATION_STATUS.md) distinguishes executed evidence from remaining release gates.

## Repository

| Path | Purpose |
|---|---|
| `src/growth/enterprise/` | Regional typed core, planners and domain assessments, deterministic gateway, explanations, outcomes and measurement, normalized state, worker, sandbox, budgets and audit archive |
| `src/growth/connectors/` | Connector contract and catalog, allow-listed vendor adapters, tenant composition and identity resolution |
| `src/growth/engine.py`, `agents.py`, `policy.py` | Compatible v1 recovery workflow and experiment reporting |
| `src/growth/auth.py`, `observability.py`, `broker.py` | Verified claims, redacted tracing and TLS/IAM clients |
| `apps/growth-console/` | Responsive TypeScript operator console (`app/components`, `app/lib`) |
| `contracts/`, `packages/contracts/` | Versioned OpenAPI/AsyncAPI/JSON Schema and generated TypeScript |
| `schemas/`, `scripts/migrate.py` | Additive migrations, forced RLS, immutable audit and indexes |
| `deployment/helm/`, `infrastructure/aws/` | Regional deployment foundation |
| `tests/`, `delivery/` | Verification, operating procedures and acceptance evidence |

The supplied [PRD](PRD.md), [architecture](ARCHITECTURE.md), [data model](DATA_MODEL.md), [implementation plan](IMPLEMENTATION_PLAN.md) and [repository guidance](AGENTS.md) remain design context. [ADR-008](architecture/adr/008-regional-enterprise-core.md) through [ADR-015](architecture/adr/015-agentic-commerce.md) describe this implementation and its production boundaries.

## License

Copyright © 2026 Mark Schulze. All rights reserved. The source is published for viewing and evaluation only; no license is granted. See [LICENSE](LICENSE).
