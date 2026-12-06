# ADR-019: Agent identity and least privilege

Status: implemented, 2026-12-06. Additive; API 2.5.0, schema version 4 (unchanged: overrides are stored in the tenant configuration).

## Context

Growth OS runs four domain agents (Marketing, Sales, Commerce, Service) and lets each tenant choose models for reasoning and for message copy (ADR-013). Until now the gateway restricted *domains* and *tools*, but the agents themselves had no identity: no owner, no declared scope, no per-agent kill switch, and audit records named a generic worker.

An operator should be able to answer, for any agent or model: who owns it, what it may call, for which purposes, on which data, in which regions, up to what amount, and what it did recently. A tenant should be able to switch one agent off without stopping the others, and nobody should be able to grant an agent more than it was designed for.

## Decision

1. **Every agent and model has an identity** (`AgentIdentity`):
   - `agentId`, `kind` (`domain_agent` or `model`), `domain`, `label`, `owner`.
   - `tools`, `purposes`, `dataClasses`, `regions`.
   - `approvalLimit`: the largest order value the agent may commit without a person.
   - `enabled` (a per-agent kill switch) and `version`.
2. **Scope is defined in code** (`growth/enterprise/agents_registry.py`, registry `agents-v1`) and changes only through review.

   | Agent | Owner | Tools | Data classes | Approval limit |
   |---|---|---|---|---|
   | `marketing-agent` | Marketing operations | journeys, approved audiences | consent, service, behavioral, contact | none (no monetary commitments) |
   | `sales-agent` | Sales operations | seller tasks | service, behavioral, contact | none |
   | `commerce-agent` | Digital commerce | recommendations, agent quotes, agent checkout | service, order, commercial | 5,000 |
   | `service-agent` | Customer service | service recovery tasks | service, order, contact | none |
   | `model:<profile>` | Platform AI governance | none | consent, service, order, commercial, behavioral | none |

   Models never call tools and never read contact data.
3. **Tenants can only narrow.** `TenantConfig.agentOverrides` (`PUT /v2/agents/{agentId}`, admin only) can switch an agent or model off, lower its approval limit, or remove tools, purposes, data classes or regions.
   - Any override that would add something is refused with `AGENT_SCOPE_WIDENING_DENIED` (422).
   - Every change is written to the audit journal (`tenant.agent`).
   - An empty override restores the code-defined scope.
4. **Enforced twice, deterministically.**
   - *At planning:* each candidate is checked against its domain agent's effective scope. Out-of-scope calls are suppressed with `AGENT_DISABLED`, `AGENT_TOOL_OUT_OF_SCOPE`, `AGENT_PURPOSE_OUT_OF_SCOPE` or `AGENT_REGION_DENIED`.
   - *Just before execution:* the gateway's deterministic rebuild applies the same checks to the current registry. An agent switched off after planning takes no action.
5. **Minimized facts by data class.** Each domain's advice receives only the facts whose data class both its agent and the reasoning model may read. With the code-defined scopes this changes no baseline decision (tested). A switched-off model is not called; the deterministic baseline advises instead. A switched-off domain agent's assessment uses the baseline and it takes no action.
6. **Approval limit.** An agent checkout above the lower of the tenant's `agentCheckoutApprovalAbove` and the Commerce agent's `approvalLimit` waits for a person, records `AGENT_APPROVAL_LIMIT` in its rationale, and creates the Sales review task.
7. **Attribution.** Domain-agent assessments, action intents and action results are journalled with the agent's ID as the actor. `GET /v2/agents` returns each identity, the tenant's narrowing, which model is selected for what, and the agent's eight most recent audit entries with workflow links.

## Console

**Operate → Agents** shows one card per domain agent (owner, ID, tools, purposes, data, regions, approval limit, switch, recent actions linking to the workflow) and a table of model identities.

## Verification

`tests/enterprise/test_agent_identity.py` (23 tests) proves that:
- a tool from another domain, a purpose not granted and the wrong region are refused;
- a disabled agent is refused at planning, and after planning just before execution;
- a model receives only the facts for its data classes, and less when narrowed;
- minimization leaves baseline decisions unchanged;
- a switched-off model falls back to the baseline;
- an order above a lowered agent limit waits for a person while a smaller one executes;
- every widening override is refused, unknown agents are refused, and narrowing is audited;
- executed actions are attributed to the acting agent;
- the API enforces roles (viewer reads, only admin changes) and refuses widening.

The browser test opens the Agent Registry, checks the scope and recent actions, runs the accessibility scan, and switches an agent off and on.

## Consequences

- Identities are internal to one Growth OS deployment. They are not cryptographic workload identities and are not federated with an identity provider; that would be the next step for multi-service deployments.
- The model data-class check applies to reasoning. Message copy is already limited to approved template slots and checked by the content policy (ADR-012).
- **Rollback:** remove `agentOverrides` from tenant configs; the code-defined scopes allow everything that was allowed before this change.
