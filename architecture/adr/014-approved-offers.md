# ADR-014: Approved offers: business-defined, rule-gated, AI-chosen, measured

Status: implemented, 2026-12-02. Additive; API 2.2.0 (new optional tenant-policy and message fields).

## Context

Until now, Growth OS never used an offer: AI-written message lines are barred from mentioning prices, discounts or offers (ADR-012), and the original guidance was not to broaden into discounts without explicit approval. Real businesses do use approved promotions to drive a sale. The product owner approved adding them on 2026-12-02, on condition that an offer is defined by the business, gated by deterministic rules and measured. Live messaging, spend and price mutation remain disabled.

## Decision

1. **Business-defined offers.** `TenantConfig.offers` holds the approved offers. Each defines:
   - `id`, `name` and the exact customer-facing wording (`text`), which is inserted verbatim;
   - `costRate`, the share of order value given away, and `minMarginRate`, the margin that must remain;
   - the journeys it applies to and its audiences (`any`, `hesitant`, `engaged`, `business`);
   - a validity window;
   - a budget (`maxGrants`, the maximum number of customers granted the offer);
   - per-customer frequency (`maxPerCustomerDays`);
   - a measurement holdout (`holdoutFraction`);
   - whether it always needs approval (`requiresApproval`).

   Offers are policy: changing them requires a new policy version.
2. **Deterministic eligibility** (`growth.enterprise.offers.blockers`). An offer is considered only if all of these hold:
   - the journey matches, the offer has started and has not expired;
   - no critical service case is open;
   - the customer has no recent order and has email consent;
   - the customer is in the offer's audience;
   - every eligible product keeps the margin floor (an unknown margin fails closed);
   - the budget is not exhausted;
   - the customer has had no offer within the frequency window.
3. **AI chooses, never creates.** The composer's brief lists only offers that already passed every rule (id and approved wording). The model may return one of those ids or none, constrained by a strict JSON-schema enum. Any other id is rejected (`offer:NOT_ELIGIBLE`) and no offer is sent. AI-written lines still may not mention prices, discounts or offers. Without a model, the deterministic baseline offers only to customers who are not already highly engaged.
4. **Measured.** Each offer-eligible customer is assigned, stably and at random, to the offer arm or a holdout arm. The holdout arm receives the same message without the offer.
   - The assignment is recorded as experiment `<purpose>:offer-<id>`: treatment means the offer was sent, control means the same message without it.
   - Measurement reports it with the usual evidence levels (`experimentType: offer`).
   - Grants are reserved at planning, and the budget counts them.
5. **Approval and recheck.**
   - An offer whose `costRate` is at least `offerApprovalCostRate` (default 15%), or which is marked `requiresApproval`, puts the journey into `AWAITING_APPROVAL`. Approval binds the exact message, including the offer, through the plan hash and the message seal.
   - Just before sending, the gateway rechecks the offer against current policy and context. If the offer was removed or its wording changed, the action is suppressed with `OFFER_CHANGED`; if the offer is now ineligible, with the specific blocker.
6. **Console.** The message preview marks the approved offer block and explains holdout. Governance lists approved offers with their guardrails.

## Consequences

- Offers can now help a hesitant customer decide, without an LLM ever setting a price, inventing terms or exceeding margin, budget or frequency rules.
- The demo tenant has one offer, `TRAIL10`: 10% off for hesitant cart abandoners, a 20% margin floor, 60 grants and 50% held out. The Ridgeline E-Mountain Bike (27% margin) is excluded by the margin floor. The offer experiment shows "insufficient sample", and synthetic outcomes are not evidence of offer effect.
- **Not included:** redemption tracking from the commerce platform, unique codes per customer, and budget expressed in currency rather than grants.
- **Rollback:** redeploy 0.7.0 and re-provision tenants without `offers` under a new policy version. Stored decisions with offer fields remain readable.
