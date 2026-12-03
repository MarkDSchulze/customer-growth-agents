# ADR-015: Agentic commerce: verified agent mandates, governed quotes and checkout

Status: implemented, 2026-12-03. Additive; API 2.3.0, schema version 4.

## Context

Customers increasingly send AI agents to discover, compare and buy on their behalf: consumer assistants, and procurement agents for B2B accounts. An agent can only choose what it can verify. Growth OS should let a verified agent see accurate, governed facts and complete a purchase inside the business's rules, using the same model as the other domains: AI recommends, rules decide, people approve what matters.

## Decision

1. **Mandate and registry.**
   - `AgentMandate` carries the agent ID and platform (`ucp`, `acp`, `a2a`, `mcp`, `direct`), the principal (`customerRef`), the scope (`browse`, `quote` or `purchase`), the maximum amount and currency, the allowed merchants, an expiry, `offersAllowed` and the verification status.
   - Tenants opt in with `agentCommerceEnabled`, an allow-list of agent platforms and agent IDs, and the `agent_commerce` purpose. The purpose is not in the default purposes.
   - `mandate_refusals` is the only judge of a mandate, and it is deterministic. It refuses with a reason code when commerce is disabled, the platform is not allowed or the agent is unknown, the mandate is unverified, revoked or expired, the scope is insufficient, the amount is over the limit, the principal does not match a verified customer, or the merchant is not allowed. Models never decide mandate validity.
2. **Signal and purpose.**
   - `POST /v2/agent/requests` verifies the mandate first.
   - A refused request is recorded with its reasons and never reaches planning or an adapter.
   - A verified request becomes an `agent_purchase_request` signal (purpose `agent_commerce`) in the normal durable workflow. Because the purchase is customer-initiated, it is never held out.
3. **Agent-legible catalog.** `GET /v2/agent/catalog?mandate=` returns structured facts from the systems-of-record context: name, price (when current), stock, a delivery promise from the order system and the return policy. It also returns any approved offer the mandate qualifies for, with its wording verbatim. There are no model-written claims and no urgency or persuasion copy.
4. **Commerce tools.**
   - `issue_agent_quote` issues a sealed `AgentQuote` with a stable quote ID and a validity window. Its lines, subtotal, offer, total, delivery promise and return policy are sealed by hash.
   - `create_agent_checkout` sends the quote reference with a simulated delegated-payment token (`simpay_…`) through the simulation adapter. The idempotency key and receipt follow the existing pattern.
   - The payload allow-list accepts only these fields.
5. **Cross-domain rules.**
   - **Service:** during an open critical case the purchase may proceed, because the customer initiated it. No offer is attached, and Service gets a recovery or awareness task. A tenant can instead set `agentCriticalCasePolicy: hold`.
   - **Commerce:** checks stock for the quantity, price freshness, delivery feasibility against `deliverBy`, and the offer's margin floor.
   - **Marketing:** only approved offers that list the `agent-commerce` journey, inserted verbatim, only when `offersAllowed` is true, within budget and frequency rules.
   - **Sales:** a quote above `agentCheckoutApprovalAbove` creates a `create_seller_task` (`agent-order-review`), and the checkout waits for human approval, which is bound to the plan hash.
6. **Gateway recheck.** Immediately before execution, the gateway rechecks:
   - mandate validity, including revocation through `POST /v2/agent/mandates/{id}/revoke`;
   - the quote seal and expiry;
   - current price (`QUOTE_PRICE_CHANGED`) and stock;
   - the offer's eligibility;
   - the case status;
   - plus every existing check: consent, policy version and kill switches.
7. **Protocol adapters.**
   - `growth.connectors.agent_protocols` maps UCP-style and ACP-style payloads onto the neutral contract.
   - These are illustrative mappings. They are **not validated against any published version of either protocol, and no conformance is claimed.** No external endpoint is called.
   - Both are registered as *mock implemented*, and A2A/MCP direct access as *interface defined*.
8. **Measurement.**
   - Outcomes carry an optional `channel` (`agent`).
   - `GET /v2/measurement` adds `agentChannel`: requests, verified, refused by reason, quotes, checkouts completed, awaiting approval, approved and suppressed, conversion, and attributed agent-channel revenue.
   - Agent purchases are never withheld, so the evidence level is `not_randomized` and revenue is attributed, never incremental.
9. **Console.**
   - Commerce gets an *Agent channel* panel.
   - Workflow detail adds an *Agent mandate verified* step and a governed-quote card.
   - The Overview's Commerce card counts agent requests.

## Consequences

- **Storage:** schema version 4 adds `enterprise_agent_mandate` and `enterprise_agent_request` (row-level security, application grants) and a nullable `enterprise_outcome.channel`. Older outcome fingerprints are unchanged.
- **Demo:** four deterministic stories, AG1–AG4. The Basecamp tent stock was raised to 64 so a 40-tent order is feasible.
- **Not included:**
  - real agent identity verification (signatures, attestations);
  - real payment, refunds or order mutation in a commerce platform;
  - budget in currency for offers;
  - quotes in more than one currency.
- **Rollback:** redeploy 0.8.0. The new tables and column are unused by older code. Tenants without `agent_commerce` in `allowedPurposes` are unaffected.
