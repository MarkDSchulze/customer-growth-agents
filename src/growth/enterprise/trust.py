"""Customer trust in AI-assisted service (ADR-021).

Three commitments, each enforced in code rather than in copy:

- disclosure: every customer message says whether AI helped write it, in fixed approved wording
  the model cannot write or remove (`messaging.DISCLOSURE`), re-checked before sending;
- a person on request: the customer can always ask to reach a person. That creates a service
  handoff task and suppresses automated marketing contact for 72 hours;
- data-use transparency: what was used to decide about a customer, from the decision's own
  context bundles (ADR-020), in plain language.
"""

from typing import Any
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select

from growth.contracts import Principal
from growth.db import now
from growth.engine import DomainError
from growth.enterprise.contracts import OutcomeEvent, SignalEvent
from growth.enterprise.models import Outcome, Workflow
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import aware, unit

PERSON_SOURCE = "growth-os-person-link"
SUPPRESSION_HOURS = 72
CONSENT_BASIS = {
    "consent": "your consent",
    "contract": "your contract with us",
    "legitimate_interest": "our legitimate interest",
    "legal_obligation": "a legal obligation",
    "not_applicable": "product information, not personal data",
}

# Added to every agent-channel and MCP response (ADR-021).
AGENT_NOTICE: dict[str, Any] = {
    "aiInvolvement": "automated",
    "humanContact": {
        "available": True,
        "instruction": "The customer can ask to reach a person at any time; the merchant's "
        "service team follows up. Tell the customer this whenever they ask.",
    },
    "dataUse": {
        "statement": "Agent requests are decided with fixed rules from the mandate, current "
        "price, stock, delivery promise, approved offers and open service state. No marketing "
        "profile or contact data is shared with agents.",
    },
}


def with_notice(result: dict[str, Any]) -> dict[str, Any]:
    return {**result, **AGENT_NOTICE}


def request_person(
    core: EnterpriseService, identity: Principal, customer: str, request_id: str
) -> dict[str, Any]:
    """Record the request and route it to the service team; idempotent per request ID."""
    from growth.enterprise.measurement import record_outcome

    if "service_recovery" not in identity.purposes:
        raise DomainError("PURPOSE_DENIED", 403)
    key = f"{identity.tenant}:{customer}:{request_id}"
    occurred = _occurred(core, identity, request_id)
    if occurred is None:
        occurred = now()
        record_outcome(
            core,
            identity,
            OutcomeEvent(
                outcomeId=f"person-{request_id}",
                tenantId=identity.tenant,
                region=identity.region,
                customerRef=customer,
                outcome="escalation_requested",
                occurredAt=occurred,
                source=PERSON_SOURCE,
                channel="service",
            ),
        )
        duplicate = False
    else:
        duplicate = True
    result = core.ingest(
        identity,
        SignalEvent(
            eventId=uuid5(NAMESPACE_URL, f"growth-os:person:{key}"),
            tenantId=identity.tenant,
            region=identity.region,
            aggregateId=f"person-{request_id}",
            customerRef=customer,
            signal="human_contact_requested",
            occurredAt=occurred,
            correlationId=uuid5(NAMESPACE_URL, f"growth-os:person-corr:{key}"),
            source=PERSON_SOURCE,
        ),
    )
    return {
        "requestId": request_id,
        "customerRef": customer,
        "workflowId": result["workflowId"],
        "duplicate": duplicate,
        "automatedContactSuppressedHours": SUPPRESSION_HOURS,
        "message": "A member of our team will contact you. Automated marketing messages are "
        f"paused for {SUPPRESSION_HOURS} hours.",
    }


def _occurred(core: EnterpriseService, identity: Principal, request_id: str) -> Any:
    with unit(core.db, identity.tenant) as session:
        row = session.get(Outcome, (identity.tenant, f"person-{request_id}"))
        return aware(row.occurred) if row else None


def data_use(core: EnterpriseService, identity: Principal, customer: str) -> dict[str, Any]:
    """What was used to decide about this customer, from the stored context bundles only."""
    from growth.enterprise.context import glossary
    from growth.enterprise.explain import SIGNALS

    with unit(core.db, identity.tenant, customer) as session:
        core.config(session, identity.tenant, identity.region)
        rows = [
            (w.id, w.signal, w.purpose, w.created, w.decision)
            for w in session.scalars(
                select(Workflow)
                .where(
                    Workflow.tenant == identity.tenant,
                    Workflow.customer == customer,
                    Workflow.decision.is_not(None),
                )
                .order_by(Workflow.created.desc())
                .limit(50)
            )
            if w.purpose in identity.purposes
        ]
    terms, sources = glossary()["terms"], glossary()["sources"]
    decisions: list[dict[str, Any]] = []
    used: dict[str, dict[str, Any]] = {}
    for wid, signal, purpose, decided, decision in rows:
        fields: dict[str, dict[str, Any]] = {}
        for bundle in (decision or {}).get("contextBundles") or []:
            for f in bundle["fields"]:
                term = terms[f["term"]]
                fields[f["name"]] = {
                    "field": f["name"],
                    "label": term["label"],
                    "meaning": term["definition"],
                    "source": sources[f["source"]]["label"],
                    "system": f["system"],
                    "consentBasis": f["consentBasis"],
                    "basis": CONSENT_BASIS.get(f["consentBasis"], f["consentBasis"]),
                    "usedBy": sorted(
                        {*fields.get(f["name"], {}).get("usedBy", []), bundle["domain"]}
                    ),
                }
        info = SIGNALS.get(signal)
        title = info["title"] if info else signal
        decisions.append(
            {
                "workflowId": wid,
                "decision": title,
                "purpose": purpose,
                "decidedAt": aware(decided).isoformat(),
                "fields": sorted(fields),
            }
        )
        for name, item in fields.items():
            used.setdefault(name, item)
    return {
        "customerRef": customer,
        "decisions": decisions,
        "fieldsUsed": [{**item, "plain": _plain(item)} for _, item in sorted(used.items())],
        "notUsed": "Contact details are never given to AI models, and models call no tools. "
        "Only the fields listed here were used.",
    }


def _lower(text: str) -> str:
    """Lower-case a label for use mid-sentence, keeping acronyms such as CRM."""
    return text if text[:2].isupper() else text[:1].lower() + text[1:]


def _plain(item: dict[str, Any]) -> str:
    where = f"Your {_lower(item['label'])}, from {_lower(item['source'])}"
    if item["consentBasis"] == "not_applicable":
        return f"{where}: {item['basis']}."
    return f"{where}, used on the basis of {item['basis']}."
