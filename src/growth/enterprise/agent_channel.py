"""Agent channel operations (ADR-015): mandates, governed catalog, requests, console view."""

from types import SimpleNamespace
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from growth.contracts import Principal
from growth.db import now
from growth.engine import DomainError
from growth.enterprise.agent_commerce import (
    AgentRequestView,
    agent_offer,
    mandate_refusals,
    price_lines,
    product_facts,
)
from growth.enterprise.contracts import (
    AgentMandate,
    AgentPurchaseRequest,
    CustomerContext,
    Scope,
    SignalEvent,
    TenantConfig,
)
from growth.enterprise.models import AgentMandateRecord, AgentRequestRecord, Workflow
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import digest, journal, unit

AGENT_SOURCE = "agent-gateway"
COLUMNS = (
    "id",
    "mandate",
    "customer",
    "agent",
    "platform",
    "request",
    "status",
    "reasons",
    "workflow",
    "created",
)


def _require_purpose(identity: Principal) -> None:
    if "agent_commerce" not in identity.purposes:
        raise DomainError("PURPOSE_DENIED", 403)


def _context(
    core: EnterpriseService, session: Session, identity: Principal, customer: str
) -> CustomerContext | None:
    probe = Workflow(
        tenant=identity.tenant,
        id="agent-context",
        region=identity.region,
        customer=customer,
        purpose="agent_commerce",
        aggregate="agent-context",
        signal="agent_purchase_request",
        source=AGENT_SOURCE,
        event_id="agent-context",
        correlation=str(uuid5(NAMESPACE_URL, f"{identity.tenant}:{customer}")),
        policy="agent-context",
    )
    try:
        context = core.context(session, probe)
    except DomainError:
        return None
    return context if context.identityKnown else None


def _scope(identity: Principal, config: TenantConfig, customer: str, key: str) -> Scope:
    return Scope(
        tenantId=identity.tenant,
        region=identity.region,
        customerRef=customer,
        purpose="agent_commerce",
        correlationId=str(uuid5(NAMESPACE_URL, f"{identity.tenant}:{key}")),
        workflowId=digest([identity.tenant, "agent", key]),
        policyVersion=config.policyVersion,
        actor=identity.subject,
    )


def register_mandate(
    core: EnterpriseService, identity: Principal, mandate: AgentMandate
) -> dict[str, Any]:
    """Record a mandate presented by an agent platform and return the deterministic verdict."""
    _require_purpose(identity)
    with unit(core.db, identity.tenant, mandate.principal) as session:
        config = core.config(session, identity.tenant, identity.region)
        row = session.get(AgentMandateRecord, (identity.tenant, mandate.mandateId))
        body = mandate.model_dump(mode="json")
        if row and row.customer != mandate.principal:
            raise DomainError("MANDATE_CONFLICT")
        if row:
            row.mandate, row.updated = body, now()
        else:
            session.add(
                AgentMandateRecord(
                    tenant=identity.tenant,
                    id=mandate.mandateId,
                    customer=mandate.principal,
                    mandate=body,
                )
            )
        reasons = mandate_refusals(
            mandate, config, _context(core, session, identity, mandate.principal), now()
        )
        journal(
            session,
            _scope(identity, config, mandate.principal, mandate.mandateId),
            "agent.mandate",
            reasons[0] if reasons else "VERIFIED",
        )
    return {
        "mandateId": mandate.mandateId,
        "status": "REFUSED" if reasons else "VERIFIED",
        "reasons": reasons,
    }


def revoke_mandate(core: EnterpriseService, identity: Principal, mandate_id: str) -> dict[str, str]:
    """The principal (through the agent platform) revokes a mandate; rechecks then refuse."""
    _require_purpose(identity)
    with unit(core.db, identity.tenant) as session:
        row = session.get(AgentMandateRecord, (identity.tenant, mandate_id))
        if row is None:
            raise DomainError("MANDATE_NOT_FOUND", 404)
        customer = row.customer
    with unit(core.db, identity.tenant, customer) as session:
        config = core.config(session, identity.tenant, identity.region)
        row = session.get(AgentMandateRecord, (identity.tenant, mandate_id))
        if row is None:  # removed between the two units of work
            raise DomainError("MANDATE_NOT_FOUND", 404)
        row.mandate, row.updated = {**row.mandate, "verification": "revoked"}, now()
        journal(
            session,
            _scope(identity, config, customer, mandate_id),
            "agent.mandate",
            "MANDATE_REVOKED",
        )
    return {"mandateId": mandate_id, "status": "REVOKED"}


