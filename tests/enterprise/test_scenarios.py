"""Brief-mandated scenario matrix, outcome capture, measurement and explanation coverage."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from growth.db import Tenant, VendorFault, now
from growth.engine import DomainError
from growth.enterprise.contracts import OutcomeEvent, TenantConfig
from growth.enterprise.demo import seed
from growth.enterprise.explain import REASONS
from growth.enterprise.measurement import MIN_ARM_SIZE, record_outcome, report
from growth.enterprise.models import Assignment, Outcome, VendorRecord
from growth.enterprise.storage import unit
from tests.enterprise.conftest import context, identity, signal


def run(core, kind="lead_submitted", **values):
    wid = core.ingest(identity(), signal(kind, **values))["workflowId"]
    core.plan("tenant-demo", wid)
    return wid, core.execute("tenant-demo", wid)


def fault(core, mode):
    with Session(core.vendor_db) as session, session.begin():
        existing = session.get(VendorFault, "tenant-demo")
        if mode is None:
            if existing:
                session.delete(existing)
        elif existing:
            existing.mode = mode
        else:
            session.add(VendorFault(tenant="tenant-demo", mode=mode))


def vendor_records(core):
    with Session(core.vendor_db) as session:
        return session.scalar(select(func.count()).select_from(VendorRecord))


def outcome(kind="order_placed", customer="cust-enterprise", **values):
    return OutcomeEvent.model_validate(
        {
            "outcomeId": values.pop("outcomeId", f"order-{uuid4().hex[:10]}"),
            "tenantId": "tenant-demo",
            "region": "us-east-1",
            "customerRef": customer,
            "outcome": kind,
            "occurredAt": now(),
            "source": "console-enterprise-demo",
            **values,
        }
    )


# --- Brief section 12 cases not already covered by test_workflows.py -----------------------


def test_eligible_customer_explanation_is_business_readable(enterprise):
    _, w = run(enterprise, "cart_abandoned")
    explanation = w["explanation"]
    assert explanation["originDomain"] == "Commerce"
    assert explanation["lifecycleStage"] == "Purchase and conversion"
    assert explanation["domainsEngaged"] == ["Commerce", "Marketing"]
    assert explanation["headline"] == "2 governed action(s) executed"
    assert all(a["decision"] == "executed" and a["evidence"] for a in explanation["actions"])
    assert {a["domain"] for a in explanation["assessments"]} == {
        "Marketing",
        "Advertising",
        "Sales",
        "Commerce",
        "Service",
    }
    assert "Channel consent" in explanation["gatewayChecks"]


def test_out_of_order_resolution_before_source_confirms_recovery(enterprise):
    # case_resolved arrives while the service system still reports an open critical case.
    enterprise.fixture(identity(), context(severeCase=True, serviceRecovered=False))
    _, w = run(enterprise, "case_resolved")
    marketing = next(a for a in w["actions"] if a["domain"] == "Marketing")
    service = next(a for a in w["actions"] if a["domain"] == "Service")
    assert marketing["state"] == "SUPPRESSED" and marketing["reasonCode"] == "OPEN_CRITICAL_CASE"
    assert service["state"] == "ACCEPTED"
    explained = next(a for a in w["explanation"]["actions"] if a["domain"] == "Marketing")
    assert explained["rationale"] == [] and explained["decision"] == "suppressed"


def test_late_signal_outside_window_expires_without_action(enterprise):
    late = signal("cart_abandoned").model_copy(update={"occurredAt": now() - timedelta(hours=80)})
    wid = enterprise.ingest(identity(), late)["workflowId"]
    enterprise.plan("tenant-demo", wid)
    w = enterprise.execute("tenant-demo", wid)
    assert w["state"] == "EXPIRED"
    assert vendor_records(enterprise) == 0


def test_approval_rejected_cancels_without_execution(enterprise):
    wid, w = run(enterprise, "audience_requested")
    rejected = enterprise.approve(identity(), wid, "rejected", w["planHash"])
    assert rejected["state"] == "CANCELLED"
    assert enterprise.execute("tenant-demo", wid)["actions"][0]["state"] == "CANCELLED"
    assert vendor_records(enterprise) == 0


@pytest.mark.parametrize(
    "approver",
    [identity(role="operator"), identity().model_copy(update={"identityType": "workload"})],
)
def test_unauthorized_approval_attempts_are_refused(enterprise, approver):
    wid, w = run(enterprise, "audience_requested")
    with pytest.raises(DomainError, match="HUMAN_ADMIN_REQUIRED"):
        enterprise.approve(approver, wid, "approved", w["planHash"])
    assert enterprise.get(identity(), wid)["state"] == "APPROVAL_PENDING"


def test_vendor_unavailable_retries_then_requires_review_and_replays_once(enterprise):
    fault(enterprise, "unavailable")
    wid, w = run(enterprise, "service_risk", aggregate="service-retry")
    assert w["actions"][0]["state"] == "RETRY_PENDING"
    for _ in range(2):
        w = enterprise.execute("tenant-demo", wid)
    assert w["state"] == "FAILED_REVIEW"
    assert w["explanation"]["nextStep"].startswith("Inspect the trace")
    fault(enterprise, None)
    enterprise.control(identity(), wid, "replay")
    assert enterprise.execute("tenant-demo", wid)["state"] == "COMPLETED"
    assert enterprise.execute("tenant-demo", wid)["state"] == "COMPLETED"
    assert vendor_records(enterprise) == 1


def test_unknown_provider_status_never_sends(enterprise):
    fault(enterprise, "unknown_status")
    wid, w = run(enterprise, "service_risk")
    assert w["state"] == "FAILED_REVIEW"
    assert w["actions"][0]["reasonCode"] == "STATUS_UNKNOWN"
    assert vendor_records(enterprise) == 0
    fault(enterprise, None)
    enterprise.control(identity(), wid, "replay")
    assert enterprise.execute("tenant-demo", wid)["state"] == "COMPLETED"
    assert vendor_records(enterprise) == 1


def test_completed_workflow_cannot_be_replayed(enterprise):
    wid, w = run(enterprise, "service_risk")
    assert w["state"] == "COMPLETED"
    with pytest.raises(DomainError, match="NOT_REPLAYABLE"):
        enterprise.control(identity(), wid, "replay")


def test_global_kill_switch_blocks_execution(enterprise):
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    with unit(enterprise.db, "__global__") as session:
        session.add(Tenant(id="__global__", killed=True))
    w = enterprise.execute("tenant-demo", wid)
    assert all(a["reasonCode"] == "KILL_SWITCH" for a in w["actions"])
    assert vendor_records(enterprise) == 0


def test_strategic_lead_routing_and_priority(enterprise):
    enterprise.fixture(identity(), context(accountTier="strategic", leadFit=95, engagement=90))
    _, w = run(enterprise, "lead_submitted")
    sales = next(c for c in w["decision"]["candidates"] if c["domain"] == "Sales")
    assert sales["rationale"][:2] == ["PRIORITY_A", "ROUTE_STRATEGIC_ACCOUNT_TEAM"]
    assert sales["parameters"] == {"taskType": "qualified-follow-up"}
    advice = {a["domain"]: a["advice"]["priority"] for a in w["decision"]["agents"]}
    assert advice["Sales"] == 93 and advice["Advertising"] == 60


def test_every_demo_reason_code_has_a_business_explanation(enterprise):
    seed(enterprise, identity(), "inline")
    codes = {
        a["reasonCode"]
        for w in enterprise.list_workflows(identity(), limit=200)["items"]
        for a in w["actions"]
    }
    assert codes - set(REASONS) == set()
    assert {"OPEN_CRITICAL_CASE", "CONSENT_DENIED", "ORDER_COMPLETED"} <= codes


# --- Outcomes and measurement ---------------------------------------------------------------


def test_outcome_is_idempotent_and_order_suppresses_recovery(enterprise):
    event = outcome(amount=Decimal("50.00"), currency="USD", outcomeId="order-a1")
    assert record_outcome(enterprise, identity(), event)
    assert not record_outcome(enterprise, identity(), event)
    changed = event.model_copy(update={"amount": Decimal("51.00")})
    with pytest.raises(DomainError, match="OUTCOME_ID_CONFLICT"):
        record_outcome(enterprise, identity(), changed)
    _, w = run(enterprise, "cart_abandoned")
    assert all(a["reasonCode"] == "ORDER_COMPLETED" for a in w["actions"])


def test_outcome_scope_and_contract_validation(enterprise):
    with pytest.raises(DomainError, match="PURPOSE_DENIED"):
        record_outcome(
            enterprise, identity(purposes=["service_recovery"]), outcome("lead_converted")
        )
    with pytest.raises(DomainError, match="TENANT_OR_REGION_MISMATCH"):
        record_outcome(enterprise, identity(tenant="tenant-other"), outcome())
    with pytest.raises(ValueError, match="currency required"):
        outcome(amount=Decimal("1.00"))


def _population(core, purpose, treated, controls, treated_conv, control_conv, aged=True):
    created = now() - timedelta(hours=100 if aged else 1)
    with unit(core.db, "tenant-demo") as session:
        for arm, count, conversions in (
            ("treatment", treated, treated_conv),
            ("control", controls, control_conv),
        ):
            for i in range(count):
                customer = f"m-{arm}-{i}"
                session.add(
                    Assignment(
                        tenant="tenant-demo",
                        experiment=f"{purpose}:enterprise-policy-v1",
                        customer=customer,
                        arm=arm,
                        created=created,
                    )
                )
                if i < conversions:
                    session.add(
                        Outcome(
                            tenant="tenant-demo",
                            id=f"o-{customer}",
                            region="us-east-1",
                            customer=customer,
                            kind="order_placed",
                            amount_minor=10000,
                            margin_minor=3000,
                            currency="USD",
                            occurred=created + timedelta(hours=2),
                            source="console-enterprise-demo",
                            digest="0" * 64,
                        )
                    )


def test_randomized_mature_population_yields_experimental_estimate(enterprise):
    _population(enterprise, "cart_recovery", 200, 200, 60, 40)
    cart = report(enterprise, identity())["experiments"][0]
    assert cart["evidenceLevel"] == "experimental_estimate"
    assert cart["absoluteLift"] == pytest.approx(0.1)
    low, high = cart["conservative95Interval"]
    assert low < 0.1 < high
    # (60 * 30 / 200) - (40 * 30 / 200) = 3.00 incremental margin per eligible customer.
    assert cart["incrementalMarginPerEligibleCustomer"] == {"USD": pytest.approx(3.0)}


@pytest.mark.parametrize(("size", "aged"), [(MIN_ARM_SIZE - 1, True), (200, False)])
def test_small_or_immature_samples_are_not_causal(enterprise, size, aged):
    _population(enterprise, "cart_recovery", size, size, 10, 5, aged)
    cart = report(enterprise, identity())["experiments"][0]
    assert cart["evidenceLevel"] == "insufficient_sample"
    assert cart["incrementalMarginPerEligibleCustomer"] is None


def test_outcomes_api_requires_bound_source_and_producer_role(enterprise):
    from growth.api import create_app
    from growth.config import Settings
    from growth.engine import GrowthEngine
    from growth.policy import Policy
    from tests.enterprise.test_api import SECRET, token

    legacy = GrowthEngine(
        enterprise.db, enterprise.vendor_db, Policy.load("workflows/agent-policies.yaml")
    )
    app = create_app(Settings(auth_secret=SECRET), legacy)
    body = outcome(amount=Decimal("10.00"), currency="USD").model_dump(mode="json")
    with TestClient(app, headers={"Authorization": "Bearer " + token()}) as client:
        assert client.post("/v2/outcomes", json=body).json() == {
            "accepted": True,
            "duplicate": False,
        }
        assert client.post("/v2/outcomes", json=body).json()["duplicate"] is True
        unbound = {**body, "outcomeId": "order-unbound", "source": "unknown-source"}
        assert client.post("/v2/outcomes", json=unbound).status_code == 403
        viewer = {"Authorization": "Bearer " + token(role="viewer")}
        assert client.post("/v2/outcomes", json=body, headers=viewer).status_code == 403
        assert client.get("/v2/measurement", headers=viewer).status_code == 200


def test_tenant_policy_holdout_creates_measurable_control(enterprise):
    enterprise.provision(
        TenantConfig(
            tenantId="tenant-demo",
            region="us-east-1",
            holdoutFraction=1,
            policyVersion="holdout-v1",
            simulationEnabled=True,
        )
    )
    _, w = run(enterprise, "cart_abandoned")
    assert w["state"] == "HOLDOUT"
    assert w["explanation"]["headline"] == "Withheld for measurement (control group)"
    experiment = report(enterprise, identity())["experiments"][0]
    assert experiment["cohorts"]["control"]["n"] == 1
    assert experiment["exposures"] == 0


@pytest.mark.parametrize("execution", ["inline", "temporal"])
def test_demo_stories_hold_in_inline_and_deferred_worker_modes(enterprise, execution):
    results = seed(enterprise, identity(), execution)
    # In durable mode the worker executes later, after every story's context has advanced.
    states = [enterprise.execute("tenant-demo", r["workflowId"])["state"] for r in results]
    by_story = [(r["story"], r["signal"], s) for r, s in zip(results, states, strict=True)]
    assert by_story == [
        ("A", "cart_abandoned", "COMPLETED"),
        ("B", "lead_submitted", "COMPLETED"),
        ("C", "audience_requested", "APPROVAL_PENDING"),
        ("D", "product_interest", "COMPLETED"),
        ("E", "service_risk", "COMPLETED"),
        ("E", "cart_abandoned", "SUPPRESSED"),
        ("E", "case_resolved", "COMPLETED"),
        ("F", "cart_abandoned", "COMPLETED"),
        ("G", "cart_abandoned", "SUPPRESSED"),
        ("H", "product_interest", "SUPPRESSED"),
        ("I", "lead_submitted", "COMPLETED"),
    ]
