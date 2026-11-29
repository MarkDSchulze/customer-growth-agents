# Growth OS

**Enterprise AI Growth & Customer Experience Platform** — *Five domains. Coordinated intelligence. Governed execution.*

Growth OS is a vendor-neutral intelligence, decisioning and orchestration layer that sits above an enterprise's existing CRM, CDP, marketing, advertising, commerce and service platforms. Five domain agents (**Marketing, Advertising, Sales, Commerce, Service**) assess each customer signal together; deterministic rules decide what is allowed; durable workflows coordinate execution; people approve what matters. Systems of record stay authoritative.

Version 0.3 adds domain-specific assessments, plain-language decision explanations, outcome capture and honest experiment measurement, nine cross-domain customer stories and a rebuilt operator console. The implementation is runnable and tested with synthetic data; account-specific sandbox acceptance, production load, recovery and business approvals remain release gates. See [implementation status](delivery/IMPLEMENTATION_STATUS.md) and [release notes](delivery/RELEASE_NOTES.md).

![Enterprise overview](docs/enterprise.png)

## How a decision works

1. A signal arrives (cart abandoned, lead submitted, audience requested, product interest, service risk, case resolved) and is deduplicated.
2. Identity, purpose and context are resolved from systems of record (synthetic fixtures locally).
3. Service and Commerce assess constraints first; Sales, Marketing and Advertising propose within them.
4. Each candidate gets deterministic eligibility, reason codes and positive rationale; optional model advice is bounded and never authorizes anything.
5. Customers are assigned to treatment or control; tenant policy may require human approval.
6. Immediately before execution the policy gateway rechecks everything; only typed tools with fixed payloads and stable idempotency keys reach an adapter.
7. Receipts, audit records and later outcomes are recorded; measurement labels evidence strength.

## Run

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 24, Docker Engine and Compose v2. Allow at least 12 GB free disk; Docker vfs can require more.

```bash
make setup     # frozen dependencies and private local configuration
make dev       # PostgreSQL, Kafka, Temporal, API, regional worker, sandbox and console
make token     # short-lived development admin token
```

Open **http://localhost:3000**, enter the token and select **Run cross-domain demo** on Overview. Nine synthetic stories cover all five domains, service suppression, opt-out, completed orders, out-of-stock items, unqualified leads and service recovery to retention; see the [demo guide](delivery/DEMO.md). The original v1 cart recovery demo is under **Recovery v1**. API docs: http://localhost:8000/docs. Temporal UI: http://localhost:8233.

Local demos explicitly enable simulated execution for their tenant. They never contact Salesforce, Adobe or Shopify. Tokens stay in browser memory. `make down` preserves volumes. A smaller developer runner uses SQLite: `make setup`, `make local`, and `npm run dev --prefix apps/growth-console` in another terminal. Use Compose for durable execution.

For inspecting HTTPS proxies, use the trusted public CA build secret in [deployment/compose.proxy-build.yaml](deployment/compose.proxy-build.yaml).

## Domain workflows

| Signal | Governed tools |
|---|---|
| Cart abandoned | Approved Marketing journey and Commerce recommendation |
| Lead submitted | Qualified Sales follow-up task and approved nurture journey |
| Audience requested | Approved Advertising audience membership; human approval required by default |
| Product interest | Eligible Commerce recommendation and qualified Sales task |
| Service risk | Internal Service recovery task; severe cases suppress promotion |
| Case resolved | Service follow-up and approved retention journey |

Service and Commerce assess constraints before the other planners. Each agent records deterministic findings (for example "Critical service case open", "Priority A lead", "No eligible product"), and every workflow carries a business explanation: the opportunity, participating domains, recommendation, why it was eligible or suppressed, whether approval was needed, the receipt and the next step. Optional model advice receives bounded boolean/numeric facts and produces schema-validated recommendations; deterministic policy controls every tool. No model grants eligibility, modifies budgets, sets prices, invents discounts or sends free-form messages. Advertising budget drafts are descriptive and have no execution endpoint.

Before effects, the gateway rechecks current identity version, purpose, consent, severe service cases, orders, inventory, entitlements, price freshness, contact frequency, policy version, approval and tenant/global switches. Ambiguous acknowledgements reconcile authoritative receipts. Audit chains, idempotency keys, transactional outbox and stable Temporal workflow generations survive retries and replay.

## Console

