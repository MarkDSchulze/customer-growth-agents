# ADR-012: Governed AI message personalization inside approved templates

Status: implemented, 2026-12-01. Additive; no API or event version change.

## Context

Until now, AI reasoning in Growth OS chose *which* approved journey to trigger and *when*. Every customer then received the same template copy. The next best action often involves *how* the business responds: for example, acknowledging a resolved service issue, or naming the in-stock product the customer left in their cart. That copy must stay inside the approved template and the business rules. An LLM must not invent offers, make claims, disclose profiling or contact anyone the rules have not cleared.

## Decision

1. **Approved templates with AI slots** (`growth.enterprise.messaging`, `message-templates-v1`). Each journey template (cart-recovery-v1, service-retention-v1, lead-nurture-v1, onboarding-v1) has fixed elements that AI never writes: the greeting with the `{{firstName}}` merge field, the call to action and the consent/unsubscribe footer. It also has bounded slots that AI may write: subject, opening, product line and closing, each with a length limit and an approved default.
2. **Who writes the slots.** If the configured model gateway (OpenAI-compatible or Microsoft Foundry) has `personalize`, it proposes slot copy under a strict JSON schema; otherwise, or on any failure, a deterministic context-aware baseline writes them. The model receives a *minimized brief*: booleans such as `serviceIssueResolved` and `deliveryDelayed`, plus customer-facing names of eligible products. It never receives names, contact data, customer or case IDs, or SKUs. The brief is labelled as untrusted data.
3. **Deterministic content policy on every slot** (`check_slot`):
   - no prices, discounts, offers or free-anything;
   - no urgency or pressure, and no unsupported claims;
   - no links, email addresses or phone numbers;
   - no disclosure of scores, segments, profiling or AI;
   - no internal identifiers;
   - no markup, and merge fields only from the allowlist;
   - a service issue may be mentioned only when recovery is confirmed;
   - only eligible (in stock, entitled, current price) products may be named;
   - tone limits;
   - length limits.

   A failing slot falls back to the template's approved default copy, and the failure is recorded (for example `subject:PRICE_OR_DISCOUNT`, `MODEL_UNAVAILABLE`).
4. **Bound to the decision.** Only eligible journey candidates get a `message` (`PersonalizedMessage`: template, version, source, subject, body, slots, personalized slots, checks, rejections and a SHA-256 seal). It is stored in the decision, so `planHash` and any human approval cover the exact text.
5. **Rechecked just before sending.** `execute` takes the message from the decision and runs `recheck` against the current context. If the seal no longer matches, it fails with `MESSAGE_ALTERED`. If the template version changed, it fails with `MESSAGE_TEMPLATE_CHANGED`. If a policy check now fails, it fails with `MESSAGE_POLICY:<rule>`; for example, a "glad it's resolved" message is blocked if the case reopened. Any of these suppresses the action. The executor payload adds `templateVersion`, `subject`, `body` and `messageHash` to `journeyId`. `validate_parameters` accepts either the bare journey or the complete sealed message, and nothing else. `Action.parameters`, idempotency keys and candidate matching are unchanged.
6. **Explained.** Action explanations include the message. The console's workflow detail shows it with the AI-written slots highlighted, the source and the checks passed.

## Consequences

- Growth OS can respond in a more conversational, context-aware way without giving an LLM authority over offers, recipients, eligibility or timing. Consent, frequency, service suppression, approval and the kill switch still decide whether anything is sent.
- The demo environment has no model configured, so it shows the deterministic baseline (`source: baseline`). Connecting a model changes only who proposes slot copy, not the policy.
- Vendor journey connectors now receive the approved message text. A connector that only supports template IDs can ignore the extra keys. The payload hash changes for new journey actions only.
- **Rollback:** redeploy 0.6.0. Stored decisions with a `message` field remain readable; old executors would reject the extra payload keys, so let in-flight journey actions finish or expire first.
