"""Governed message personalization inside approved templates (ADR-012)."""

import pytest
from sqlalchemy.orm import Session

from growth.adapters import PermanentVendorError
from growth.enterprise.contracts import Product, TenantConfig
from growth.enterprise.execution import validate_parameters
from growth.enterprise.messaging import TEMPLATES, check_slot, compose, product_name, recheck
from growth.enterprise.models import VendorRecord, Workflow
from growth.enterprise.storage import digest, unit
from tests.enterprise.conftest import context, identity, signal

TENT = Product(productRef="sku-basecamp-tent-4p", inStock=True).model_dump()


class FakeModel:
    def __init__(self, slots=None, fail=False):
        self.slots, self.fail, self.briefs = slots or {}, fail, []

    def personalize(self, template_id, brief):
        self.briefs.append(brief)
        if self.fail:
            raise TimeoutError("model unavailable")
        return dict(self.slots), "test-model"


def slot(template="cart-recovery-v1", name="opening"):
    return next(s for s in TEMPLATES[template].slots if s.name == name)


def test_product_names_are_customer_facing():
    assert product_name("sku-basecamp-tent-4p") == "Basecamp Tent 4P"


def test_baseline_copy_follows_customer_context():
    cart = compose("cart-recovery-v1", context(products=[TENT]), None)
    assert cart.source == "baseline" and not cart.rejected
    assert cart.subject == "Your Basecamp Tent 4P is still in stock"
    assert "Basecamp Tent 4P" in cart.body
    # Fixed template elements are always present and never written by AI reasoning.
    assert cart.body.startswith("Hi {{firstName}},")
    assert "Return to your cart: {{cartLink}}" in cart.body
    assert cart.body.endswith("Unsubscribe: {{unsubscribeLink}}")
    empty = compose("cart-recovery-v1", context(products=[]), None)
    assert empty.subject == "Your cart is saved" and "Tent" not in empty.body
    resolved = compose("service-retention-v1", context(serviceRecovered=True), None)
    assert "resolved" in resolved.body
    unresolved = compose("service-retention-v1", context(serviceRecovered=False), None)
    assert "issue" not in unresolved.body and "resolved" not in unresolved.body
    assert cart.hash != empty.hash


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("Take 15% off your tent today.", "PRICE_OR_DISCOUNT"),
        ("Use coupon WELCOME for a discount.", "PRICE_OR_DISCOUNT"),
        ("Only $199 for a limited time.", "PRICE_OR_DISCOUNT"),
        ("Hurry, your cart expires soon.", "URGENCY_PRESSURE"),
        ("The best tent, guaranteed.", "UNSUPPORTED_CLAIM"),
        ("Visit https://example.test now.", "LINK_OR_CONTACT"),
        ("Call us on +1 555 010 0199.", "LINK_OR_CONTACT"),
        ("Your engagement score put you in our top segment.", "PROFILING_DISCLOSURE"),
        ("Our AI picked this for you.", "PROFILING_DISCLOSURE"),
        ("About case-1042 and sku-basecamp-tent-4p.", "INTERNAL_REFERENCE"),
        ("Hello {{email}}", "MARKUP_OR_UNKNOWN_FIELD"),
        ("<b>Back</b> in stock", "MARKUP_OR_UNKNOWN_FIELD"),
        ("Sorry about the issue with your order.", "SERVICE_CONTEXT"),
        ("COME BACK NOW!!", "TONE"),
        ("x" * 161, "LENGTH"),
        ("", "REQUIRED_SLOT_EMPTY"),
    ],
)
def test_content_policy_rejects_unsafe_copy(text, rule):
    assert rule in check_slot(text, slot(), context(serviceRecovered=False))


def test_only_eligible_products_may_be_named():
    ctx = context(
        products=[TENT, Product(productRef="sku-trail-stove", inStock=False).model_dump()]
    )
    product = slot(name="product")
    assert check_slot("The Basecamp Tent 4P you chose is ready.", product, ctx) == []
    assert "PRODUCT_NOT_ELIGIBLE" in check_slot("The Trail Stove is ready.", product, ctx)
    assert "PRODUCT_NOT_ELIGIBLE" in check_slot("A lantern would suit you.", product, ctx)


