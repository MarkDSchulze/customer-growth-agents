# ADR-021: Customer trust in AI-assisted service

Status: implemented, 2026-12-06. Additive; API 2.8.0, schema version 5 (the outcome kind constraint is widened).

## Context

Growth OS lets AI write parts of customer messages (ADR-012) and answers customers' own AI agents (ADR-015, ADR-016). Customers are entitled to know when AI was involved, to reach a person whenever they want, and to understand what data was used about them. The business needs to see whether automated contact is causing harm (escalations, complaints, opt-outs), not only whether it converts.

Before this change:
- a message showed which slots AI wrote to the operator, but nothing told the customer;
- there was no customer-initiated route to a person, and nothing stopped automated marketing after a customer asked for one;
- decision context (ADR-020) was visible to operators only, in technical terms;
- measurement counted conversions only.

## Decision

1. **Disclosure in fixed wording.** Every journey message carries a disclosure paragraph chosen by how the copy was written:
   - `ai_assisted` (any slot written by a model): "Written with help from AI. Reply PERSON or use the link to reach our team: {{personLink}}"
   - `automated` (approved baseline copy): "This is an automated message. Reply PERSON or use the link to reach our team: {{personLink}}"

   The disclosure is inserted by `messaging.compose()` after the slots, outside anything a model can write, and recorded as `PersonalizedMessage.aiInvolvement` and `disclosure` (optional fields). A new content-policy rule, `AUTHORSHIP_CLAIM`, rejects any slot that claims who wrote the message ("written by", "a real person", "not a bot", "automated", "personally" and similar), so the only statement of authorship is the disclosure.

   The execution-time recheck refuses to send (`MESSAGE_DISCLOSURE_MISSING`) when the disclosure is absent, altered, or does not match the message's source. `human` is reserved for copy written by people and is not produced by the system today.
2. **A person on request.** `POST /v2/customers/{customerRef}/human-contact?request={id}` (producer or admin; the message link handler calls it):
   - records an `escalation_requested` outcome (idempotent per request ID);
   - ingests a new `human_contact_requested` signal (purpose `service_recovery`, never held out) that plans a Service handoff through the existing `create_service_recovery_task` tool with `taskType: customer-requested-person` and rationale `CUSTOMER_REQUESTED_PERSON`;
   - for 72 hours, the customer context carries `humanContactRequested`, and every Marketing candidate (journeys and paid-media audiences) is suppressed with `HUMAN_CONTACT_REQUESTED`, at planning and again before execution. Service work continues.
3. **Data-use transparency.** `GET /v2/customers/{customerRef}/data-use` (viewer, operator, admin) lists the fields used in that customer's decisions, built only from the stored context bundles (ADR-020): label, meaning, source system, the domains that used it, and the basis, in a plain sentence the customer could read. Contact data is never in a bundle, so it never appears.
4. **Agent-channel notice.** Every agent-channel REST response and therefore every MCP tool result adds `aiInvolvement: "automated"`, `humanContact` (a person is available; the agent should say so when asked) and `dataUse` (what agent decisions use and that no marketing profile or contact data is shared). These are additive fields.
5. **Trust measures.** New outcome kinds `escalation_requested`, `complaint` and `opt_out` (additive). They are recorded like other outcomes but are never counted as conversions. For each experiment, `measurement.report()` adds the share of customers with each trust outcome within 72 hours of assignment, by arm, with Wilson intervals. A **harm signal** is raised when the treatment rate's lower bound is above the control rate's upper bound. `GET /v2/value` shows these next to cost, so efficiency is never read without harm.

## Console

- Workflow detail: the message preview shows the disclosure, labelled as fixed wording.
- **Operate → Customers**: a **Data used** panel for the selected customer.
- **Operate → Value**: a **Customer trust** panel with rates by arm and the harm signal.

The demo story F (opted-out customer) now ends with the customer asking for a person.

## Consequences

- A model cannot remove, edit or contradict the disclosure; tampering blocks the send.
- Asking for a person has an immediate, enforced effect on automated contact, and the handoff is an audited action like any other.
- The data-use view can only show what decisions actually used, because it reads the decision records.
- Harm is measured against the same randomized holdout as lift. With small or immature samples the rates are descriptive only; the evidence level is shown alongside.
- The disclosure wording is fixed in code. Changing it is a reviewed change, and a template version bump if the wording changes.
- In durable (Temporal) mode the enterprise worker starts a person-link workflow without a source binding only when the API recorded that exact request (an `escalation_requested` outcome from the person link, same request ID and customer). Forged or mismatched events still need a binding, as with agent-gateway events.

## Not done

- The person link itself and the PERSON reply keyword are handled by the delivery system; Growth OS provides the endpoint they call.
- Complaint and opt-out outcomes must come from the systems of record; the demo records none.
- Regional legal wording for AI disclosure is a business and legal decision and requires external validation.