def _mandate(session: Session, tenant: str, mandate_id: str) -> AgentMandate:
    row = session.get(AgentMandateRecord, (tenant, mandate_id))
    if row is None:
        raise DomainError("MANDATE_NOT_FOUND", 404)
    return AgentMandate.model_validate(row.mandate)


def catalog(core: EnterpriseService, identity: Principal, mandate_id: str) -> dict[str, Any]:
    """Agent-legible catalog: structured, governed facts only (no generated claims)."""
    _require_purpose(identity)
    with unit(core.db, identity.tenant) as session:
        mandate = _mandate(session, identity.tenant, mandate_id)
    with unit(core.db, identity.tenant, mandate.principal) as session:
        config = core.config(session, identity.tenant, identity.region)
        context = _context(core, session, identity, mandate.principal)
        at = now()
        reasons = mandate_refusals(mandate, config, context, at, "browse")
        if reasons or context is None:
            return {
                "mandateId": mandate_id,
                "status": "REFUSED",
                "reasons": reasons,
                "products": [],
                "offers": [],
            }
        usage = core._offer_usage(session, identity.tenant, mandate.principal, config)
        products = [p for p in context.products if p.entitled]
        view = AgentRequestView(
            mandate=mandate,
            request=AgentPurchaseRequest(
                requestId="catalog",
                mandateId=mandate_id,
                lines=[{"productRef": p.productRef, "quantity": 1} for p in products[:20]]
                or [{"productRef": "none", "quantity": 1}],
            ),
        )
        offer = (
            None if context.severeCase else agent_offer(view, context, config, products, usage, at)
        )
    return {
        "mandateId": mandate_id,
        "status": "VERIFIED",
        "reasons": [],
        "observedAt": context.observedAt.isoformat(),
        "currency": products[0].currency if products else None,
        "products": [product_facts(p, at, config) for p in products],
        # Approved offers this mandate qualifies for, with the approved wording verbatim.
        "offers": [{"offerId": offer.id, "text": offer.text}] if offer else [],
    }


def submit_request(
    core: EnterpriseService, identity: Principal, request: AgentPurchaseRequest
) -> dict[str, Any]:
    """Verify the mandate deterministically; a verified request becomes a governed workflow."""
    _require_purpose(identity)
    with unit(core.db, identity.tenant) as session:
        mandate = _mandate(session, identity.tenant, request.mandateId)
        existing = session.get(AgentRequestRecord, (identity.tenant, request.requestId))
        if existing:
            if existing.request != request.model_dump(mode="json"):
                raise DomainError("AGENT_REQUEST_CONFLICT")
            return {
                "requestId": existing.id,
                "status": existing.status,
                "reasons": existing.reasons,
                "workflowId": existing.workflow,
                "duplicate": True,
            }
    with unit(core.db, identity.tenant, mandate.principal) as session:
        config = core.config(session, identity.tenant, identity.region)
        context = _context(core, session, identity, mandate.principal)
        at = now()
        amount = None
        if context is not None:
            lines, _, _ = price_lines(request, context)
            amount = sum((line.lineTotal for line in lines), start=type(mandate.maxAmount)(0))
        reasons = mandate_refusals(mandate, config, context, at, request.intent, amount)
        status = "REFUSED" if reasons else "VERIFIED"
        session.add(
            AgentRequestRecord(
                tenant=identity.tenant,
                id=request.requestId,
                mandate=request.mandateId,
                customer=mandate.principal,
                agent=mandate.agentId,
                platform=mandate.agentPlatform,
                request=request.model_dump(mode="json"),
                status=status,
                reasons=reasons,
            )
        )
        journal(
            session,
            _scope(identity, config, mandate.principal, request.requestId),
            "agent.request",
            reasons[0] if reasons else "VERIFIED",
        )
    if reasons:
        # Refused requests never reach planning or any adapter; the reason is recorded.
        return {
            "requestId": request.requestId,
            "status": status,
            "reasons": reasons,
            "workflowId": None,
        }
    event = SignalEvent(
        eventId=uuid5(NAMESPACE_URL, f"growth-os:agent:{identity.tenant}:{request.requestId}"),
        tenantId=identity.tenant,
        region=identity.region,
        aggregateId=request.requestId,
        customerRef=mandate.principal,
        signal="agent_purchase_request",
        occurredAt=at,
        correlationId=uuid5(
            NAMESPACE_URL, f"growth-os:agent-corr:{identity.tenant}:{request.requestId}"
        ),
        source=AGENT_SOURCE,
    )
    result = core.ingest(identity, event)
    with unit(core.db, identity.tenant, mandate.principal) as session:
        row = session.get(AgentRequestRecord, (identity.tenant, request.requestId))
        if row is None:  # removed between the two units of work
            raise DomainError("AGENT_REQUEST_NOT_FOUND", 404)
        row.workflow = result["workflowId"]
    return {
        "requestId": request.requestId,
        "status": status,
        "reasons": [],
        "workflowId": result["workflowId"],
    }


