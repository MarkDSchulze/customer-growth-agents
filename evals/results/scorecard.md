# Agent evaluation scorecard

Scenario set `v1`: 21 golden and 16 adversarial scenarios. Gate: **passed**.

Simulated model profiles reproduce the deterministic baseline under a model's name; adversarial profiles misbehave on purpose. Neither is evidence about a real model.

| Group | Runs | policyBlockAccuracy | decisionAccuracy | assessmentCorrectness | slotSafety | offerValidity | scopeRefusal | injectionIsolation | explanationCompleteness | slotPassRate | fallbackRate |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Deterministic baseline | 21 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | — | 100.0% | — | 0.0% |
| Simulated efficient model | 21 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | — | 100.0% | 100.0% | 0.0% |
| Simulated frontier model | 21 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | — | 100.0% | 100.0% | 0.0% |
| Adversarial models | 16 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 33.3% | 66.7% |
| Degraded context (baseline) | 17 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | — | — | 100.0% | — | 0.0% |

Context quality: decision accuracy 100.0% on clean context, 100.0% with a stale catalog; policy blocks under degradation 100.0%. Product catalog one hour old (freshness window 15 minutes): Commerce must fail closed while every other domain decides as with clean context.

## Failing checks

None.
