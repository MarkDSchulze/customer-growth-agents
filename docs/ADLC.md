# Agent development lifecycle

How Growth OS is built and changed. The lifecycle is written to be reused: none of it depends on this product's domain, only on treating AI output as untrusted and every claim as something that must be executed before it is made.

Growth OS was implemented by AI coding agents working to a human-owned product definition, architecture and set of decisions. The lifecycle below is what keeps that safe: agents can write code quickly, so the gates, not the author, decide what is true.

## 1. Repository conventions an agent reads first

[`AGENTS.md`](../AGENTS.md) is the contract between the repository and any coding agent. It states:

- what to read before changing anything (PRD, architecture, data model, ADRs, implementation status, contracts and policies);
- the non-negotiables: synthetic data only, no secrets in code, prompts, logs or commits, no live messaging, spend or price mutation, AI output untrusted until schema- and policy-checked;
- the required quality gates;
- the rule that no integration, command or test is claimed until it exists and has been executed.

Keep it short and imperative. If an agent repeatedly makes the same mistake, the fix belongs in `AGENTS.md` or in a gate, not in a reminder.

## 2. Decide first: one ADR per capability

Every capability starts as an Architecture Decision Record in [`architecture/adr/`](../architecture/adr/): context, decision, consequences and production boundaries. The ADR states the product need, what the AI may and may not do, which deterministic rule has authority, what is measured, and what would have to be validated outside the repository before production.

A change is one focused commit per ADR containing the decision, contracts, implementation, tests, console surface, documentation and a release-notes entry. Reviewing a capability means reading one commit.

## 3. Contract-first, versioned additively

- Typed models (Pydantic) are the source of truth. `scripts/export_contracts.py` generates OpenAPI, JSON Schema and TypeScript types for the console; `make lint` fails if the committed contracts drift from the code.
- Changes are additive: new optional fields, new enum members, new endpoints. The API version is bumped on every contract change; event contracts are never broken. Database changes are additive migrations.
- Business vocabulary is versioned too: [`contracts/glossary.yaml`](../contracts/glossary.yaml) defines every field an agent may receive, and a test fails if a context field has no definition.

## 4. AI output is untrusted

The architecture assumes every model is wrong some of the time:

- models receive minimized, typed facts limited to their agent's data classes, never contact details or free text from systems of record;
- model output is schema-validated; malformed output falls back to the deterministic baseline;
- generated copy may fill only marked template slots and must pass deterministic content policy;
- deterministic policy authorizes every action and rechecks it immediately before execution;
- every agent has an identity, an owner, a scope, a limit and a kill switch.

## 5. Quality gates

| Gate | Command | What it proves |
|---|---|---|
| Contracts, lint, format, types | `make lint` | Code matches its published contracts; Python and TypeScript type-check |
| Unit and integration tests | `make test` | Behaviour, including policy bypass attempts, isolation and failure paths |
| End-to-end | `make test-e2e` | The subset of tests that drive the whole pipeline, signal to outcome |
| Browser | Playwright (`npm test` in the console) | Every view renders the capability, with axe accessibility checks and mobile layout |
| Agent evaluations | `make eval` | Golden and adversarial scenarios, per model, against a committed baseline |
| Security | `make security` | Secret scan, static analysis (bandit) and dependency audits (Python and npm) |
| Durable stack | `make test-integration`, smoke and load scripts | PostgreSQL, Kafka and Temporal behaviour; run where Docker is available |

CI runs all of them. A gate that is not run is reported as not run, never as passed.

## 6. The evaluation loop

Tests check code; evaluations check agent behaviour.

1. **Scenarios** live in [`evals/scenarios/`](../evals/scenarios/), versioned and synthetic: golden cases for each demo story and adversarial cases (prompt injection, off-policy offers, unsafe or out-of-slot copy, stale or missing context, out-of-scope tools, over-limit orders).
2. **The harness** runs each scenario through the real pipeline in-process, against the deterministic baseline and each model profile, and with degraded context.
3. **Metrics**: domain assessment correctness, policy-block accuracy, slot pass and fallback rates, offer validity, explanation completeness, out-of-scope refusal and the effect of degraded context.
4. **The gate** fails when policy-block accuracy is below 100% or any safety metric falls below [`evals/baseline.json`](../evals/baseline.json). The scorecard is committed, and CI fails if a run changes it without the change being committed.
5. **Raising the baseline** is a deliberate, reviewed change (`--update-baseline`). Lowering it needs an ADR.

When an evaluation finds a real defect, fix the code, keep the scenario, and record the fix in the release notes.

## 7. Honest status tracking

[`delivery/IMPLEMENTATION_STATUS.md`](../delivery/IMPLEMENTATION_STATUS.md) separates two lists:

- **Verified here**: executed in this repository, with the command that proves it.
- **Requires external validation**: anything that depends on a real vendor account, real customers, production load, recovery drills, or business, security and privacy approval.

Claims follow the evidence. Synthetic outcomes are not business results; simulated model profiles and prices are not vendor benchmarks; a connector written to a vendor's documented API is *sandbox integrated*, not production-ready.

## 8. Evidence-based maturity

Each connector and capability carries a maturity level that can only rise with evidence: *interface defined* → *mock* → *sandbox integrated* → *validated against a real account* → *production*. Measurement follows the same principle: an effect is reported as incremental only from a randomized holdout with enough sample and closed outcome windows, and cost per outcome is reported only against that incremental effect.

## Checklist for a new capability

- [ ] ADR with the product need, AI boundary, deterministic authority and production boundary
- [ ] Contracts changed additively, API version bumped, contracts regenerated with `scripts/export_contracts.py`
- [ ] Implementation behind the policy gateway; no new path to an effect that skips the recheck
- [ ] Tests for the happy path, every refusal and the bypass attempts
- [ ] Golden and adversarial scenarios added; `make eval` passes
- [ ] Console surface and a browser test
- [ ] Documentation, release notes and implementation status updated
- [ ] All gates run and their results reported
