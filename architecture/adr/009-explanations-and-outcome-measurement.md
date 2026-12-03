# ADR-009: Deterministic decision explanations and regional outcome measurement

Status: implemented, 2026-11-29. Extends ADR-008. Additive only; no v1 or v2 contract field was removed or retyped.

## Context

Version 0.2 executed governed actions for all five domains, but (a) decisions were visible only as terse reason codes, (b) every domain's deterministic advice used the lead-fit score as its priority, so domain assessments carried no domain meaning, and (c) regional workflows had experiment assignments but no outcome capture, so business results could not be measured outside the v1 cart recovery report. Business stakeholders could not answer "why", and the north-star measure was unavailable for v2.

## Decision

1. **Domain assessments.** `planning.findings()` computes deterministic, typed finding codes per domain from authorized context (for example `CRITICAL_CASE_OPEN`, `PRIORITY_A`, `NO_ELIGIBLE_PRODUCT`). `DeterministicGateway` (also the model fallback) returns a domain-specific priority; missing facts take the conservative interpretation. Candidates gain an optional `rationale` list of positive evidence. Neither findings, priority nor rationale feeds the policy gateway, so model output still cannot grant authority.
2. **Explanations.** `enterprise/explain.py` holds one catalog (signals, tools, reason codes, findings, gateway checks) and derives a business explanation for each workflow view from recorded state. It is descriptive: it reports what the gateway decided and never re-decides. Positive rationale is hidden on suppressed actions. `/v2/catalog` exposes the catalog to the console.
3. **Outcomes.** A new analytical table `enterprise_outcome` (migration 003, forced RLS, insert-only grant for the app role) stores authoritative outcomes (`order_placed`, `lead_converted`, `audience_converted`, `case_resolved`, `retention_renewed`) received through `POST /v2/outcomes` from a bound source identity. Outcomes are idempotent on `outcomeId` with digest conflict detection. `order_placed` also writes order evidence, so a late or earlier order suppresses recovery. Operational tables are not modified by measurement.
4. **Measurement.** `GET /v2/measurement` joins assignments to purpose-specific outcome kinds inside a 72-hour window at report time. Each experiment reports cohorts, Wilson intervals, Newcombe lift intervals, attributed revenue and contribution margin per currency, and an evidence level: `not_randomized` (no control, including Service recovery which is never withheld), `insufficient_sample` (fewer than 100 per arm or open windows) or `experimental_estimate`. Incremental contribution margin per eligible customer is computed only for `experimental_estimate`.
5. **Investigation views.** `GET /v2/customers/{ref}/journey` (purpose-filtered workflows, outcomes, assignments and timeline) and `GET /v2/workflows/{id}/trace` (hash-chained audit records for one workflow, operator/admin only).

## Consequences

- The console can answer, for each signal: opportunity, participating domains, recommendation, why it was eligible or suppressed, approval, what happened, receipt and measured outcome.
- Measurement is honest by construction: the API itself labels evidence strength and refuses incremental figures for weak designs. The demo tenant uses a zero holdout, so it shows attributed outcomes only.
- Outcome ingestion is HTTP-only; there is no Kafka consumer for outcomes, so no AsyncAPI channel is claimed. A JSON Schema is exported at `contracts/outcome-event.schema.json`.
- Report computation is in-process over at most 200k assignments and 500k outcomes per tenant. Larger tenants need a warehouse-backed analytical job; that is out of scope for the reference implementation.
- Rollback: application rollback leaves `enterprise_outcome` unused. Preserve it with audit history.
