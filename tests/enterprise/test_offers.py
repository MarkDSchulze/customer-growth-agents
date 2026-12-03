"""Approved offers (ADR-014): business-defined, rule-gated, AI-chosen, measured."""

from datetime import timedelta
from decimal import Decimal

import pytest

from growth.db import now
from growth.enterprise.contracts import Offer, Product, TenantConfig
from growth.enterprise.measurement import report
from growth.enterprise.messaging import compose, recheck
from growth.enterprise.offers import OfferUsage, blockers, eligible
from growth.enterprise.offers import recheck as recheck_offer
from tests.enterprise.conftest import context, identity, signal

TENT = Product(
    productRef="sku-basecamp-tent-4p", name="Basecamp Tent 4P", inStock=True, marginRate="0.31"
).model_dump()
EBIKE = Product(
    productRef="sku-ridgeline-ebike",
    name="Ridgeline E-Mountain Bike",
    inStock=True,
    marginRate="0.27",
).model_dump()
OFFER = Offer(
    id="TRAIL10",
    name="10% off a saved cart",
    text="Take 10% off your cart with code TRAIL10 at checkout.",
    costRate=Decimal("0.10"),
    minMarginRate=Decimal("0.20"),
    journeys=["cart-recovery-v1"],
    audiences=["hesitant"],
    maxGrants=2,
    holdoutFraction=0,
)


def hesitant(**values):
    return context(**{"engagement": 40, "products": [TENT], **values})


@pytest.mark.parametrize(
    ("ctx", "offer", "usage", "reason"),
    [
        (lambda: hesitant(products=[EBIKE]), OFFER, None, "OFFER_MARGIN_FLOOR"),
        (
            lambda: hesitant(products=[{**TENT, "marginRate": None}]),
            OFFER,
            None,
            "OFFER_MARGIN_FLOOR",
        ),
        (lambda: context(engagement=80, products=[TENT]), OFFER, None, "OFFER_AUDIENCE"),
        (lambda: hesitant(severeCase=True), OFFER, None, "OFFER_SERVICE_CASE_OPEN"),
        (lambda: hesitant(ordered=True), OFFER, None, "OFFER_ALREADY_ORDERED"),
        (lambda: hesitant(emailConsent=False), OFFER, None, "OFFER_NO_CONSENT"),
        (
            hesitant,
            OFFER.model_copy(update={"validUntil": now() - timedelta(days=1)}),
            None,
            "OFFER_EXPIRED",
        ),
        (
            hesitant,
            OFFER.model_copy(update={"validFrom": now() + timedelta(days=1)}),
            None,
            "OFFER_NOT_STARTED",
        ),
        (hesitant, OFFER, OfferUsage(grants={"TRAIL10": 2}), "OFFER_BUDGET_EXHAUSTED"),
        (
            hesitant,
            OFFER,
            OfferUsage(last_offer_at=now() - timedelta(days=3)),
            "OFFER_FREQUENCY",
        ),
    ],
)
def test_deterministic_offer_rules(ctx, offer, usage, reason):
    assert reason in blockers(offer, ctx(), now(), usage)


def test_eligible_customer_and_journey_scope():
    config = TenantConfig(tenantId="tenant-demo", region="us-east-1", offers=[OFFER])
    assert eligible("cart-recovery-v1", hesitant(), config, OfferUsage(), now()) == [OFFER]
    assert eligible("service-retention-v1", hesitant(), config, OfferUsage(), now()) == []


def test_baseline_offers_only_to_hesitant_customers_with_verbatim_wording():
    message = compose("cart-recovery-v1", hesitant(), None, [OFFER])
    assert message.offerId == "TRAIL10" and message.offerArm == "offer"
    assert OFFER.text in message.body
    assert "OFFER_ELIGIBILITY" in message.checks
    engaged = compose("cart-recovery-v1", context(engagement=80, products=[TENT]), None, [OFFER])
    assert engaged.offerId is None and OFFER.text not in engaged.body


def test_holdout_gets_same_message_without_the_offer():
    message = compose("cart-recovery-v1", hesitant(), None, [OFFER], lambda o: "holdout")
    assert message.offerConsidered == "TRAIL10" and message.offerArm == "holdout"
    assert message.offerId is None and OFFER.text not in message.body
    plain = compose("cart-recovery-v1", hesitant(), None)
    assert message.slots == plain.slots


