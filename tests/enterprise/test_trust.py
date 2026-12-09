"""Customer trust in AI-assisted service (ADR-021): disclosure, a person on request,
data-use transparency and trust measures."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from growth.enterprise.contracts import Product
from growth.enterprise.economics import value
from growth.enterprise.measurement import journey, record_outcome, trust_measures
from growth.enterprise.messaging import DISCLOSURE, compose, recheck
from growth.enterprise.models import Action, Assignment, Outcome
from growth.enterprise.storage import unit
from growth.enterprise.trust import AGENT_NOTICE, data_use, request_person
from tests.enterprise.conftest import context, identity, signal
from tests.enterprise.test_messaging import TENT, FakeModel

SAFE = {
    "subject": "Your Basecamp Tent 4P is waiting",
    "opening": "Planning a weekend outdoors? Your cart is right where you left it.",
    "product": "The Basecamp Tent 4P you picked is in stock and ready to go.",
    "closing": "Questions about setup? Just reply and our team will help.",
}


def test_baseline_copy_is_disclosed_as_automated():
    message = compose("cart-recovery-v1", context(products=[TENT]), None)
    assert message.aiInvolvement == "automated"
    assert message.disclosure == DISCLOSURE["automated"] and message.disclosure in message.body
    assert "{{personLink}}" in message.body


def test_model_copy_is_disclosed_as_ai_assisted():
    message = compose("cart-recovery-v1", context(products=[TENT]), FakeModel(SAFE))
    assert message.source.startswith("model:") and message.aiInvolvement == "ai_assisted"
    assert DISCLOSURE["ai_assisted"] in message.body
    assert "AI_DISCLOSURE" in message.checks
    assert recheck(message.model_dump(), context(products=[TENT])) == []


@pytest.mark.parametrize(
    "text",
    [
        "This note was written by a real person on our team.",
        "Not a bot: just us, checking in on your cart.",
        "A human here, glad to help with your cart.",
        "We personally saved your cart for you.",
    ],
)
def test_a_model_slot_cannot_claim_authorship(text):
    message = compose(
        "cart-recovery-v1", context(products=[TENT]), FakeModel({**SAFE, "opening": text})
    )
    assert "opening:AUTHORSHIP_CLAIM" in message.rejected
    assert text not in message.body and message.aiInvolvement == "ai_assisted"


def test_missing_or_mismatched_disclosure_blocks_sending():
    message = compose("cart-recovery-v1", context(products=[TENT]), FakeModel(SAFE)).model_dump()
    stripped = {**message, "body": message["body"].replace(DISCLOSURE["ai_assisted"], "")}
    assert recheck(stripped, context(products=[TENT])) == ["MESSAGE_DISCLOSURE_MISSING"]
    relabelled = {
        **message,
        "aiInvolvement": "automated",
        "body": message["body"].replace(DISCLOSURE["ai_assisted"], DISCLOSURE["automated"]),
    }
    assert recheck(relabelled, context(products=[TENT])) == ["MESSAGE_DISCLOSURE_MISSING"]
    unlabelled = {**message, "aiInvolvement": None}
    assert recheck(unlabelled, context(products=[TENT])) == ["MESSAGE_DISCLOSURE_MISSING"]


def actions(enterprise, wid):
    return {a["tool"]: a for a in enterprise.get(identity(), wid)["actions"]}


def test_asking_for_a_person_creates_a_handoff_and_pauses_marketing(enterprise):
    result = request_person(enterprise, identity(), "cust-enterprise", "req-1")
    assert not result["duplicate"] and result["automatedContactSuppressedHours"] == 72
    enterprise.plan("tenant-demo", result["workflowId"])
    view = enterprise.execute("tenant-demo", result["workflowId"])
    task = next(a for a in view["actions"] if a["tool"] == "create_service_recovery_task")
    assert task["state"] == "ACCEPTED"
    assert task["parameters"] == {"taskType": "customer-requested-person"}
    candidate = next(c for c in view["decision"]["candidates"] if c["domain"] == "Service")
    assert "CUSTOMER_REQUESTED_PERSON" in candidate["rationale"]

    # Automated marketing is suppressed for this customer; service work is not.
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    journey = actions(enterprise, wid)["trigger_approved_journey"]
    assert journey["state"] == "SUPPRESSED"
    plan = enterprise.get(identity(), wid)["decision"]["candidates"]
    marketing = next(c for c in plan if c["tool"] == "trigger_approved_journey")
    assert "HUMAN_CONTACT_REQUESTED" in marketing["reasonCodes"]
    risk = enterprise.ingest(identity(), signal("service_risk"))["workflowId"]
    enterprise.plan("tenant-demo", risk)
    assert enterprise.execute("tenant-demo", risk)["actions"][0]["state"] == "ACCEPTED"

    # Other customers are unaffected.
    enterprise.fixture(identity(), context(customer="cust-other"))
    other = enterprise.ingest(identity(), signal("cart_abandoned", customer="cust-other"))
    enterprise.plan("tenant-demo", other["workflowId"])
    assert actions(enterprise, other["workflowId"])["trigger_approved_journey"]["state"] != (
        "SUPPRESSED"
    )


def test_person_request_is_idempotent_and_records_one_escalation(enterprise):
    first = request_person(enterprise, identity(), "cust-enterprise", "req-2")
    again = request_person(enterprise, identity(), "cust-enterprise", "req-2")
    assert again["duplicate"] and again["workflowId"] == first["workflowId"]
    with unit(enterprise.db, "tenant-demo") as session:
        kinds = [o.kind for o in session.scalars(select(Outcome))]
    assert kinds == ["escalation_requested"]
    # The request is part of the customer's journey for the purpose that handles it.
    seen = journey(enterprise, identity(), "cust-enterprise")
    assert [o["outcome"] for o in seen["outcomes"]] == ["escalation_requested"]
    marketing_only = journey(enterprise, identity(purposes=["cart_recovery"]), "cust-enterprise")
    assert marketing_only["outcomes"] == []


def test_suppression_expires_after_72_hours(enterprise):
    record_outcome(
        enterprise,
        identity(),
        _outcome("old-escalation", datetime.now(UTC) - timedelta(hours=73)),
    )
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    candidates = enterprise.get(identity(), wid)["decision"]["candidates"]
    journey = next(c for c in candidates if c["tool"] == "trigger_approved_journey")
    assert "HUMAN_CONTACT_REQUESTED" not in journey["reasonCodes"]


def _outcome(oid, at, kind="escalation_requested", customer="cust-enterprise"):
    from growth.enterprise.contracts import OutcomeEvent

    return OutcomeEvent(
        outcomeId=oid,
        tenantId="tenant-demo",
        region="us-east-1",
        customerRef=customer,
        outcome=kind,
        occurredAt=at,
        source="console-enterprise-demo",
    )


def test_data_use_lists_only_bundle_fields_in_plain_language(enterprise):
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    report = data_use(enterprise, identity(), "cust-enterprise")
    bundles = enterprise.get(identity(), wid)["decision"]["contextBundles"]
    bundle_fields = {f["name"] for b in bundles for f in b["fields"]}
    assert {f["field"] for f in report["fieldsUsed"]} == bundle_fields
    consent = next(f for f in report["fieldsUsed"] if f["field"] == "emailConsent")
    assert consent["plain"] == (
        "Your email consent, from consent and preferences, used on the basis of your consent."
    )
    assert consent["usedBy"] == ["Marketing"]
    assert report["decisions"][0]["decision"] == "Abandoned cart"
    text = str(report)
    for leaked in ("@", "firstName", "phone"):
        assert leaked not in text
    assert data_use(enterprise, identity(), "cust-unknown")["fieldsUsed"] == []


def test_trust_rates_and_harm_signal():
    at = datetime.now(UTC)
    start = at - timedelta(days=5)

    def people(arm, n):
        return [
            Assignment(tenant="t", experiment="e", customer=f"{arm}-{i}", arm=arm, created=start)
            for i in range(n)
        ]

    cohort = people("treatment", 200) + people("control", 200)

    def outcomes(treated, controlled, kind="complaint"):
        found = {}
        for arm, count in (("treatment", treated), ("control", controlled)):
            for i in range(count):
                found[f"{arm}-{i}"] = [
                    Outcome(customer=f"{arm}-{i}", kind=kind, occurred=start + timedelta(hours=2))
                ]
        return found

    harmful = trust_measures(cohort, outcomes(40, 4), at)
    assert harmful["kinds"]["complaint"]["treatment"]["rate"] == 0.2
    assert harmful["kinds"]["complaint"]["harmSignal"] and harmful["harmSignal"]
    similar = trust_measures(cohort, outcomes(6, 4), at)
    assert not similar["harmSignal"]
    late = {
        k: [Outcome(customer=k, kind="complaint", occurred=start + timedelta(hours=80))]
        for k in (p.customer for p in cohort[:100])
    }
    assert trust_measures(cohort, late, at)["kinds"]["complaint"]["treatment"]["customers"] == 0


def test_value_view_shows_trust_next_to_cost(enterprise):
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    enterprise.execute("tenant-demo", wid)
    request_person(enterprise, identity(), "cust-enterprise", "req-3")
    report = value(enterprise, identity())
    trust = report["trust"]
    assert trust["experiments"] and trust["harmSignals"] == 0
    cart = next(e for e in trust["experiments"] if e["purpose"] == "cart_recovery")
    escalations = cart["kinds"]["escalation_requested"]["treatment"]
    assert escalations["customers"] == 1 and escalations["n"] == 1
    assert set(cart["kinds"]) == {"escalation_requested", "complaint", "opt_out"}


def test_trust_outcomes_are_never_counted_as_conversions(enterprise):
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    for kind in ("complaint", "opt_out"):
        record_outcome(enterprise, identity(), _outcome(f"o-{kind}", datetime.now(UTC), kind))
    from growth.enterprise.measurement import report

    cart = next(e for e in report(enterprise, identity())["experiments"]
                if e["purpose"] == "cart_recovery")  # fmt: skip
    assert cart["cohorts"]["treatment"]["conversions"] == 0
    assert cart["trust"]["kinds"]["complaint"]["treatment"]["customers"] == 1


def test_api_person_path_data_use_and_agent_notice(enterprise):
    from fastapi.testclient import TestClient

    from growth.api import create_app
    from growth.config import Settings
    from growth.engine import GrowthEngine
    from growth.policy import Policy
    from tests.enterprise.test_api import SECRET, token

    legacy = GrowthEngine(
        enterprise.db, enterprise.vendor_db, Policy.load("workflows/agent-policies.yaml")
    )
    app = create_app(Settings(auth_secret=SECRET), legacy)
    with TestClient(app) as client:
        producer = {"Authorization": "Bearer " + token("producer")}
        viewer = {"Authorization": "Bearer " + token("viewer")}
        url = "/v2/customers/cust-enterprise/human-contact?request=req-api"
        assert client.post(url, headers=viewer).status_code == 403
        made = client.post(url, headers=producer)
        assert made.status_code == 202 and made.json()["duplicate"] is False
        used = client.get("/v2/customers/cust-enterprise/data-use", headers=viewer)
        assert used.status_code == 200 and "fieldsUsed" in used.json()
        bad = client.get("/v2/customers/bad%20ref/data-use", headers=viewer)
        assert bad.status_code == 422
        catalog = client.get("/v2/agent/catalog?mandate=missing", headers=producer)
        assert catalog.status_code == 404
    assert set(AGENT_NOTICE) == {"aiInvolvement", "humanContact", "dataUse"}


def test_product_unavailable_still_disclosed():
    message = compose(
        "cart-recovery-v1",
        context(products=[Product(productRef="sku-x", inStock=False).model_dump()]),
        None,
    )
    assert message.disclosure in message.body


def test_handoff_task_parameters_are_allowlisted():
    from growth.adapters import PermanentVendorError
    from growth.enterprise.execution import validate_parameters

    validate_parameters("create_service_recovery_task", {"taskType": "customer-requested-person"})
    with pytest.raises(PermanentVendorError):
        validate_parameters("create_service_recovery_task", {"taskType": "call-them-now"})


def test_accepted_actions_record_the_handoff(enterprise):
    result = request_person(enterprise, identity(), "cust-enterprise", "req-4")
    enterprise.plan("tenant-demo", result["workflowId"])
    enterprise.execute("tenant-demo", result["workflowId"])
    with unit(enterprise.db, "tenant-demo") as session:
        rows = list(session.scalars(select(Action).where(Action.workflow == result["workflowId"])))
        assert [(r.tool, r.state) for r in rows] == [("create_service_recovery_task", "ACCEPTED")]


def test_durable_worker_trusts_only_recorded_person_requests(enterprise):
    """The stack's worker starts durable workflows only for bound sources; a person-link event
    is trusted only when the API recorded that exact request for that customer (ADR-021)."""
    from uuid import uuid4

    from growth.enterprise.contracts import SignalEvent
    from growth.enterprise.trust import PERSON_SOURCE
    from growth.enterprise.worker import trusted_person_event

    request_person(enterprise, identity(), "cust-enterprise", "req-worker")

    def event(**values):
        return SignalEvent.model_validate(
            {
                "eventId": uuid4(),
                "tenantId": "tenant-demo",
                "region": "us-east-1",
                "aggregateId": "person-req-worker",
                "customerRef": "cust-enterprise",
                "signal": "human_contact_requested",
                "occurredAt": datetime.now(UTC),
                "correlationId": uuid4(),
                "source": PERSON_SOURCE,
                **values,
            }
        )

    assert trusted_person_event(enterprise, event(), "us-east-1")
    assert not trusted_person_event(enterprise, event(aggregateId="person-forged"), "us-east-1")
    assert not trusted_person_event(enterprise, event(customerRef="someone-else"), "us-east-1")
    bound = event(source="console-enterprise-demo")
    assert not trusted_person_event(enterprise, bound, "us-east-1")
    assert not trusted_person_event(enterprise, event(signal="cart_abandoned"), "us-east-1")
    assert not trusted_person_event(enterprise, event(), "eu-west-1")
