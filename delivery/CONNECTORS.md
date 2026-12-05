# Integrations: strategy, contract, maturity and setup

Growth OS is vendor-neutral. Core decisioning, policy and orchestration depend only on three small protocols — a **context resolver** (`CustomerContext`), an **executor** (`status`/`execute` by stable action key, optional `evidence`) and a **model gateway** (`advise`). Vendor code lives in `src/growth/connectors/` and `src/growth/enterprise/foundry.py`. The core product runs with every provider disabled (synthetic fixtures, synthetic adapter, deterministic advice, synthetic reporting in development).

No connector credentials are accepted through the operator API. Inject `GROWTH_CONNECTOR_PROFILES`, `GROWTH_AD_REPORTING_PROFILES` and model credentials from an approved vault. Never put real customer identities in CI or development fixtures.

## Connector contract

Every integration has a typed `ConnectorDescriptor` (`src/growth/connectors/contract.py`, catalog in `catalog.py`, served at `GET /v2/connectors/catalog`) declaring: provider identity, tenant and region scope, authentication method, objects, read operations, write operations, purpose and consent requirements, rate limits, data freshness, pagination, retry behavior, error classification (retryable, permanent, ambiguous, unauthorized, rate-limited), idempotency, audit events, sandbox and simulation status, maturity, evidence, and prohibited operations.

Every new adapter sends HTTP only through `guarded_json` with an `OperationGuard`: an allow-list of origin, method, path pattern and, where needed, a request-body pattern (Google Ads admits only `SELECT` GAQL against reporting resources). Write operations additionally require the connector instance to be write-enabled (sandbox plus explicit tenant opt-in). Tests assert that prohibited mutations — Google Ads mutate services, Meta campaign/audience writes, LinkedIn campaign writes, Dynamics opportunity writes — are refused before any request is sent.

Connector failures never bypass eligibility: any provider error makes the context `sourceAvailable=false`, and the gateway suppresses consequential actions (`SOURCE_UNAVAILABLE`). Ambiguous write acknowledgements reconcile by stable key before any retry.

## Maturity register

Definitions: **Interface defined** (descriptor and protocol only) → **Mock implemented** (mock and contract tests, no vendor client) → **Sandbox integrated** (client written to the documented vendor API with sandbox-only guards, contract-tested against recorded responses, not yet run against a real account) → **Sandbox validated** (run against a real sandbox with retained evidence) → **Production capable pending external approval** → **Production validated**. The descriptor model refuses *sandbox validated* or higher without evidence. **No connector here has been run against a real vendor account**, so nothing is above *sandbox integrated*.

| Category | Connector | Maturity | Operations |
|---|---|---|---|
| AI model and agent runtimes | Microsoft Foundry | Sandbox integrated | Inference only (strict JSON schema); deterministic fallback |
| | OpenAI-compatible endpoint | Sandbox integrated | Inference only |
| CRM and Sales | Salesforce | Sandbox integrated | Contact/Case/Task reads; opt-in sandbox Task upsert |
| | Microsoft Dynamics 365 (Sales, Customer Service) | Sandbox integrated | Contact/account/lead/opportunity/incident/task reads; opt-in sandbox task upsert |
| Customer identity and CDP | Adobe Experience Platform | Sandbox integrated | Profile purpose and consent reads |
| | Adobe Real-Time CDP audiences | Interface defined | Kept separate from journey execution |
| | Dynamics 365 Customer Insights - Data | Interface defined | — |
| Marketing automation and journey execution | Adobe Journey Optimizer | Sandbox integrated | Approved journey trigger; evidence lookup |
| | Salesforce Marketing Cloud Engagement | Interface defined | `JourneyExecutor` contract |
| | Braze | Interface defined | `JourneyExecutor` contract |
| | Dynamics 365 Customer Insights - Journeys | Interface defined | `JourneyExecutor` contract |
| | Synthetic simulation adapter | Mock implemented | All five tools (synthetic receipts) |
| Advertising and media intelligence | Google Ads | Sandbox integrated | Read-only reporting |
| | Meta Marketing API | Sandbox integrated | Read-only Ads Insights |
| | LinkedIn Marketing API | Sandbox integrated | Read-only ad analytics |
| | Synthetic reporting | Mock implemented | Development only |
| Commerce | Shopify | Sandbox integrated | Read-only GraphQL; HMAC order webhook |
| | commercetools, Adobe Commerce, Salesforce Commerce Cloud | Interface defined | `CommerceContext` contract |
| ERP, OMS, product and inventory | Operational context bridge | Mock implemented | Read-only normalized bridge + synthetic ERP |
| | SAP S/4HANA, Oracle Fusion/NetSuite | Interface defined | Via the bridge contract |
| Analytics and measurement | Growth OS outcome ingestion | Mock implemented | `POST /v2/outcomes`, `GET /v2/measurement` (synthetic producers) |
| Agent commerce protocols (ADR-015) | UCP-style agent requests | Mock implemented | Inbound mapping to `AgentMandate` / `agent_purchase_request`; illustrative, not validated against a published protocol version; no external calls |
| | ACP-style agent checkout | Mock implemented | Inbound mapping; simulated delegated-payment token; illustrative, not validated against a published protocol version; no external calls |
| | Growth OS MCP server (ADR-016) | Interface defined | Five customer-side agent tools over `/v2/agent/*` (stdio and Streamable HTTP); tested and run on synthetic data with SDK clients and MCP Inspector; not yet run with an AI agent host or any third-party agent platform, and no conformance is claimed |
| | A2A agent access | Interface defined | Agents present mandates in the neutral contract (`/v2/agent/*`) |