class Model:
    def __init__(self, offer, opening="Your cart is right where you left it."):
        self.offer, self.opening = offer, opening

    def personalize(self, template_id, brief):
        self.brief = brief
        return {"opening": self.opening, "offer": self.offer}, "test-model"


def test_model_may_choose_only_an_eligible_offer_and_never_write_terms():
    chooser = Model("TRAIL10")
    assert compose("cart-recovery-v1", hesitant(), chooser, [OFFER]).offerId == "TRAIL10"
    assert chooser.brief["approvedOffers"] == [{"id": "TRAIL10", "wording": OFFER.text}]
    invented = compose("cart-recovery-v1", hesitant(), Model("HALFPRICE"), [OFFER])
    assert invented.offerId is None and "offer:NOT_ELIGIBLE" in invented.rejected
    terms = compose("cart-recovery-v1", hesitant(), Model("", "Get 50% off today."), [OFFER])
    assert "opening:PRICE_OR_DISCOUNT" in terms.rejected and "50%" not in terms.body
    declined = compose("cart-recovery-v1", hesitant(), Model(""), [OFFER])
    assert declined.offerId is None and declined.offerConsidered is None


def test_offer_is_sealed_and_rechecked_before_sending():
    config = TenantConfig(tenantId="tenant-demo", region="us-east-1", offers=[OFFER])
    message = compose("cart-recovery-v1", hesitant(), None, [OFFER]).model_dump()
    assert recheck(message, hesitant()) == []
    assert recheck({**message, "offerText": "Take 50% off."}, hesitant()) == ["MESSAGE_ALTERED"]
    assert recheck_offer(message, hesitant(), config, now()) == []
    changed = config.model_copy(update={"offers": [OFFER.model_copy(update={"text": "New."})]})
    assert recheck_offer(message, hesitant(), changed, now()) == ["OFFER_CHANGED"]
    assert "OFFER_ALREADY_ORDERED" in recheck_offer(message, hesitant(ordered=True), config, now())


def provision(core, policy, **offer):
    core.provision(
        TenantConfig(
            tenantId="tenant-demo",
            region="us-east-1",
            holdoutFraction=0,
            simulationEnabled=True,
            policyVersion=policy,
            offers=[OFFER.model_copy(update=offer)],
        )
    )


def cart(core, customer):
    core.fixture(identity(), hesitant(customerRef=customer))
    wid = core.ingest(identity(), signal("cart_abandoned", customer=customer))["workflowId"]
    core.plan("tenant-demo", wid)
    return wid


def journey(view):
    return next(a for a in view["actions"] if a["tool"] == "trigger_approved_journey")


def test_offer_is_sent_budgeted_and_measured(enterprise):
    provision(enterprise, "offers-v1")
    views = [enterprise.execute("tenant-demo", cart(enterprise, f"cust-{i}")) for i in range(3)]
    messages = [
        next(c for c in v["decision"]["candidates"] if c["tool"] == "trigger_approved_journey")[
            "message"
        ]
        for v in views
    ]
    # Budget of two grants: the third customer gets the same journey without an offer.
    assert [m["offerId"] for m in messages] == ["TRAIL10", "TRAIL10", None]
    assert all(journey(v)["state"] == "ACCEPTED" for v in views)
    experiments = {e["experimentId"]: e for e in report(enterprise, identity())["experiments"]}
    offer = experiments["cart_recovery:offer-TRAIL10"]
    assert offer["experimentType"] == "offer" and offer["cohorts"]["treatment"]["n"] == 2


def test_costly_offers_wait_for_a_person(enterprise):
    provision(enterprise, "offers-v2", costRate=Decimal("0.15"), minMarginRate=Decimal("0.10"))
    wid = cart(enterprise, "cust-approval")
    view = enterprise.execute("tenant-demo", wid)
    assert journey(view)["state"] == "AWAITING_APPROVAL"
    enterprise.approve(identity(), wid, "approved", view["planHash"])
    assert journey(enterprise.execute("tenant-demo", wid))["state"] == "ACCEPTED"


def test_offer_ineligible_at_send_time_is_suppressed(enterprise):
    provision(enterprise, "offers-v3")
    wid = cart(enterprise, "cust-late")
    enterprise.fixture(identity(), hesitant(customerRef="cust-late", products=[EBIKE]))
    action = journey(enterprise.execute("tenant-demo", wid))
    assert action["state"] == "SUPPRESSED"
    assert action["reasonCode"] in {"OFFER_MARGIN_FLOOR", "MESSAGE_POLICY:PRODUCT_NOT_ELIGIBLE"}
