# Operator runbook

Use synthetic data only. `make setup` generates `.env` with private permissions; do not commit it or copy tokens into logs. Keep source-system credentials in an approved vault for a future sandbox pilot.

## Startup and diagnosis

1. `make setup && make dev`; then check `docker compose ps`, `/healthz` and `/readyz`.
2. `/healthz` is process liveness. `/readyz` verifies durable ingress storage and configured authentication; downstream workflow or broker outages can leave ingress ready because the outbox retains work.
3. `make token`; connect the console, then run its demo. The Temporal UI shows `growth-<workflowId>` on queue `growth-cart-recovery-v1`.
4. Search the workflow or filter `/v1/audit?correlationId=<uuid>` with an authenticated token. Audit fields deliberately omit raw event inputs, customer contact details, tokens and exception text.
5. `docker compose logs --tail 100 api event-worker workflow-worker` for structured request or worker failures. Broker/Temporal transient startup failures restart the workers. Monitor the authenticated `/metrics` endpoint using a separately managed operator token.

## Emergency controls

Governance → Pause all tenant actions blocks new activation at the same transaction boundary as execution. Previously accepted mock actions cannot be recalled. Resume only after investigating the suppression and pending workflow state.

A token with the separate `platform_admin` role can `PUT /v1/control/global-kill-switch` with `{"enabled":true}` to block all tenants. Tenant admin tokens cannot operate this endpoint. Local development can mint the role using `uv run python scripts/mint_token.py --role platform_admin`; production must use an approved issuer and separate platform authorization.

## Retries and ambiguous acceptance

Safe unavailability retries are bounded (three default attempts). Temporal schedules exponential backoff; the inline developer runner does immediate bounded retries for fast testing. Unknown status and exhausted attempts produce FAILED_REVIEW and a DLQ entry. Query `/v1/dlq`, inspect the correlated audit, restore mock vendor health through `PUT /v1/simulation/vendor-fault`, then replay from the workflow inspector or `POST /v1/workflows/{id}/replay`.

Replay first reconciles the independent vendor receipt by tenant/action key and never sends another accepted action. It also rechecks current policy. Permanent vendor rejections cannot be replayed. Duplicate source events or new abandonment event IDs for the same tenant/cart reuse one workflow. Do not delete receipts or change an idempotency key to force progress.

Vendor fault modes: `healthy`, `unavailable`, `permanent`, `timeout_after_accept`, `unknown_status`. They affect only synthetic adapter storage.

## Human review and expiry

Set `requireApproval: true` in the versioned policy before creating new workflows to require review. Decisions wait at APPROVAL_PENDING. An authenticated admin with `identityType=human` can `POST /v1/approvals/{workflowId}/decisions` with `{"decision":"approved"}` or `rejected`. Workload identities cannot approve; requestor and approver must differ. Approval expires after one hour; eligibility is rechecked after approval. The workflow observation window defaults to 72 hours. Policy changes require a new version and contract/regression checks.

Since 0.3.0 the console exposes approve/reject for regional (v2) workflows; v1 approvals still use the authenticated API. No broad production tool authority is granted by an approval.

## Rollback and recovery

`make down` preserves named volumes. Redeploy the previous compatible image using the same PostgreSQL, broker and Temporal data. Worker restart is covered by the integration test. Existing accepted mock actions reconcile by stable keys, while source events and workflow starts deduplicate.

Migration 001 is additive. Roll back application code, not audit or receipt history. Avoid `docker compose down -v` except deliberate destruction of a disposable synthetic environment. Do not truncate operational tables, reset consumer offsets or delete Temporal histories as a recovery mechanism.

For enterprise deployment, test encrypted backup restoration of PostgreSQL, broker and workflow state together in an isolated environment. The reference stack has not demonstrated the proposed 15-minute RPO/60-minute RTO, multi-region failover or production load targets. Configure external immutable audit export, operator alerts, retention and restore ownership before a real sandbox pilot.

## Synthetic experiment interpretation

Assignments use SHA-256 over tenant/customer/experiment and remain stable on replay. Only eligible customers enter the denominator. Control receives no activation. The mock provider confirms delivery on acceptance; real providers require delivery evidence. Outcomes match customer identity and event time within 72 hours of assignment. Revenue remains separated by currency. Lift is descriptive with a conservative interval; small samples and incomplete windows prevent business claims. Approve sample size/power, estimand and observation policy before a real experiment.

## Version 0.2 regional workflows

Open Enterprise workflows for the all-domain demo, agent reports and human approval of paid-media audience activation (Marketing). `/v2/workflows` uses cursor pagination; `/v2/operations` reports operational counts. The regional worker queue is `growth-enterprise-v2-<region>` with Temporal ID `enterprise-<region>-<workflowId>-<generation>`. `docker compose logs --tail 100 enterprise-worker sandbox` diagnoses its synthetic bridge. The original workers continue to serve v1.

Provision policy through platform-admin `PUT /v2/tenants`. Tenant/global switches, allowed domains/purposes, minute ingestion quota, hourly action reservations, pending workflow limit and contact caps are enforced server-side. Increasing limits requires a new policy version. Policy, identity, consent, order or source changes invalidate stale eligibility before effects. Human approvals bind the plan hash/version and expire; verified workload identities and the requestor cannot approve their own plans.