| View | Answers |
|---|---|
| Overview | What is Growth OS doing, across which domains, with what protections and outcomes? |
| Marketing · Advertising · Sales · Commerce · Service | What did this domain recommend, what was executed or suppressed and why, which controls apply, which outcomes are measured? |
| Workflows | For any signal: origin, domains, decision, policy reasons, approval, receipt, audit trace; approve, reject, cancel, replay |
| Customers | One customer's signals, decisions, outcomes and experiment assignments over time |
| Governance | Kill switch, tenant policy, pending approvals, suppression reasons, gateway checks, audit export |
| Measurement | Operational metrics separated from business outcomes; evidence level per experiment |
| Integrations | Connector capabilities and limits, execution mode |
| Audit | Hash-chained tenant audit trail |

## Measurement

`POST /v2/outcomes` accepts authoritative outcomes from bound sources; `GET /v2/measurement` reports per-experiment cohorts with Wilson/Newcombe intervals and an evidence level (`not_randomized`, `insufficient_sample`, `experimental_estimate`). The north star, incremental contribution margin per eligible customer, is reported only for randomized samples of at least 100 customers per arm with complete 72-hour windows. Attributed revenue is never presented as incremental, and synthetic data is never presented as realized performance.

## Enterprise integrations

| Provider | Implemented boundary |
|---|---|
| AWS | Terraform for private regional EKS, multi-AZ encrypted PostgreSQL, IAM-authenticated MSK Serverless, KMS, Secrets Manager and immutable S3 audit storage; Helm API/worker replicas, HPA, disruption budgets, security contexts and network policy |
| Salesforce | Sandbox Contact/Case/Task context; optional idempotent internal Task upsert using a verified unique external-ID field; no pipeline stage mutation |
| Adobe Experience Platform | Named non-production sandbox profile, explicit purpose and consent mappings; activation uses an approved idempotent HTTP bridge, not an invented native delivery guarantee |
| Shopify | Read-only customer/order/inventory/product GraphQL context and authenticated order webhook; no pricing, discount or order mutation |
| Model provider | Optional HTTPS OpenAI-compatible JSON advice with host/region binding, time/size/token limits and deterministic fallback |

Configure credentials server-side in an approved vault. Customer identity bindings have a separate tenant-scoped database lifecycle. See [connector setup](delivery/CONNECTORS.md), [AWS deployment](infrastructure/aws/README.md), and [operator runbook](delivery/RUNBOOK.md). No AWS resources or real customer actions are deployed by repository setup or CI.

## Verify

```bash
make lint test test-e2e security
# With infrastructure running:
docker compose up -d postgres temporal broker
make test-integration
# Complete synthetic stack:
uv run python scripts/smoke_stack.py
uv run python scripts/load_test.py --requests 100 --concurrency 8
# Deployment templates, requires Terraform 1.13.4 and Helm 3.19:
make infrastructure
# Browser, requires Chromium:
npm run build --prefix apps/growth-console
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm test --prefix apps/growth-console -- --trace off
```

[CI](.github/workflows/ci.yml) runs quality/security, browser, PostgreSQL/Kafka/Temporal, infrastructure validation and complete-container/load jobs, retaining execution artifacts. [Implementation status](delivery/IMPLEMENTATION_STATUS.md) distinguishes executed evidence from remaining release gates.

## Repository

| Path | Purpose |
|---|---|
| `src/growth/enterprise/` | Regional typed core, planners and domain assessments, deterministic gateway, explanations, outcomes and measurement, normalized state, worker, sandbox, budgets and audit archive |
| `src/growth/connectors/` | Vendor adapters, credential templates and tenant identity resolution |
| `src/growth/engine.py`, `agents.py`, `policy.py` | Compatible v1 recovery workflow and experiment reporting |
| `src/growth/auth.py`, `observability.py`, `broker.py` | Verified claims, redacted tracing and TLS/IAM clients |
| `apps/growth-console/` | Responsive TypeScript operator console (`app/components`, `app/lib`) |
| `contracts/`, `packages/contracts/` | Versioned OpenAPI/AsyncAPI/JSON Schema and generated TypeScript |
| `schemas/`, `scripts/migrate.py` | Additive migrations, forced RLS, immutable audit and indexes |
| `deployment/helm/`, `infrastructure/aws/` | Regional deployment foundation |
| `tests/`, `delivery/` | Verification, operating procedures and acceptance evidence |

The supplied [PRD](PRD.md), [architecture](ARCHITECTURE.md), [data model](DATA_MODEL.md), [implementation plan](IMPLEMENTATION_PLAN.md) and [repository guidance](AGENTS.md) remain design context. [ADR-008](architecture/adr/008-regional-enterprise-core.md) and [ADR-009](architecture/adr/009-explanations-and-outcome-measurement.md) describe this implementation and its production boundaries.
