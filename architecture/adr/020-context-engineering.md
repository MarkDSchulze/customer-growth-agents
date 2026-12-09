# ADR-020: Context engineering — typed bundles, provenance and a business glossary

Status: implemented, 2026-12-06. Additive; API 2.6.0, schema version 4 (unchanged: bundles are stored in the decision record).

## Context

Every decision depends on customer context assembled from several systems of record: consent, CRM, service desk, order management and the product catalog. Before this change Growth OS checked that the context *as a whole* was recent (`CONTEXT_STALE`, five minutes) and passed a minimized fact dictionary to the reasoning model. It could not say which system a fact came from, how old that system's data was, or under what basis it was used, and the meaning of each fact lived only in code.

Decisions are only as good as their context. An operator reviewing a decision, an auditor and an evaluation suite all need to see exactly what each domain knew, where it came from and what it means. Stale or missing data from the system a domain depends on must stop that domain, not silently fall back to defaults.

## Decision

1. **Business glossary** (`contracts/glossary.yaml`, version `glossary-v1`, served at `GET /v2/glossary`).
   - Six context sources (identity, consent, CRM, service, order, catalog), each with a freshness window and a default consent basis.
   - A term for every fact that can reach a domain or model (field, source, data class and plain-language definition).
   - Concepts operators reason with: lifecycle stage, eligibility, consent basis, freshness, current price, stock, margin and margin floor.
   - A contract test keeps the glossary, the fact data classes (ADR-019) and the source list in step.
2. **Provenance.** `CustomerContext.provenance` (optional) maps each source to a `SourceStamp`: the system of record, when it last confirmed the data, and the consent basis.
   - The connector resolver stamps only the sources it actually read. The demo fixtures stamp all six with synthetic systems and ages.
   - Contexts without provenance are treated as one source observed at `observedAt`, so existing producers keep working unchanged.
3. **Context bundles.** For each domain, `context.bundle()` builds a typed `ContextBundle`:
   - only the facts both the domain agent and the reasoning model may read (ADR-019);
   - each field with its value, glossary term, data class, source, system, age, freshness window and consent basis;
   - the sources used, any refusals, and a SHA-256 hash of the content (not the read time).
   The bundle's facts are exactly what `advise()` receives. All bundles are stored on the decision (`Decision.contextBundles`), so the decision record shows what each domain knew.
4. **Fail closed per domain.** Each domain declares the sources it depends on:

   | Domain | Required sources |
   |---|---|
   | Marketing | consent, service |
   | Sales | CRM, service |
   | Commerce | service, order, catalog |
   | Service | service |

   A required source past its freshness window suppresses that domain's actions with `CONTEXT_SOURCE_STALE`; a missing one with `CONTEXT_FIELD_MISSING`. Other domains continue. The check runs at planning and again in the gateway's recheck just before execution. The whole-context `CONTEXT_STALE` check is unchanged.
5. **Explanation.** `explain()` returns `context`: per domain, each fact's business label and definition, value, source and system, age, freshness and consent basis, plus any block. The console's workflow detail shows it as **Context used**.

## Verification

`tests/enterprise/test_context.py` (14 tests):
- the glossary covers every fact, source and data class;
- provenance round trips, and its absence keeps the old single-source behaviour;
- stale service, catalog and consent sources, and missing order and consent sources, block exactly the dependent domains;
- a stale CRM blocks Sales only;
- fresh provenance leaves every decision unchanged;
- bundles are minimized per domain, typed, and hashed by content (same input, same hash; changed value, changed hash);
- the model sees exactly the bundle's facts;
- decisions store the bundles and explanations show them;
- a source going stale after planning is refused before execution;
- the glossary API.

The browser test opens a workflow, checks the Marketing bundle (consent from the consent platform, no order facts) and runs the accessibility scan.

The effect of degraded context on decision quality is measured by the evaluation suite (ADR-017).

## Consequences

- Freshness windows are product defaults in the glossary. A deployment with different source SLAs changes the glossary through review, like any contract.
- Ages are measured against the platform clock; source systems with clock skew can appear older or newer than they are.
- Stored decisions grow by the bundles (a few kilobytes per workflow).
- **Rollback:** producers can omit `provenance`; the single-source fallback then reproduces the previous behaviour.
