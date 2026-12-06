"""AI unit economics (ADR-018): metering, cost arithmetic and honest value estimates."""

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from growth.enterprise.contracts import Advice, TenantConfig
from growth.enterprise.demo import MATURE_EXPERIMENT, seed, seed_mature_cohort
from growth.enterprise.economics import incremental, value
from growth.enterprise.metering import MeteredGateway, price, report_usage
from growth.enterprise.model_registry import SIMULATED, SYNTHETIC_PRICE
from growth.enterprise.models import ModelUsage
from growth.enterprise.planning import DeterministicGateway
from growth.enterprise.storage import unit
from tests.enterprise.conftest import context, identity, signal

FRONTIER = next(p for p in SIMULATED if p.id == "sim-frontier")


def simulated_tenant(enterprise, **values):
    enterprise.provision(
        TenantConfig(
            tenantId="tenant-demo",
            region="us-east-1",
            holdoutFraction=0,
            simulationEnabled=True,
            reasoningModel="sim-frontier",
            contentModel="sim-efficient",
            policyVersion="economics-v1",
            **values,
        )
    )


def usage(enterprise) -> list[ModelUsage]:
    with unit(enterprise.db, "tenant-demo") as session:
        rows = list(session.scalars(select(ModelUsage)))
        session.expunge_all()
    return rows


def test_cost_arithmetic_is_exact_in_micro_units():
    # 1,000 input tokens at 5.00 and 500 output tokens at 25.00 per million: 0.0175.
    assert price(FRONTIER, 1000, 500) == 17_500
    assert price(FRONTIER, 0, 0) == 0
    unpriced = FRONTIER.model_copy(update={"inputPricePerMTok": None})
    assert price(unpriced, 1000, 500) is None
    assert SYNTHETIC_PRICE in FRONTIER.description


def test_every_selected_model_call_is_metered_with_estimated_tokens(enterprise):
    simulated_tenant(enterprise)
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    rows = usage(enterprise)
    reasoning = [r for r in rows if r.use == "reasoning"]
    content = [r for r in rows if r.use == "content"]
    assert {r.agent for r in reasoning} == {
        "marketing-agent",
        "sales-agent",
        "commerce-agent",
        "service-agent",
    }
    assert {r.profile for r in reasoning} == {"sim-frontier"}
    assert [(r.profile, r.agent) for r in content] == [("sim-efficient", "marketing-agent")]
    for r in rows:
        assert r.token_source == "estimated" and r.input_tokens > 0 and r.output_tokens > 0
        assert r.workflow == wid and r.purpose == "cart_recovery" and not r.fallback
        profile = enterprise.models.profiles[r.profile]
        assert r.cost_micros == price(profile, r.input_tokens, r.output_tokens)


def test_builtin_baseline_is_not_metered(enterprise):
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    assert usage(enterprise) == []


def test_provider_reported_tokens_take_precedence_over_estimates():
    class Provider(DeterministicGateway):
        def advise(self, domain, facts):  # type: ignore[no-untyped-def]
            report_usage({"usage": {"prompt_tokens": 812, "completion_tokens": 64}})
            return super().advise(domain, facts)

    metered = MeteredGateway(Provider(), FRONTIER, "reasoning")
    metered.advise("Sales", {"leadFit": 90})
    metered.advise("Sales", {"leadFit": 90})
    first, second = metered.records
    assert (first.input_tokens, first.output_tokens, first.token_source) == (812, 64, "reported")
    assert second.token_source == "reported"

    class Silent(DeterministicGateway):
        pass

    quiet = MeteredGateway(Silent(), FRONTIER, "reasoning")
    report_usage({"usage": {"prompt_tokens": 5, "completion_tokens": 5}})
    quiet.advise("Sales", {"leadFit": 90})
    # A stale report from an earlier call is never attributed to a later one.
    assert quiet.records[0].token_source == "estimated"