To promote a connector, run it against a real sandbox, retain the evidence (request/response logs with secrets redacted, test report, account and API version), add the evidence references to its descriptor, and update this table in the same change.

## Tenant composition (`GROWTH_CONNECTOR_PROFILES`)

A template (keyed by any name) has `tenantId`, `region`, and optional provider objects, validated at startup:

- exactly one CRM: `salesforce` **or** `dynamics` (`EXACTLY_ONE_CRM_REQUIRED`);
- a consent source: `adobe`, or `dynamics` with `purposeConsentAttributes` (`CONSENT_SOURCE_REQUIRED`);
- `journeyOptimizer` requires `adobe` for the AEP identity (`JOURNEY_OPTIMIZER_REQUIRES_AEP_IDENTITY`);
- optional `shopify` and `operations`; without either, `cart_recovery` and `commerce_personalization` are denied for that tenant (fail closed);
- `allowSandboxTaskWrites` (default false) enables CRM task upserts only in sandboxes.

Customer identity bindings (`PUT /v2/identity-bindings`) carry `salesforceContact`, `dynamicsContact`, `adobeProfile`, `shopifyCustomer` and `shopifyVariants`. Each is optional individually, but a binding missing an identifier required by the tenant's template resolves no context (`SOURCE_UNAVAILABLE`). Bindings are protected by RLS and an execution-time identity-version check. Existing Salesforce + Adobe + Shopify templates and bindings are unchanged.

## Existing reference integrations

**Salesforce** — approved sandbox `*.sandbox.my.salesforce.com` with read access to Contact, Case and Task, including numeric `Growth_Fit_Score__c` and `Growth_Engagement_Score__c`. For internal tasks, set `allowSandboxTaskWrites:true` and create Task field `Growth_Action_Key__c` as a **unique external ID**; the adapter verifies it via describe before writing and reconciles by that key. No opportunity, forecast or production writes.

**Adobe Experience Platform** — Profile Access read permission in a named non-production sandbox. Purpose mappings are explicit boolean paths (`purposeEligibilityPaths`); email requires `consents.marketing.any` and `consents.marketing.email` equal `y`; advertising requires a dedicated `advertisingConsentPath`. Purpose is evaluated before any other provider is read. Profile reads are not delivery evidence.

**Shopify** — development store, GraphQL queries only (no mutations), `orders/create` webhook at `/v2/webhooks/shopify/orders` with HMAC and identity verification. No price, discount, message or order mutation.

## Priority integrations

### Adobe Journey Optimizer (marketing journey execution)

`journeyOptimizer` config: `sandbox` (named, not production), `organizationId`, `accessToken`, `apiKey`, `inletUrl` (an Experience Platform HTTP streaming inlet on `dcs.adobedc.net`), `schemaId`, `datasetId`, `tenantNamespace`, `identityNamespace`, `evidenceUrl` + `evidenceHosts` + `evidenceToken`, and `journeys` — an explicit mapping from Growth OS templates (`cart-recovery-v1`, `lead-nurture-v1`, `service-retention-v1`) to `{eventId, journeyId, approvedJourneyVersion, reentryDisabled: true}`.

Behavior: the gateway rechecks consent, purpose, service, order and approval immediately before execution. The adapter then (1) asks the evidence lookup whether an event with `_id` = stable action key exists, (2) posts one unitary event carrying only identity, the mapped AJO event ID and governance metadata (no free-form content), and (3) treats the inlet `xactionId` as the acceptance receipt. Ambiguous acknowledgements reconcile through the lookup; `unknown` never authorizes a resend. `GET /v2/workflows/{id}/delivery` reads delivery evidence (`delivered`, `pending`, `failed`, `suppressed_by_provider`, `unknown`) and audits it as `action.delivery`.

External prerequisites: approved, published journeys with re-entry disabled; an event configuration per journey; a streaming inlet and dataset; and a **tenant-operated evidence lookup** over the Journey Optimizer step-event dataset implementing `GET /v1/journey-events/{key}` → `{state: accepted|not_found|unknown, journeyId, delivery: {state, channel}}`, which must answer `unknown` during ingestion lag. Without the lookup the adapter cannot execute. Human approval for Marketing can be required through tenant policy (`requireApproval`).

