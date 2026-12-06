# ADR-018: AI unit economics

Status: implemented, 2026-12-06. Additive; API 2.7.0, schema version 5 (new table `enterprise_model_usage`).

## Context

Tenants choose which models reason and write copy (ADR-013), and each profile declares a price. Growth OS did not record what those choices cost, so nobody could answer "what does a decision cost?", "what did the AI cost per conversion?" or "did it pay for itself?". The last question is the one that matters, and it is also the easiest to answer dishonestly: attributing every treated customer's purchase to the AI inflates value, and point estimates hide uncertainty.

## Decision

1. **Meter every call to a selected model.** `MeteredGateway` wraps the reasoning and content gateways for each plan and records one row per call in `enterprise_model_usage`:
   - tenant, workflow, purpose and the acting agent (ADR-019);
   - model profile and use (`reasoning` or `content`);
   - input and output tokens, with `tokenSource`: `reported` when the provider returns OpenAI-style `usage` (the OpenAI-compatible and Foundry gateways now pass it on), otherwise `estimated` (characters / 4);
   - latency, whether the model fell back, and cost in micro-units of the profile's currency (`NULL` when no price is declared).

   Prompts, facts, customer references and outputs are never stored. The built-in deterministic baseline is not metered: it has no model cost.
2. **Simulated profiles for development.** `sim-efficient` and `sim-frontier` (`provider: simulated`) exist only in the development runtime. They return the baseline's advice and copy under a model name, with estimated tokens and prices labelled *"Synthetic price, not a vendor quote."* The demo tenant selects them so cost is visible. Operators cannot register a `simulated` profile.
3. **Economics report** (`GET /v2/value`, roles viewer, operator and admin):
   - **Operational ratios:** AI cost per decision, per executed action and per action approved by a person.
   - **Cost per attributed conversion**, always labelled *attributed, not causal*.
   - **Cost per incremental conversion and return on AI cost**, only for experiments that `measurement.report()` classifies as `experimental_estimate` (randomized holdout, at least 100 per arm, closed 72-hour windows). Both are ranges from the conservative lift interval. The AI cost of the treatment arm is the treated customers times the mean metered cost per decision for that purpose. Return uses contribution margin per conversion, never attributed revenue. If the interval includes zero, the worst case is reported as unbounded and the result is flagged.
   - Otherwise the experiment is listed as **not estimable**, with the measurement's reason.
   - **Model breakdown:** calls, tokens (and the estimated share), mean latency, fallbacks and cost per profile.
   - **Manual-handling comparison:** executed actions per domain times `TenantConfig.humanHandlingCost`, a tenant-set assumption (illustrative synthetic defaults). It compares handling cost only and says so.
4. **Demo maturity.** The standard demo cohort is too small and too recent, so the Value view truthfully shows *not estimable*. `scripts/demo_reset.py --mature-cohort` adds a backdated synthetic cart-recovery holdout (600 per arm, closed windows) so the incremental path can be demonstrated; its experiment ID ends in `mature-sample` and the console badges it *Synthetic mature sample*.

## Console

**Operate → Value**: cost tiles, incremental value per experiment (ranges and a lift-interval bar with zero marked), cost by model, and the manual-handling comparison. Unavailable figures are explained, never shown as zero.

## Verification

`tests/enterprise/test_economics.py` (11 tests):
- exact cost arithmetic in micro-units, and unpriced profiles;
- every selected-model call metered with the acting agent, purpose and estimated tokens;
- the baseline not metered;
- provider-reported tokens taking precedence, and never leaking to a later call;
- usage rows holding no customer data or secrets;
- incremental cost withheld without a randomized estimate;
- mature-holdout ranges computed from margin, not revenue;
- an interval including zero giving an unbounded worst case and a negative best-case return;
- configurable manual-handling cost;
- API roles;
- simulated profiles only where enabled.

The browser test opens Value, checks the cost tiles, the synthetic-price notice, the simulated model and the absence of any incremental claim on the demo cohort, and runs the accessibility scan.

## Consequences

- Simulated profiles and their prices are not evidence of any real model's cost or quality.
- Estimated tokens can differ materially from a provider's tokenizer; the report shows the estimated share.
- Cost of the treatment arm is an average-based estimate; it does not include infrastructure, people or vendor costs.
- **Rollback:** application rollback leaves `enterprise_model_usage` unused; the demo tenant can select the baseline again.