def test_usage_rows_hold_no_customer_data_or_secrets(enterprise):
    simulated_tenant(enterprise)
    enterprise.fixture(identity(), context(customer="cust-enterprise", leadFit=91))
    wid = enterprise.ingest(identity(), signal("lead_submitted"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    columns = {c.name for c in ModelUsage.__table__.columns}
    # Only counts, identifiers and prices: no column can hold a prompt, fact or output.
    assert columns == {"tenant", "id", "workflow", "purpose", "agent", "profile", "use",
                       "input_tokens", "output_tokens", "token_source", "latency_ms",
                       "cost_micros", "currency", "fallback", "created"}  # fmt: skip
    for row in usage(enterprise):
        text = json.dumps({c: str(getattr(row, c)) for c in columns})
        assert "cust-enterprise" not in text and "Bearer" not in text


def test_value_withholds_incremental_cost_without_a_randomized_estimate(enterprise):
    simulated_tenant(enterprise)
    seed(enterprise, identity(), "inline", 0)
    report = value(enterprise, identity())
    assert report["pricing"]["simulated"] is True and report["pricing"]["note"] == SYNTHETIC_PRICE
    assert report["totals"]["aiCost"] > 0 and report["totals"]["decisions"] > 0
    assert report["unitCosts"]["perDecision"] == pytest.approx(
        report["totals"]["aiCost"] / report["totals"]["decisions"], abs=1e-6
    )
    assert report["unitCosts"]["attributedNote"].startswith("Attributed, not causal")
    assert report["incremental"], "journey experiments are listed"
    assert all(not e["estimable"] for e in report["incremental"])
    assert all("roi" not in e for e in report["incremental"])
    baseline = report["humanBaseline"]
    assert baseline["manualCost"] == pytest.approx(
        sum(d["actions"] * d["unitCost"] for d in baseline["byDomain"].values())
    )


def test_mature_holdout_gives_ranges_from_margin_never_from_revenue(enterprise):
    simulated_tenant(enterprise)
    seed(enterprise, identity(), "inline", 0)
    from growth.enterprise.demo import demo_config

    enterprise.provision(demo_config("tenant-demo", "us-east-1"))
    assert seed_mature_cohort(enterprise.db, "tenant-demo", "us-east-1") == 1200
    report = value(enterprise, identity())
    mature = next(e for e in report["incremental"] if e["experimentId"] == MATURE_EXPERIMENT)
    assert mature["estimable"] and mature["evidenceLevel"] == "experimental_estimate"
    low, high = mature["incrementalConversions"]
    assert 0 <= low < high <= 600
    assert mature["marginPerConversion"] == 36.0  # margin, not the 120.00 order value
    margin_low, margin_high = mature["incrementalMargin"]
    assert margin_low == pytest.approx(low * 36, abs=2) and margin_high == pytest.approx(
        high * 36, abs=2
    )
    cost = mature["aiCostOfTreatment"]
    best, worst = mature["costPerIncrementalConversion"]
    assert best == pytest.approx(cost / high, rel=1e-4)
    assert mature["roi"][1] == pytest.approx((high * 36 - cost) / cost, rel=1e-3)


def test_interval_including_zero_has_unbounded_worst_case():
    experiment = {
        "experimentId": "cart_recovery:x",
        "purpose": "cart_recovery",
        "evidenceLevel": "experimental_estimate",
        "interpretation": "",
        "absoluteLift": 0.01,
        "conservative95Interval": [-0.02, 0.04],
        "cohorts": {
            "treatment": {
                "n": 500,
                "conversions": 40,
                "contributionMarginByCurrency": {"USD": 1200.0},
            }
        },
    }
    result = incremental(experiment, 0.01, "USD")
    assert result["incrementalConversions"] == [0.0, 20.0]
    assert result["costPerIncrementalConversion"] == [0.25, None]
    assert result["roi"][0] == -1.0 and result["liftDistinguishableFromZero"] is False
    assert incremental(experiment, None, "USD")["estimable"] is False


def test_human_handling_cost_is_tenant_configurable(enterprise):
    simulated_tenant(enterprise, humanHandlingCost={"Service": Decimal("40")})
    wid = enterprise.ingest(identity(), signal("service_risk"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    enterprise.execute("tenant-demo", wid)
    baseline = value(enterprise, identity())["humanBaseline"]
    assert baseline["byDomain"]["Service"] == {"actions": 1, "unitCost": 40.0, "cost": 40.0}


def test_value_api_roles(enterprise):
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
        ok = client.get("/v2/value", headers={"Authorization": "Bearer " + token("viewer")})
        assert ok.status_code == 200 and "unitCosts" in ok.json()
        producer = client.get("/v2/value", headers={"Authorization": "Bearer " + token("producer")})
        assert producer.status_code == 403


def test_simulated_profiles_exist_only_where_enabled():
    from growth.enterprise.model_registry import ModelRegistry

    assert "sim-frontier" not in ModelRegistry(DeterministicGateway()).profiles
    registry = ModelRegistry(DeterministicGateway(), simulated=True)
    assert registry.profiles["sim-frontier"].provider == "simulated"
    advice, version = registry.gateway("sim-frontier").advise("Sales", {"leadFit": 90})  # type: ignore[attr-defined]
    assert isinstance(advice, Advice) and version == "simulated-frontier"
    assert "simulated" not in registry.providers()
