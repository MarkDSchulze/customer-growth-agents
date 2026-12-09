"""Agent identity and least privilege (ADR-019): every out-of-scope call is refused."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from growth.engine import DomainError
from growth.enterprise import agent_channel
from growth.enterprise import agents_registry as registry
from growth.enterprise.contracts import (
    DOMAIN_TOOLS,
    Advice,
    AgentOverride,
    Candidate,
    TenantConfig,
)
from growth.enterprise.models import Journal
from growth.enterprise.planning import DeterministicGateway, build
from growth.enterprise.storage import unit
from tests.enterprise.conftest import context, identity, signal
from tests.enterprise.test_agent_commerce import BIKE, TENT, config, mandate, request


def tenant(**overrides: AgentOverride) -> TenantConfig:
    return TenantConfig(
        tenantId="tenant-demo",
        region="us-east-1",
        holdoutFraction=0,
        simulationEnabled=True,
        agentOverrides=overrides,
    )


def candidate(plan, tool: str) -> Candidate:
    return next(c for c in plan.candidates if c.tool == tool)


class Recorder(DeterministicGateway):
    """Records the facts each domain's advice receives."""

    def __init__(self) -> None:
        self.seen: dict[str, set[str]] = {}

    def advise(self, domain, facts):  # type: ignore[no-untyped-def]
        self.seen[domain] = set(facts)
        return super().advise(domain, facts)


def test_registry_defines_owned_scoped_identities_for_every_domain():
    for domain, tools in DOMAIN_TOOLS.items():
        agent = registry.DOMAIN_AGENTS[domain]
        assert agent.kind == "domain_agent" and agent.owner and agent.enabled
        assert agent.tools == list(tools)
        # A domain agent never holds another domain's tools.
        others = {t for d, ts in DOMAIN_TOOLS.items() if d != domain for t in ts}
        assert not others & set(agent.tools)
    model = registry.model_identity("frontier-us")
    assert model.tools == [] and "contact" not in model.dataClasses
    assert registry.DOMAIN_AGENTS["Commerce"].approvalLimit == Decimal("5000")


@pytest.mark.parametrize(
    ("domain", "tool", "purpose", "region", "reason"),
    [
        ("Marketing", "create_seller_task", "lead_qualification", "us-east-1",
         "AGENT_TOOL_OUT_OF_SCOPE"),
        ("Sales", "create_agent_checkout", "agent_commerce", "us-east-1",
         "AGENT_TOOL_OUT_OF_SCOPE"),
        ("Service", "trigger_approved_journey", "service_recovery", "us-east-1",
         "AGENT_TOOL_OUT_OF_SCOPE"),
        ("Sales", "create_seller_task", "audience_activation", "us-east-1",
         "AGENT_PURPOSE_OUT_OF_SCOPE"),
        ("Commerce", "publish_product_recommendation", "service_recovery", "us-east-1",
         "AGENT_PURPOSE_OUT_OF_SCOPE"),
    ],
)  # fmt: skip
def test_tool_and_purpose_outside_scope_are_refused(domain, tool, purpose, region, reason):
    agent = registry.domain_agent(tenant(), domain)
    assert reason in registry.refusals(agent, tool, purpose, region)
    own = DOMAIN_TOOLS[domain][0]
    assert registry.refusals(agent, own, agent.purposes[0], region) == []


def test_every_planned_candidate_is_in_its_agents_scope(enterprise):
    for kind in ("cart_abandoned", "lead_submitted", "product_interest", "order_fulfilled",
                 "service_risk", "case_resolved", "audience_requested"):  # fmt: skip
        plan = build(kind, registry_purpose(kind), context(), tenant(), DeterministicGateway())
        for c in plan.candidates:
            assert not any(code.startswith("AGENT_") for code in c.reasonCodes), (kind, c)


def registry_purpose(kind: str) -> str:
    from growth.enterprise.contracts import SIGNAL_PURPOSE

    return SIGNAL_PURPOSE[kind]


def test_wrong_region_is_refused_at_planning():
    narrowed = tenant(**{"marketing-agent": AgentOverride(regions=["eu-west-1"])})
    plan = build("cart_abandoned", "cart_recovery", context(), narrowed, DeterministicGateway())
    marketing = candidate(plan, "trigger_approved_journey")
    assert marketing.disposition == "suppressed"
    assert "AGENT_REGION_DENIED" in marketing.reasonCodes
    assert candidate(plan, "publish_product_recommendation").disposition == "eligible"