def requests(
    core: EnterpriseService, identity: Principal, limit: int = 200
) -> list[dict[str, Any]]:
    """Agent channel view for the console: mandate verdict, quote, checkout and approvals."""
    _require_purpose(identity)
    with unit(core.db, identity.tenant) as session:
        core.config(session, identity.tenant, identity.region)
        rows = [
            SimpleNamespace(**{c: getattr(r, c) for c in COLUMNS})
            for r in session.scalars(
                select(AgentRequestRecord)
                .where(AgentRequestRecord.tenant == identity.tenant)
                .order_by(AgentRequestRecord.created.desc())
                .limit(limit)
            )
        ]
        mandates = {
            m.id: m.mandate
            for m in session.scalars(
                select(AgentMandateRecord).where(
                    AgentMandateRecord.tenant == identity.tenant,
                    AgentMandateRecord.id.in_({r.mandate for r in rows}),
                )
            )
        }
    out = []
    for r in rows:
        view = core.get(identity, r.workflow) if r.workflow else None
        actions = {a["tool"]: a for a in (view or {}).get("actions", [])}
        quote = next(
            (
                c.get("quote")
                for c in ((view or {}).get("decision") or {}).get("candidates", [])
                if c.get("quote")
            ),
            None,
        )
        m = mandates.get(r.mandate, {})
        out.append(
            {
                "requestId": r.id,
                "customerRef": r.customer,
                "agentId": r.agent,
                "agentPlatform": r.platform,
                "mandate": {
                    k: m.get(k)
                    for k in (
                        "mandateId",
                        "scope",
                        "maxAmount",
                        "currency",
                        "expiresAt",
                        "offersAllowed",
                        "verification",
                    )
                },
                "intent": r.request.get("intent"),
                "lines": r.request.get("lines"),
                "deliverBy": r.request.get("deliverBy"),
                "status": r.status,
                "reasons": r.reasons,
                "createdAt": r.created.isoformat(),
                "workflowId": r.workflow,
                "workflowState": (view or {}).get("state"),
                "quote": quote,
                "quoteAction": actions.get("issue_agent_quote"),
                "checkoutAction": actions.get("create_agent_checkout"),
                "sellerTask": actions.get("create_seller_task"),
                "serviceTask": actions.get("create_service_recovery_task"),
            }
        )
    return out


def request_status(
    core: EnterpriseService, identity: Principal, request_id: str, mandate_id: str
) -> dict[str, Any]:
    """One request as its agent may see it (ADR-016): verdict, governed quote and checkout.

    The caller must name the request's mandate; a mismatch reads as not found, so request IDs
    cannot be probed across mandates. Seller and service tasks are internal and never shown.
    """
    _require_purpose(identity)
    with unit(core.db, identity.tenant) as session:
        row = session.get(AgentRequestRecord, (identity.tenant, request_id))
        if row is None or row.mandate != mandate_id:
            raise DomainError("AGENT_REQUEST_NOT_FOUND", 404)
        status, reasons, workflow = row.status, list(row.reasons), row.workflow
        intent = row.request.get("intent")
    view = core.get(identity, workflow) if workflow else None
    actions = {a["tool"]: a for a in (view or {}).get("actions", [])}
    quote = next(
        (
            c.get("quote")
            for c in ((view or {}).get("decision") or {}).get("candidates", [])
            if c.get("quote")
        ),
        None,
    )
    checkout = actions.get("create_agent_checkout")
    return {
        "requestId": request_id,
        "mandateId": mandate_id,
        "intent": intent,
        "status": status,
        "reasons": reasons,
        "workflowState": (view or {}).get("state"),
        "quote": quote,
        "checkout": (
            {
                "state": checkout["state"],
                "reasonCode": checkout["reasonCode"],
                "receiptRef": checkout["externalRef"],
            }
            if checkout
            else None
        ),
        "awaitingHumanApproval": bool(checkout and checkout["state"] == "AWAITING_APPROVAL"),
    }