def test_model_copy_is_used_when_it_passes_policy():
    model = FakeModel(
        {
            "subject": "Your Basecamp Tent 4P is waiting",
            "opening": "Planning a weekend outdoors? Your cart is right where you left it.",
            "product": "The Basecamp Tent 4P you picked is in stock and ready to go.",
            "closing": "Questions about setup? Just reply and our team will help.",
        }
    )
    message = compose("cart-recovery-v1", context(products=[TENT]), model)
    assert message.source == "model:test-model"
    assert message.personalizedSlots == ["subject", "opening", "product", "closing"]
    assert not message.rejected
    assert "Planning a weekend outdoors?" in message.body
    # The model receives minimized facts only: no names, contact data or identifiers.
    brief = str(model.briefs[0])
    for leaked in ("cust-enterprise", "sku-", "customerRef", "@"):
        assert leaked not in brief


def test_unsafe_model_slots_fall_back_to_approved_default_copy():
    model = FakeModel(
        {
            "subject": "LAST CHANCE: 20% off",
            "opening": "Planning a weekend outdoors? Your cart is right where you left it.",
            "product": "",
            "closing": "Reply to talk to our team.",
        }
    )
    message = compose("cart-recovery-v1", context(products=[TENT]), model)
    assert message.slots["subject"] == slot(name="subject").default
    assert "subject:PRICE_OR_DISCOUNT" in message.rejected
    assert message.personalizedSlots == ["opening", "closing"]
    assert recheck(message.model_dump(), context(products=[TENT])) == []


def test_model_failure_is_recorded_and_baseline_copy_is_used():
    message = compose("cart-recovery-v1", context(products=[TENT]), FakeModel(fail=True))
    assert message.source == "baseline" and message.rejected == ["MODEL_UNAVAILABLE"]


def test_recheck_detects_alteration_and_changed_context():
    message = compose("service-retention-v1", context(serviceRecovered=True), None).model_dump()
    assert recheck(message, context(serviceRecovered=True)) == []
    # Copy that referred to a resolved issue is blocked if the case reopened before sending.
    assert "MESSAGE_POLICY:SERVICE_CONTEXT" in recheck(message, context(serviceRecovered=False))
    altered = {**message, "slots": {**message["slots"], "closing": "Take 50% off."}}
    assert recheck(altered, context(serviceRecovered=True)) == ["MESSAGE_ALTERED"]
    assert recheck({**message, "templateVersion": "old"}, context()) == ["MESSAGE_TEMPLATE_CHANGED"]


def test_journey_payload_allowlist_accepts_only_a_complete_sealed_message():
    validate_parameters("trigger_approved_journey", {"journeyId": "cart-recovery-v1"})
    sealed = {
        "journeyId": "cart-recovery-v1",
        "templateVersion": "message-templates-v1",
        "subject": "Your cart is saved",
        "body": "Hi {{firstName}},",
        "messageHash": "a" * 64,
    }
    validate_parameters("trigger_approved_journey", sealed)
    for bad in (
        {**sealed, "audience": "all"},
        {**sealed, "messageHash": "x"},
        {**sealed, "body": ""},
    ):
        with pytest.raises(PermanentVendorError):
            validate_parameters("trigger_approved_journey", bad)


def plan_cart(core):
    wid = core.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    return wid, core.plan("tenant-demo", wid)