def test_disabled_agent_is_refused_at_planning_and_runs_no_model():
    off = tenant(**{"sales-agent": AgentOverride(enabled=False)})
    plan = build("lead_submitted", "lead_qualification", context(), off, Recorder())
    assert "AGENT_DISABLED" in candidate(plan, "create_seller_task").reasonCodes
    sales = next(a for a in plan.agents if a["domain"] == "Sales")
    assert sales["agentEnabled"] is False and sales["modelVersion"] == "deterministic-v3"
    assert candidate(plan, "trigger_approved_journey").disposition == "eligible"


def test_agent_disabled_after_planning_is_refused_before_execution(enterprise):
    wid = enterprise.ingest(identity(), signal("lead_submitted"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    enterprise.override_agent(identity(), "sales-agent", AgentOverride(enabled=False))
    view = enterprise.execute("tenant-demo", wid)
    sales = next(a for a in view["actions"] if a["domain"] == "Sales")
    assert sales["state"] == "SUPPRESSED" and sales["reasonCode"] == "AGENT_DISABLED"
    marketing = next(a for a in view["actions"] if a["domain"] == "Marketing")
    assert marketing["state"] == "ACCEPTED"


def test_models_receive_only_their_agents_data_classes():
    recorder = Recorder()
    build("cart_abandoned", "cart_recovery", context(), tenant(), recorder)
    assert recorder.seen["Marketing"] == {
        "emailConsent",
        "advertisingConsent",
        "severeCase",
        "serviceRecovered",
        "leadFit",
        "engagement",
    }
    assert not {"ordered", "availableProducts"} & recorder.seen["Marketing"]
    assert recorder.seen["Commerce"] == {"severeCase", "serviceRecovered", "ordered",
                                         "availableProducts"}  # fmt: skip
    assert "leadFit" not in recorder.seen["Service"] | recorder.seen["Commerce"]
    # A tenant can narrow a model's data classes further; it then sees less.
    narrowed = tenant(**{"model:platform-default": AgentOverride(dataClasses=["service"])})
    recorder = Recorder()
    build("cart_abandoned", "cart_recovery", context(), narrowed, recorder)
    assert all(seen <= {"severeCase", "serviceRecovered"} for seen in recorder.seen.values())


def test_minimized_facts_do_not_change_baseline_decisions():
    for domain in DOMAIN_TOOLS:
        facts = {
            "emailConsent": True,
            "advertisingConsent": False,
            "severeCase": False,
            "ordered": False,
            "availableProducts": 2,
            "leadFit": 90,
            "engagement": 70,
            "serviceRecovered": True,
        }
        agent = registry.DOMAIN_AGENTS[domain]
        model = registry.model_identity("platform-default")
        full = DeterministicGateway().advise(domain, facts)  # type: ignore[arg-type]
        minimized = DeterministicGateway().advise(
            domain,  # type: ignore[arg-type]
            registry.minimize(facts, agent, model),
        )
        assert full == minimized


def test_disabled_model_falls_back_to_baseline():
    class Model(DeterministicGateway):
        def advise(self, domain, facts):  # type: ignore[no-untyped-def]
            return Advice(domain=domain, priority=1, confidence=1, evidence=[]), "model-x"

    off = tenant(**{"model:platform-default": AgentOverride(enabled=False)})
    plan = build("cart_abandoned", "cart_recovery", context(), off, Model())
    assert {a["modelVersion"] for a in plan.agents} == {"deterministic-v3"}
    plan = build("cart_abandoned", "cart_recovery", context(), tenant(), Model())
    assert {a["modelVersion"] for a in plan.agents} == {"model-x"}


def test_order_over_agent_limit_waits_for_a_person(enterprise):
    enterprise.provision(config(agentOverrides={"commerce-agent": {"approvalLimit": "1000"}}))
    enterprise.fixture(identity(), context(products=[BIKE, TENT]))
    agent_channel.register_mandate(enterprise, identity(), mandate())
    small = agent_channel.submit_request(
        enterprise, identity(), request(sku="sku-basecamp-tent-4p", requestId="r-small")
    )
    enterprise.plan("tenant-demo", small["workflowId"])
    done = enterprise.execute("tenant-demo", small["workflowId"])
    checkout = next(a for a in done["actions"] if a["tool"] == "create_agent_checkout")
    assert checkout["state"] == "ACCEPTED"
    large = agent_channel.submit_request(enterprise, identity(), request(requestId="r-large"))
    enterprise.plan("tenant-demo", large["workflowId"])
    view = enterprise.execute("tenant-demo", large["workflowId"])
    checkout = next(a for a in view["actions"] if a["tool"] == "create_agent_checkout")
    assert checkout["state"] == "AWAITING_APPROVAL"
    planned = next(
        c for c in view["decision"]["candidates"] if c["tool"] == "create_agent_checkout"
    )
    assert "AGENT_APPROVAL_LIMIT" in planned["rationale"]
    assert any(a["tool"] == "create_seller_task" for a in view["actions"])


@pytest.mark.parametrize(
    ("agent_id", "override"),
    [
        ("commerce-agent", AgentOverride(approvalLimit=Decimal("9000"))),
        ("marketing-agent", AgentOverride(tools=["create_seller_task"])),
        ("sales-agent", AgentOverride(purposes=["audience_activation"])),
        ("commerce-agent", AgentOverride(dataClasses=["contact"])),
        ("model:platform-default", AgentOverride(dataClasses=["contact"])),
        ("model:platform-default", AgentOverride(tools=["create_seller_task"])),
    ],
)
def test_overrides_that_widen_scope_are_refused(enterprise, agent_id, override):
    with pytest.raises(DomainError) as error:
        enterprise.override_agent(identity(), agent_id, override)
    assert error.value.code == "AGENT_SCOPE_WIDENING_DENIED"


def test_unknown_agent_and_narrowing_are_audited(enterprise):
    with pytest.raises(DomainError) as error:
        enterprise.override_agent(identity(), "rogue-agent", AgentOverride(enabled=False))
    assert error.value.code == "AGENT_NOT_FOUND"
    narrowed = enterprise.override_agent(
        identity(), "commerce-agent", AgentOverride(approvalLimit=Decimal("250"))
    )
    assert narrowed.approvalLimit == Decimal("250") and narrowed.enabled
    with unit(enterprise.db, "tenant-demo") as session:
        rows = [
            (r.actor, r.outcome)
            for r in session.query(Journal).filter(Journal.operation == "tenant.agent")
        ]
    assert rows == [("human-operator", "commerce-agent|enabled")]
    # An empty override restores the code-defined scope.
    restored = enterprise.override_agent(identity(), "commerce-agent", AgentOverride())
    assert restored == registry.DOMAIN_AGENTS["Commerce"]


def test_executed_actions_are_attributed_to_the_acting_agent(enterprise):
    wid = enterprise.ingest(identity(), signal("lead_submitted"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    enterprise.execute("tenant-demo", wid)
    view = enterprise.agents(identity())
    agents = {a["agentId"]: a for a in view["items"]}
    sales = [r["operation"] for r in agents["sales-agent"]["recentActions"]]
    assert "action.result" in sales and "agent.Sales" in sales
    assert all(r["workflowId"] == wid for r in agents["marketing-agent"]["recentActions"])
    assert agents["model:platform-default"]["selectedFor"] == ["reasoning", "content"]
    assert {a["kind"] for a in view["items"]} == {"domain_agent", "model"}


def test_agents_api_roles_and_widening(enterprise):
    from growth.api import create_app
    from growth.config import Settings
    from growth.engine import GrowthEngine
    from growth.policy import Policy
    from tests.enterprise.test_api import SECRET, token

    legacy = GrowthEngine(
        enterprise.db, enterprise.vendor_db, Policy.load("workflows/agent-policies.yaml")
    )
    app = create_app(Settings(auth_secret=SECRET), legacy)
    with TestClient(app, headers={"Authorization": "Bearer " + token()}) as client:
        client.post("/v2/simulation/demo")
        listed = client.get("/v2/agents", headers={"Authorization": "Bearer " + token("viewer")})
        assert listed.status_code == 200
        assert {"marketing-agent", "sales-agent", "commerce-agent", "service-agent"} <= {
            a["agentId"] for a in listed.json()["items"]
        }
        denied = client.put(
            "/v2/agents/sales-agent",
            json={"enabled": False},
            headers={"Authorization": "Bearer " + token("viewer")},
        )
        assert denied.status_code == 403
        wider = client.put("/v2/agents/commerce-agent", json={"approvalLimit": "99999"})
        assert wider.status_code == 422
        assert wider.json()["detail"] == "AGENT_SCOPE_WIDENING_DENIED"
        off = client.put("/v2/agents/sales-agent", json={"enabled": False})
        assert off.status_code == 200 and off.json()["enabled"] is False
