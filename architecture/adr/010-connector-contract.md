# ADR-010: Vendor-neutral connector contract and composable tenant integrations

Status: implemented, 2026-11-30. Extends ADR-008 and ADR-009. Additive; existing templates, bindings and contracts remain valid.

## Context

v0.3 connected exactly one fixed trio (Salesforce, Adobe Experience Platform, Shopify) that every tenant had to configure together. The product strategy requires several ecosystems across eight categories (AI runtimes, CRM, CDP, marketing execution, advertising intelligence, commerce, ERP/OMS/PIM, analytics) without vendor dependencies in decisioning, policy or orchestration, and with honest maturity reporting.

## Decision

1. **One contract for every connector.** `ConnectorDescriptor` declares identity, scope, authentication, objects, read and write operations, purposes and consent, rate limits, freshness, pagination, retry, error classes, idempotency, audit events, sandbox/simulation status, maturity, evidence and prohibited operations. Maturity at or above *sandbox validated* is rejected without evidence. The catalog is served at `/v2/connectors/catalog`.
2. **Allow-listed egress.** New adapters send HTTP only through an `OperationGuard` (origin, method, path pattern, optional body pattern, write enablement). Prohibited mutations are unreachable even with over-privileged vendor credentials, and tests prove it.
3. **Core stays neutral.** The core depends only on the context resolver, executor (`status`/`execute`/optional `evidence`) and model gateway protocols. Foundry implements the model gateway; Journey Optimizer implements the executor; Dynamics implements the same CRM read/task contract as Salesforce.
4. **Composable tenants.** Templates compose optional providers with startup validation: exactly one CRM, an explicit consent source, Journey Optimizer only with an AEP identity, and commerce purposes denied without a commerce or ERP source. Identity binding identifiers became individually optional; a binding missing an identifier the template requires resolves no context.
5. **Reporting is read-only and normalized.** Google Ads, Meta and LinkedIn reporting map to one `AdPerformanceRow` (spend, impressions, clicks, conversions, value, CPA, CTR, currency, date, time zone, attribution metadata). There is no media mutation path.
6. **Delivery is a separate fact from acceptance.** Executors may report delivery evidence; `/v2/workflows/{id}/delivery` reads and audits it. Synthetic adapters report `simulated`.
7. **ERP/OMS/PIM through a read-only bridge contract** that is authoritative over storefront data and fails closed for unconfirmed products.

## Consequences

- Integrations can be added per tenant without touching planners, policy or workflows.
- Every real client is *sandbox integrated* at most until run against a real account; documentation and the console show that status.
- Journey Optimizer needs a tenant-operated evidence lookup because the streaming inlet has no idempotent status API; without it the adapter cannot execute.
- Microsoft Customer Insights, Braze, Salesforce Marketing Cloud, Real-Time CDP activation, commercetools, Adobe Commerce, Salesforce Commerce Cloud, SAP and Oracle are interface-defined only, by design, until a validated use case exists.