Cancel via `/v2/workflows/{id}/cancel`; replay recoverable review failures via `/v2/workflows/{id}/replay`. Replay starts a new Temporal generation while retaining action keys and provider receipts. Never delete accepted receipts or alter keys to force sending. Unknown provider status requires investigation rather than blind retry. Outbox publisher failures retain unpublished rows and broker redelivery is safe.

Use `/v2/audit/export` with an all-purpose-scoped tenant admin token for NDJSON hash-chain evidence. Export snapshots a high-water sequence and pages without holding a database transaction over the network. `scripts/archive_audit.py --token-file <private-file> --output <export.ndjson>` verifies the chain; optional `--bucket`, `--kms-key` and `--account` write a KMS-encrypted, 365-day COMPLIANCE Object Lock object. Run only with an approved AWS role. Avoid placing tokens on command lines. The operator CLI buffers the tenant export, so schedule bounded export sizes.

Migration 002 adds normalized v2 tables/RLS and leaves v1 data/contracts intact. Stop new v2 ingress and drain/reconcile pending actions before rolling back code; preserve all v2 audit, assignment, identity and receipt records. Restore databases and Temporal/broker checkpoints together in an isolated rehearsal before production. See [AWS setup](../infrastructure/aws/README.md) and [connector configuration](CONNECTORS.md).

## Version 0.3 investigation and measurement

**Investigate a failed workflow.** Console → Workflows → filter *failed review* → Inspect. The detail panel states the reason in plain language (for example "The adapter could not confirm status; nothing is resent until reconciled") and the next step. Open *Operator trace* for the hash-chained audit records of that workflow (`GET /v2/workflows/{id}/trace`), including correlation ID, policy version and plan hash. Restore the adapter, then **Reconcile and replay**: replay reconciles the provider receipt by stable action key before any send and rechecks current policy, so an accepted action is never duplicated. A completed workflow cannot be replayed (`NOT_REPLAYABLE`).

**Follow a customer.** Console → Customers, or `GET /v2/customers/{ref}/journey`. The response is filtered to the caller's purposes: a token without `cart_recovery` does not see cart workflows or order outcomes.

**Outcomes.** Systems of record post authoritative outcomes to `POST /v2/outcomes` from a source bound in `GROWTH_SOURCE_BINDINGS`. Re-sending the same `outcomeId` with identical content is a no-op; different content is rejected with `OUTCOME_ID_CONFLICT` and must be investigated, not overwritten. `order_placed` outcomes also suppress recovery for that customer for 72 hours. Outcomes are insert-only for the application role.

**Read measurement correctly.** `GET /v2/measurement` labels each experiment `not_randomized`, `insufficient_sample` or `experimental_estimate`. Report incremental contribution margin only for `experimental_estimate` (randomized, at least 100 customers per arm, all 72-hour windows complete). Attributed revenue is never incremental revenue. Service recovery is never withheld, so it has no control group by design.

**Migration 003** adds `enterprise_outcome` with forced RLS and is idempotent (`scripts/migrate.py` records version 3). Rollback is application rollback; keep the table and its audit records.

## Version 0.4 integrations

**Discover capabilities.** Console → Integrations, or `GET /v2/connectors/catalog`: every connector's contract, maturity, configured state and prohibited operations. A connector shown as *sandbox integrated* has not been validated against a real account.

**Connector outage.** Any provider failure resolves context as unavailable and actions are suppressed with `SOURCE_UNAVAILABLE`; nothing is sent. Check provider health and credentials, then let new signals or a replay re-evaluate. Guard refusals (`OPERATION_NOT_ALLOWED`, `OPERATION_WRITE_NOT_ENABLED`, `OPERATION_BODY_DENIED`) indicate a code or configuration defect and must not be bypassed.

**Journey Optimizer.** An action stuck in review with `STATUS_UNKNOWN` means the evidence lookup could not confirm whether the event was received. Do not resend manually. Confirm in the step-event dataset, restore the lookup, then **Reconcile and replay**. Delivery evidence (`GET /v2/workflows/{id}/delivery`) is audited as `action.delivery`.

**Reporting.** `GET /v2/advertising/performance` is read-only and audited as `connector.read`. Restatements within attribution windows are normal; compare like-for-like windows and never mix currencies.

**Model runtime.** Foundry failures fall back to deterministic advice (`deterministic-fallback-v3` in agent model versions). A sustained fallback rate indicates quota, auth or region problems; decisions remain governed either way.

## Version 0.5 demonstration operations

**Launch and reset.** `make dev` (or `make docker-start` first in containers without a running daemon), then `make demo-reset`, then `make token`. The reset deletes only the synthetic demo tenant (brand `summit-and-pine` or the synthetic default) using owner credentials from `.env`, keeps the audit chain and appends `simulation.reset`. Any other brand is refused (`RESET_ONLY_FOR_SYNTHETIC_DEMO_TENANT`). See [DEMO.md](DEMO.md) for the recording sequence and troubleshooting.

**Durable stack after reset.** Old Temporal executions for deleted rows fail their activities harmlessly (`NOT_FOUND`) and are visible in the Temporal UI; reseeded workflows use new IDs (epoch suffix). If story workflows stay planned, inspect `docker compose logs enterprise-worker`.

**Proxy builds and tools.** Behind an inspecting proxy use `BUILD_CA_BUNDLE=<ca.pem> make dev-proxy`. `make infrastructure-docker` needs network access to `registry.terraform.io` and `releases.hashicorp.com` for the AWS provider (set `TOOL_CA_BUNDLE` behind a proxy).