Salesforce Marketing Cloud Engagement and Braze implement the same `JourneyExecutor` protocol (`status`, `execute`, `evidence` by stable key) when needed; only one provider is implemented now.

### Google Ads (read-only reporting)

`GROWTH_AD_REPORTING_PROFILES` → `{"<tenant>": {"region": ..., "googleAds": {"customerId", "loginCustomerId"?, "developerToken", "accessToken", "apiVersion"}}}`. The connector issues fixed GAQL `SELECT` templates via `googleAds:searchStream` for account, campaign, ad group and keyword levels and normalizes spend (cost micros), impressions, clicks, conversions, conversion value, cost per conversion, CTR, account currency, reporting date and account time zone, plus conversion-action attribution models where available. Windows are limited to 93 days; responses to 4 MB / 20,000 rows. Use an OAuth credential without write scopes where possible; the guard refuses mutate services regardless.

### Microsoft Foundry (AI runtime)

`GROWTH_MODEL_PROVIDER=azure_foundry`, `GROWTH_MODEL_BASE_URL` (Foundry resource endpoint on an allow-listed host), `GROWTH_MODEL_NAME` (approved deployment), `GROWTH_MODEL_REGION` (Azure region bound to the Growth OS region: `us-east-1` → eastus/eastus2/centralus/westus3, `eu-west-1` → West/North Europe, Sweden/France/Germany, `ap-southeast-2` → Australia East/Southeast), `GROWTH_FOUNDRY_AUTH=entra` (client credentials; preferred) or `api_key`. Requests use strict JSON-schema output with minimized facts, a 5 s budget and at most two attempts on 429/5xx; anything else falls back to the deterministic baseline (`deterministic-fallback-v3`). Model version (`foundry:<deployment>:<served model>`) is recorded per agent; OpenTelemetry spans carry `gen_ai.*` attributes and fallback state, and `last_call` metadata can feed Foundry evaluations. Foundry never replaces Temporal or the policy gateway.

## Second-wave integrations

### Microsoft Dynamics 365 (Sales and Customer Service)

`dynamics` config: `environmentUrl` (`https://<org>.crm<N>.dynamics.com`), `environmentType` (`sandbox`|`production`; writes only in sandbox), exactly one of `accessToken` or `entra` client credentials, optional attribute mappings (`fitScoreAttribute`, `engagementAttribute`, `strategicAccountAttribute` + `strategicValues`), consent mappings (`purposeConsentAttributes`, `advertisingConsentAttribute`), and `taskKeyAttribute` (default `growth_actionkey`, which must be a task **alternate key**, verified in metadata before every write). Lead fit falls back to lead quality (hot 90, warm 65, cold 30); incident priority 1 (High) is a severe case. Opportunities are read-only context. A tenant cannot configure Dynamics and Salesforce together. Customer Insights - Data and - Journeys are interface-defined.

### Meta Marketing API and LinkedIn Marketing API (read-only reporting)

`meta`: `adAccountId`, `accessToken` (system user with `ads_read`), `apiVersion`, `conversionActionTypes`, `attributionWindows`. Levels: account, campaign, ad set, ad; cursor paging is followed on the guarded insights path only (max 20 pages). Attribution windows and action types are retained on every row.

`linkedin`: `adAccountId`, `accessToken`, `apiVersion` (`LinkedIn-Version` header). Account and campaign analytics with daily granularity in UTC. An approved developer application and reporting scope are external prerequisites.

Reporting is exposed at `GET /v2/advertising/performance?provider=&level=&since=&until=` (operator/admin with `audience_activation` purpose), audited as `connector.read`, and can feed the descriptive budget draft. Currencies are never combined.

## Commerce and operational context

Shopify remains the storefront connector. commercetools, Adobe Commerce and Salesforce Commerce Cloud implement `CommerceContext` when a validated use case exists. The **operational context bridge** (`operations`: `baseUrl`, `allowedHosts`, `token`, `system`) is a read-only, tenant-operated HTTPS service implementing `GET /v1/operational-context?customerRef=&products=&purpose=` → `OperationalSnapshot` (`openOrder`, `recentOrder`, `fulfillment`, per-product `available`/`entitled`/`priceCurrent`, `asOf`, `system`). It is authoritative over storefront data: products it does not confirm are unavailable, orders suppress recovery, and delayed fulfillment is shown as a Service finding. SAP and Oracle are reached through this bridge.

## HTTP execution bridge and source configuration

`GROWTH_SANDBOX_URL`, `GROWTH_SANDBOX_ALLOWED_HOSTS` and secret `GROWTH_SANDBOX_BINDINGS` route effects to a tenant-scoped bridge implementing `POST /v1/execute` and `POST /v1/status` by stable key (see `src/growth/enterprise/sandbox.py`). `GROWTH_SOURCE_BINDINGS` binds trusted producer subjects to tenant and region for `/v2/events` and `/v2/outcomes`. Synthetic receipts are never evidence of real provider acceptance. Do not enable real messaging, spend or price mutation through any adapter without approved controls.
