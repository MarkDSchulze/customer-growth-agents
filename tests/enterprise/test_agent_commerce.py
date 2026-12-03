"""Agentic commerce (ADR-015): verified mandates, governed facts, sealed quotes, checkout."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growth.connectors.agent_protocols import from_acp, from_ucp
from growth.db import VendorFault, now
from growth.engine import DomainError
from growth.enterprise import agent_channel
from growth.enterprise.agent_commerce import mandate_refusals
from growth.enterprise.contracts import (
    DEFAULT_PURPOSES,
    AgentMandate,
    AgentPurchaseRequest,
    Offer,
    Product,
    TenantConfig,
)
from growth.enterprise.models import VendorRecord, Workflow
from growth.enterprise.storage import unit
from tests.enterprise.conftest import context, identity

BIKE = Product(
    productRef="sku-ridgeline-ebike",
    name="Ridgeline E-Mountain Bike",
    inStock=True,
    marginRate="0.27",
    price="3899.00",
    stockQuantity=6,
    deliveryDays=4,
).model_dump()
TENT = Product(
    productRef="sku-basecamp-tent-4p",
    name="Basecamp Tent 4P",
    inStock=True,
    marginRate="0.31",
    price="549.00",
    stockQuantity=64,
    deliveryDays=3,
).model_dump()
RIDE5 = Offer(
    id="RIDE5",
    name="5% off for returning customers",
    text="Returning customers save 5% on this order.",
    costRate=Decimal("0.05"),
    minMarginRate=Decimal("0.20"),
    journeys=["agent-commerce"],
    maxGrants=50,
    holdoutFraction=0,
)


def config(policy="agent-v1", **values):
    return TenantConfig.model_validate(
        {
            "tenantId": "tenant-demo",
            "region": "us-east-1",
            "brand": "summit-and-pine",
            "holdoutFraction": 0,
            "simulationEnabled": True,
            "policyVersion": policy,
            "allowedPurposes": [*DEFAULT_PURPOSES, "agent_commerce"],
            "agentCommerceEnabled": True,
            "agentPlatforms": ["ucp", "acp", "a2a", "mcp", "direct"],
            "agentIds": ["agent-shopper", "agent-procurement"],
            "offers": [RIDE5],
            **values,
        }
    )


def mandate(**values):
    return AgentMandate.model_validate(
        {
            "mandateId": "mandate-1",
            "agentId": "agent-shopper",
            "agentPlatform": "ucp",
            "principal": "cust-enterprise",
            "scope": "purchase",
            "maxAmount": "5000.00",
            "currency": "USD",
            "allowedMerchants": ["summit-and-pine"],
            "expiresAt": now() + timedelta(days=7),
            "offersAllowed": False,
            "verification": "verified",
            **values,
        }
    )


def request(sku="sku-ridgeline-ebike", quantity=1, **values):
    return AgentPurchaseRequest.model_validate(
        {
            "requestId": values.pop("requestId", "req-1"),
            "mandateId": values.pop("mandateId", "mandate-1"),
            "lines": [{"productRef": sku, "quantity": quantity}],
            **values,
        }
    )


@pytest.fixture
def shop(enterprise):
    enterprise.provision(config())
    enterprise.fixture(identity(), context(products=[BIKE, TENT]))
    return enterprise


def submit(core, m=None, r=None, run=True):
    agent_channel.register_mandate(core, identity(), m or mandate())
    result = agent_channel.submit_request(core, identity(), r or request())
    if result["workflowId"] and run:
        core.plan("tenant-demo", result["workflowId"])
        return result, core.execute("tenant-demo", result["workflowId"])
    return result, None


def action(view, tool):
    return next((a for a in view["actions"] if a["tool"] == tool), None)


def quote_of(view, tool="create_agent_checkout"):
    return next(c["quote"] for c in view["decision"]["candidates"] if c["tool"] == tool)


@pytest.mark.parametrize(
    ("change", "need", "amount", "reason"),
    [
        ({"agentId": "agent-stranger"}, "browse", None, "AGENT_UNKNOWN"),
        ({"agentPlatform": "a2a"}, "browse", None, "AGENT_PLATFORM_NOT_ALLOWED"),
        ({"verification": "unverified"}, "browse", None, "AGENT_UNVERIFIED"),
        ({"verification": "revoked"}, "browse", None, "MANDATE_REVOKED"),
        ({"expiresAt": now() - timedelta(minutes=1)}, "browse", None, "MANDATE_EXPIRED"),
        ({"scope": "quote"}, "purchase", None, "MANDATE_SCOPE_INSUFFICIENT"),
        ({"maxAmount": "100.00"}, "purchase", Decimal("3899"), "MANDATE_AMOUNT_EXCEEDED"),
        ({"principal": "someone-else"}, "browse", None, "MANDATE_PRINCIPAL_MISMATCH"),
        ({"allowedMerchants": ["other-store"]}, "browse", None, "MANDATE_MERCHANT_NOT_ALLOWED"),
    ],
)
def test_every_mandate_refusal_reason(change, need, amount, reason):
    tenant = config(agentPlatforms=["ucp", "acp"])
    assert reason in mandate_refusals(mandate(**change), tenant, context(), now(), need, amount)
    assert mandate_refusals(mandate(), tenant, context(), now(), "purchase", Decimal(3899)) == []


def test_disabled_tenant_and_unknown_identity_refuse():
    off = config().model_copy(update={"agentCommerceEnabled": False})
    assert "AGENT_COMMERCE_DISABLED" in mandate_refusals(mandate(), off, context(), now())
    unknown = context(identityKnown=False)
    assert "MANDATE_PRINCIPAL_MISMATCH" in mandate_refusals(mandate(), config(), unknown, now())


def test_refused_request_never_creates_a_workflow(shop):
    result, _ = submit(shop, mandate(verification="unverified"))
    assert result == {
        "requestId": "req-1",
        "status": "REFUSED",
        "reasons": ["AGENT_UNVERIFIED"],
        "workflowId": None,
    }
    with unit(shop.db, "tenant-demo") as session:
        assert session.scalar(select(func.count()).select_from(Workflow)) == 0
    over, _ = submit(
        shop,
        mandate(mandateId="m-2", maxAmount="100.00"),
        request(mandateId="m-2", requestId="r-2"),
    )
    assert over["reasons"] == ["MANDATE_AMOUNT_EXCEEDED"]


def test_catalog_returns_only_governed_facts(shop):
    agent_channel.register_mandate(shop, identity(), mandate(offersAllowed=True))
    view = agent_channel.catalog(shop, identity(), "mandate-1")
    assert view["status"] == "VERIFIED"
    bike = next(p for p in view["products"] if p["productRef"] == "sku-ridgeline-ebike")
    assert set(bike) == {
        "productRef",
        "name",
        "price",
        "currency",
        "inStock",
        "stockQuantity",
        "deliveryPromise",
        "returnPolicy",
    }
    assert bike["price"] == "3899.00" and bike["stockQuantity"] == 6
    assert view["offers"] == [{"offerId": "RIDE5", "text": RIDE5.text}]
    agent_channel.register_mandate(
        shop, identity(), mandate(mandateId="m-x", verification="unverified")
    )
    refused = agent_channel.catalog(shop, identity(), "m-x")
    assert refused["status"] == "REFUSED" and refused["products"] == []


def test_checkout_executes_with_receipt_and_is_idempotent(shop):
    result, view = submit(shop)
    assert result["status"] == "VERIFIED"
    assert action(view, "issue_agent_quote")["state"] == "ACCEPTED"
    checkout = action(view, "create_agent_checkout")
    assert checkout["state"] == "ACCEPTED" and checkout["externalRef"].startswith("synthetic-")
    quote = quote_of(view)
    assert quote["total"] == "3899.00" and quote["offerId"] is None
    again = agent_channel.submit_request(shop, identity(), request())
    assert again["duplicate"] and again["workflowId"] == result["workflowId"]
    shop.execute("tenant-demo", result["workflowId"])
    with Session(shop.vendor_db) as session:
        assert session.scalar(select(func.count()).select_from(VendorRecord)) == 2
    with pytest.raises(DomainError, match="AGENT_REQUEST_CONFLICT"):
        agent_channel.submit_request(shop, identity(), request(quantity=2))


def test_ambiguous_checkout_reconciles_without_duplicate_receipt(shop):
    with Session(shop.vendor_db) as session, session.begin():
        session.add(VendorFault(tenant="tenant-demo", mode="timeout_after_accept"))
    result, view = submit(shop)
    assert action(view, "create_agent_checkout")["state"] == "RECONCILING"
    with Session(shop.vendor_db) as session, session.begin():
        session.delete(session.get(VendorFault, "tenant-demo"))
    after = shop.execute("tenant-demo", result["workflowId"])
    assert action(after, "create_agent_checkout")["state"] == "ACCEPTED"
    with Session(shop.vendor_db) as session:
        assert session.scalar(select(func.count()).select_from(VendorRecord)) == 2


def test_offer_verbatim_only_when_mandate_allows(shop):
    _, view = submit(shop, mandate(offersAllowed=True))
    quote = quote_of(view)
    assert quote["offerId"] == "RIDE5" and quote["offerText"] == RIDE5.text
    assert quote["discount"] == "194.95" and quote["total"] == "3704.05"
    assert (
        "APPROVED_OFFER_INCLUDED"
        in next(c for c in view["decision"]["candidates"] if c["tool"] == "create_agent_checkout")[
            "rationale"
        ]
    )


def test_large_order_creates_seller_task_and_waits_for_approval(shop):
    m = mandate(agentId="agent-procurement", maxAmount="30000.00")
    result, view = submit(shop, m, request("sku-basecamp-tent-4p", 40))
    assert view["state"] == "APPROVAL_PENDING"
    assert action(view, "create_agent_checkout")["state"] == "AWAITING_APPROVAL"
    assert action(view, "create_seller_task")["state"] == "ACCEPTED"
    assert quote_of(view)["total"] == "21960.00"
    shop.approve(identity(), result["workflowId"], "approved", view["planHash"])
    after = shop.execute("tenant-demo", result["workflowId"])
    assert action(after, "create_agent_checkout")["state"] == "ACCEPTED"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"products": [{**BIKE, "stockQuantity": 0, "inStock": False}, TENT]}, "OUT_OF_STOCK"),
        ({"products": [{**BIKE, "price": "3999.00"}, TENT]}, "QUOTE_PRICE_CHANGED"),
    ],
)
def test_execution_recheck_when_stock_or_price_changes(shop, change, reason):
    result, _ = submit(shop, run=False)
    shop.plan("tenant-demo", result["workflowId"])
    shop.fixture(identity(), context(**change))
    view = shop.execute("tenant-demo", result["workflowId"])
    checkout = action(view, "create_agent_checkout")
    assert checkout["state"] == "SUPPRESSED" and checkout["reasonCode"] in (
        reason,
        "CANDIDATE_CHANGED",
        "OUT_OF_STOCK",
        "PRICE_NOT_CURRENT",
    )


def test_revoked_mandate_and_expired_quote_block_checkout(shop):
    result, _ = submit(shop, run=False)
    shop.plan("tenant-demo", result["workflowId"])
    agent_channel.revoke_mandate(shop, identity(), "mandate-1")
    view = shop.execute("tenant-demo", result["workflowId"])
    assert action(view, "create_agent_checkout")["reasonCode"] == "MANDATE_REVOKED"
    second, _ = submit(
        shop, mandate(mandateId="m-2"), request(mandateId="m-2", requestId="r-2"), run=False
    )
    shop.plan("tenant-demo", second["workflowId"])
    with unit(shop.db, "tenant-demo", exclusive=True) as session:
        w = session.get(Workflow, ("tenant-demo", second["workflowId"]))
        decision = dict(w.decision)
        decision["candidates"] = [
            {**c, "quote": {**c["quote"], "validUntil": (now() - timedelta(minutes=1)).isoformat()}}
            if c.get("quote")
            else c
            for c in decision["candidates"]
        ]
        w.decision = decision
    view = shop.execute("tenant-demo", second["workflowId"])
    assert action(view, "create_agent_checkout")["reasonCode"] == "QUOTE_EXPIRED"


def test_critical_case_allows_purchase_without_offer_and_alerts_service(shop):
    shop.fixture(identity(), context(products=[BIKE], severeCase=True))
    _, view = submit(shop, mandate(offersAllowed=True))
    assert action(view, "create_agent_checkout")["state"] == "ACCEPTED"
    assert quote_of(view)["offerId"] is None
    assert action(view, "create_service_recovery_task")["state"] == "ACCEPTED"


def test_critical_case_hold_policy_holds_the_purchase(shop):
    shop.provision(config("agent-hold", agentCriticalCasePolicy="hold"))
    shop.fixture(identity(), context(products=[BIKE], severeCase=True))
    _, view = submit(shop)
    checkout = action(view, "create_agent_checkout")
    assert checkout["state"] == "SUPPRESSED"
    assert checkout["reasonCode"] == "AGENT_PURCHASE_HELD_FOR_SERVICE"


def test_case_opening_after_quote_removes_offer_eligibility(shop):
    result, _ = submit(shop, mandate(offersAllowed=True), run=False)
    shop.plan("tenant-demo", result["workflowId"])
    shop.fixture(identity(), context(products=[BIKE, TENT], severeCase=True))
    view = shop.execute("tenant-demo", result["workflowId"])
    assert action(view, "create_agent_checkout")["state"] == "SUPPRESSED"


def test_protocol_adapters_map_to_the_neutral_contract():
    expires = (now() + timedelta(days=1)).isoformat()
    m, r = from_ucp(
        {
            "request_id": "ucp-1",
            "agent": {"id": "agent-shopper"},
            "mandate": {
                "id": "m-ucp",
                "on_behalf_of": "cust-enterprise",
                "intent": "checkout",
                "limit": {"amount_minor": 500000, "currency": "USD"},
                "merchants": ["summit-and-pine"],
                "expires_at": expires,
                "accept_promotions": True,
            },
            "cart": {"items": [{"sku": "sku-ridgeline-ebike", "quantity": 1}]},
        },
        verified=True,
    )
    assert (m.agentPlatform, m.scope, m.maxAmount, m.offersAllowed) == (
        "ucp",
        "purchase",
        Decimal("5000.00"),
        True,
    )
    assert r.lines[0].productRef == "sku-ridgeline-ebike" and r.intent == "purchase"
    a, q = from_acp(
        {
            "id": "acp-1",
            "agent_id": "agent-shopper",
            "mode": "quote",
            "buyer": {"customer_ref": "cust-enterprise"},
            "items": [{"id": "sku-basecamp-tent-4p", "quantity": 2}],
            "payment": {
                "delegated": {
                    "allowance_id": "m-acp",
                    "max_amount": 120000,
                    "currency": "USD",
                    "merchant_id": "summit-and-pine",
                    "expires_at": expires,
                }
            },
        },
        verified=False,
    )
    assert (a.agentPlatform, a.scope, a.verification, q.intent) == (
        "acp",
        "quote",
        "unverified",
        "quote",
    )


def test_tenant_isolation(shop):
    agent_channel.register_mandate(shop, identity(), mandate())
    other = identity(tenant="tenant-other")
    shop.provision(TenantConfig(tenantId="tenant-other", region="us-east-1"))
    with pytest.raises(DomainError, match="MANDATE_NOT_FOUND"):
        agent_channel.catalog(shop, other, "mandate-1")
    assert agent_channel.requests(shop, other) == []


def test_measurement_reports_the_agent_funnel(shop):
    from growth.enterprise.measurement import report

    submit(shop)
    submit(
        shop,
        mandate(mandateId="m-2", verification="unverified"),
        request(mandateId="m-2", requestId="r-2"),
    )
    funnel = report(shop, identity())["agentChannel"]
    assert funnel["requests"] == 2 and funnel["verified"] == 1
    assert funnel["refusedByReason"] == {"AGENT_UNVERIFIED": 1}
    assert funnel["checkoutsCompleted"] == 1 and funnel["evidenceLevel"] == "not_randomized"


def test_durable_worker_trusts_only_verified_agent_gateway_events(shop):
    from uuid import uuid4

    from growth.enterprise.contracts import SignalEvent
    from growth.enterprise.worker import trusted_agent_event

    result, _ = submit(shop, run=False)

    def event(**values):
        return SignalEvent.model_validate(
            {
                "eventId": uuid4(),
                "tenantId": "tenant-demo",
                "region": "us-east-1",
                "aggregateId": "req-1",
                "customerRef": "cust-enterprise",
                "signal": "agent_purchase_request",
                "occurredAt": now(),
                "correlationId": uuid4(),
                "source": "agent-gateway",
                **values,
            }
        )

    assert result["workflowId"] and trusted_agent_event(shop, event(), "us-east-1")
    assert not trusted_agent_event(shop, event(aggregateId="forged"), "us-east-1")
    assert not trusted_agent_event(shop, event(customerRef="someone-else"), "us-east-1")
    assert not trusted_agent_event(shop, event(source="console-enterprise-demo"), "us-east-1")
    refused, _ = submit(
        shop,
        mandate(mandateId="m-9", verification="unverified"),
        request(mandateId="m-9", requestId="r-9"),
    )
    assert not trusted_agent_event(shop, event(aggregateId="r-9"), "us-east-1")