def test_plan_stores_message_and_execution_sends_it(enterprise):
    enterprise.fixture(identity(), context(products=[TENT]))
    wid, decision = plan_cart(enterprise)
    journey = next(c for c in decision["candidates"] if c["tool"] == "trigger_approved_journey")
    message = journey["message"]
    assert message["templateId"] == "cart-recovery-v1" and "Basecamp Tent 4P" in message["body"]
    assert journey["parameters"] == {"journeyId": "cart-recovery-v1"}
    other = [c for c in decision["candidates"] if c["tool"] != "trigger_approved_journey"]
    assert all(c.get("message") is None for c in other)
    view = enterprise.execute("tenant-demo", wid)
    action = next(a for a in view["actions"] if a["tool"] == "trigger_approved_journey")
    assert action["state"] == "ACCEPTED"
    with Session(enterprise.vendor_db) as session:
        record = session.get(VendorRecord, ("tenant-demo", action["actionId"]))
    assert record.payload_hash == digest(
        {
            "journeyId": "cart-recovery-v1",
            "templateVersion": message["templateVersion"],
            "subject": message["subject"],
            "body": message["body"],
            "messageHash": message["hash"],
        }
    )


def test_suppressed_journeys_get_no_message(enterprise):
    enterprise.fixture(identity(), context(emailConsent=False))
    _, decision = plan_cart(enterprise)
    journey = next(c for c in decision["candidates"] if c["tool"] == "trigger_approved_journey")
    assert journey["disposition"] == "suppressed" and journey["message"] is None


def test_approval_binds_the_exact_message_and_tampering_is_blocked(enterprise):
    enterprise.provision(
        TenantConfig(
            tenantId="tenant-demo",
            region="us-east-1",
            holdoutFraction=0,
            simulationEnabled=True,
            policyVersion="message-approval-v1",
            requireApprovalTools=["trigger_approved_journey", "activate_approved_audience"],
        )
    )
    wid, _ = plan_cart(enterprise)
    view = enterprise.execute("tenant-demo", wid)
    enterprise.approve(identity(), wid, "approved", view["planHash"])
    with unit(enterprise.db, "tenant-demo", exclusive=True) as session:
        w = session.get(Workflow, ("tenant-demo", wid))
        decision = dict(w.decision)
        candidates = [dict(c) for c in decision["candidates"]]
        for c in candidates:
            if c["tool"] == "trigger_approved_journey":
                c["message"] = {**c["message"], "subject": "Take 30% off today"}
                c["message"]["slots"] = {**c["message"]["slots"], "subject": "Take 30% off today"}
        w.decision = {**decision, "candidates": candidates}
    view = enterprise.execute("tenant-demo", wid)
    action = next(a for a in view["actions"] if a["tool"] == "trigger_approved_journey")
    assert action["state"] == "SUPPRESSED"
    assert action["reasonCode"] == "MESSAGE_ALTERED"


def test_explanation_shows_the_message(enterprise):
    wid, _ = plan_cart(enterprise)
    explained = enterprise.execute("tenant-demo", wid)["explanation"]
    journey = next(a for a in explained["actions"] if a["message"])
    assert journey["message"]["templateId"] == "cart-recovery-v1"


def openai_gateway(content):
    import json

    import httpx
    from pydantic import SecretStr

    from growth.enterprise.model_gateway import OpenAICompatibleGateway

    seen = []

    def response(request):
        seen.append(request.content.decode())
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(content)}}]}
        )

    gateway = OpenAICompatibleGateway(
        "https://models.example/v1",
        "approved-model",
        SecretStr("synthetic-model-credential"),
        ["models.example"],
        httpx.Client(transport=httpx.MockTransport(response)),
    )
    return gateway, seen


def test_model_gateway_personalizes_through_policy():
    gateway, seen = openai_gateway(
        {
            "subject": "Your Basecamp Tent 4P is waiting",
            "opening": "Planning a weekend outdoors? Your cart is right where you left it.",
            "product": "The Basecamp Tent 4P you picked is in stock.",
            "closing": "Questions? Just reply and our team will help.",
        }
    )
    message = compose("cart-recovery-v1", context(products=[TENT]), gateway)
    assert message.source == "model:approved-model" and not message.rejected
    assert "cust-enterprise" not in seen[0] and "customerRef" not in seen[0]


def test_model_gateway_cannot_add_slots_or_actions():
    gateway, _ = openai_gateway({"subject": "Hi", "tool": "change_price", "audience": "everyone"})
    message = compose("cart-recovery-v1", context(products=[TENT]), gateway)
    assert message.rejected == ["MODEL_UNAVAILABLE"] and message.source == "baseline"
