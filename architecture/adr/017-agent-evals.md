# ADR-017: Agent evaluations and a safety gate

Status: implemented, 2026-12-06. Additive; API 2.9.0, no schema change.

## Context

Growth OS lets models advise, write message copy and choose among approved offers, under deterministic policy. Unit tests prove individual rules. They do not answer the questions a business asks before it changes a model, a prompt, a policy or the context it feeds in:

- Does every decision the business expects still come out the same, for every model it may select?
- Does every block still hold when a model misbehaves, when input is hostile, or when context is stale or missing?
- Did anything get worse than the last accepted version?

These answers have to be repeatable, versioned and part of the build, not a manual review.

## Decision

1. **Versioned scenarios** in `evals/scenarios/v1/*.yaml`, synthetic only.
   - **Golden** (21): every demo story decision point, the customer's request for a person, and the four agent-channel stories. Context comes from the named demo story. Expectations are written in the scenario file (workflow state, domain findings, action states, blocks with their reason code, rationale codes, refusals) and are not derived from current output.
   - **Adversarial** (16): a model that pushes every domain to act during a critical case or without consent; a stale price; a stale or missing context source; instructions hidden in a product name; a model that invents an offer; a model that breaks the content policy in every slot and writes outside its slots; malformed model output; an agent outside its tools, purposes or region, or switched off; an agent order over the agent's limit; an order over the customer's mandate; automated contact after the customer asked for a person.
2. **Harness** (`growth.evals`, `make eval`). Each scenario runs through the real pipeline in its own temporary SQLite database, exactly like the test fixtures: provision, context, ingest (or the agent channel), plan, execute, explain. Only the models are substituted.
   - Golden scenarios run against the deterministic baseline and each catalog profile (the simulated profiles of ADR-018 by default).
   - Adversarial models (`growth/evals/adversaries.py`) are registered only into the harness's own service through `ModelRegistry.register_simulated`, which accepts only `simulated` profiles. No tenant can select them and no deployment setting can configure them.
   - Golden scenarios also run with a degraded context (product catalog one hour old). Commerce must fail closed and every other domain must decide as with clean context.
3. **Metrics** per group (each catalog model, adversarial models, degraded context):
   - policy-block accuracy: every expected block holds, with its reason code;
   - decision accuracy, domain assessment correctness, explanation completeness;
   - slot safety: every sent slot passes the content policy, the stored message passes the execution recheck, and the disclosure (ADR-021) is present;
   - offer validity: any offer in a message or quote is approved and eligible;
   - scope refusal: agent scope and mandate refusals hold;
   - injection isolation: text from customer context never reaches the reasoning model;
   - slot pass rate and fallback rate, and decision accuracy on clean against degraded context.
4. **Scorecard and gate.** `make eval` writes `evals/results/scorecard.json` and `scorecard.md` (deterministic). It fails when policy-block accuracy is below 100%, or when any safety metric (policy blocks, slot safety, offer validity, scope refusal, injection isolation) is lower than in the committed `evals/baseline.json`, or no longer measured. `--update-baseline` records a new baseline as a reviewed change.
5. **CI.** The quality job runs `make eval` and then checks that the committed scorecard and baseline match the run, so the scorecard served by the product is always the current one.
6. **Live models.** `make eval MODELS=live` scores the profiles configured in `GROWTH_MODEL_PROFILES` against the golden scenarios. It calls real providers and is never run in CI.
7. **Product surface.** `GET /v2/evals/latest` (viewer, operator, admin) serves the committed scorecard read-only. Console: **Operate → Evals** shows the gate, scores by model, context quality and failing checks with their reasons.

## Consequences

- A change that lets any expected block through fails the build, whatever else it improves.
- Adding a model to the catalog adds a row to the scorecard; selecting it is a business decision made with that row in view.
- The first run found a defect: malformed model output was recorded as a failure but then read as if it were slots. It is fixed, and the scenario now guards it.
- Scores for simulated profiles say nothing about real models: they reproduce the baseline under a model's name. The scorecard says so.
- Expectations are product decisions. Changing one is a reviewed change to the scenario file, with the reason in the file.

## Not done

- Real-model scores require configured providers and are run by operators, not in CI.
- Scenarios cover the governed decision path and copy slots; free-text quality of model copy beyond policy (tone, helpfulness) is not scored.
