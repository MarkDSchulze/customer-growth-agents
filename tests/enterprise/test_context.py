"""Context engineering (ADR-020): bundles, provenance, glossary and fail-closed freshness."""

from datetime import timedelta
from typing import get_args

import pytest

from growth.db import now
from growth.enterprise import agents_registry as registry
from growth.enterprise import context as ctx
from growth.enterprise.contracts import ContextSource, CustomerContext, TenantConfig
from growth.enterprise.demo import provenance
from growth.enterprise.planning import DeterministicGateway, build
from tests.enterprise.conftest import context, identity, signal


def tenant() -> TenantConfig:
    return TenantConfig(tenantId="tenant-demo", region="us-east-1", holdoutFraction=0)


def stamped(**ages: timedelta | None) -> CustomerContext:
    """A context whose sources were confirmed recently; None removes a source."""
    at = now()
    stamps = provenance(at)
    for source, age in ages.items():
        if age is None:
            stamps.pop(source)
        else:
            stamps[source]["observedAt"] = at - age
    return context(provenance=stamps)


def by_tool(plan):
    return {c.tool: c for c in plan.candidates}


def test_glossary_covers_every_fact_source_and_data_class():
    glossary = ctx.glossary()
    assert set(glossary["sources"]) == set(get_args(ContextSource))
    terms = ctx.field_terms()
    assert set(terms) == set(registry.FACT_CLASSES)
    for field, (_, term) in terms.items():
        assert term["dataClass"] == registry.FACT_CLASSES[field]
        assert term["source"] in glossary["sources"] and term["definition"]
    for concept in ("eligibility", "consent_basis", "margin_floor", "current_price", "stock"):
        assert glossary["terms"][concept]["definition"]


def test_provenance_round_trips_and_defaults_to_one_source():
    original = stamped()
    copy = CustomerContext.model_validate(original.model_dump(mode="json"))
    assert copy.provenance == original.provenance
    assert copy.provenance["consent"].consentBasis == "consent"
    legacy = context()
    assert legacy.provenance is None
    stamps = ctx.provenance(legacy)
    assert set(stamps) == set(get_args(ContextSource))
    assert {s.observedAt for s in stamps.values()} == {legacy.observedAt}
    assert ctx.refusals(legacy, "Commerce") == []


@pytest.mark.parametrize(
    ("change", "suppressed", "eligible", "reason"),
    [
        ({"service": timedelta(minutes=20)}, {"trigger_approved_journey",
          "publish_product_recommendation"}, set(), "CONTEXT_SOURCE_STALE"),
        ({"catalog": timedelta(hours=1)}, {"publish_product_recommendation"},
         {"trigger_approved_journey"}, "CONTEXT_SOURCE_STALE"),
        ({"consent": timedelta(days=2)}, {"trigger_approved_journey"},
         {"publish_product_recommendation"}, "CONTEXT_SOURCE_STALE"),
        ({"order": None}, {"publish_product_recommendation"}, {"trigger_approved_journey"},
         "CONTEXT_FIELD_MISSING"),
        ({"consent": None}, {"trigger_approved_journey"}, {"publish_product_recommendation"},
         "CONTEXT_FIELD_MISSING"),
    ],
)  # fmt: skip
def test_stale_or_missing_sources_fail_closed_for_the_dependent_domains(
    change, suppressed, eligible, reason
):
    plan = build("cart_abandoned", "cart_recovery", stamped(**change), tenant(),
                 DeterministicGateway())  # fmt: skip
    tools = by_tool(plan)
    for tool in suppressed:
        assert tools[tool].disposition == "suppressed" and reason in tools[tool].reasonCodes
    for tool in eligible:
        assert tools[tool].disposition == "eligible"


def test_crm_staleness_affects_sales_only():
    plan = build("lead_submitted", "lead_qualification", stamped(crm=timedelta(days=3)), tenant(),
                 DeterministicGateway())  # fmt: skip
    tools = by_tool(plan)
    assert "CONTEXT_SOURCE_STALE" in tools["create_seller_task"].reasonCodes
    assert tools["trigger_approved_journey"].disposition == "eligible"


def test_fresh_provenance_does_not_change_decisions():
    for kind, purpose in [("cart_abandoned", "cart_recovery"),
                          ("lead_submitted", "lead_qualification"),
                          ("product_interest", "commerce_personalization"),
                          ("service_risk", "service_recovery")]:  # fmt: skip
        legacy = build(kind, purpose, context(), tenant(), DeterministicGateway())
        fresh = build(kind, purpose, stamped(), tenant(), DeterministicGateway())
        assert [(c.tool, c.disposition, c.reasonCodes) for c in legacy.candidates] == [
            (c.tool, c.disposition, c.reasonCodes) for c in fresh.candidates
        ]


def test_bundles_are_minimized_typed_and_hashed():
    plan = build("cart_abandoned", "cart_recovery", stamped(), tenant(), DeterministicGateway())
    bundles = {b.domain: b for b in plan.bundles}
    assert set(bundles) == {"Marketing", "Sales", "Commerce", "Service"}
    marketing = bundles["Marketing"]
    assert {f.dataClass for f in marketing.fields} <= {"consent", "service", "behavioral"}
    assert not {"ordered", "availableProducts"} & set(marketing.facts())
    commerce = bundles["Commerce"]
    assert not {"emailConsent", "leadFit", "engagement"} & set(commerce.facts())
    consent = next(f for f in marketing.fields if f.name == "emailConsent")
    assert (consent.source, consent.system, consent.consentBasis) == (
        "consent",
        "consent-platform",
        "consent",
    )
    assert consent.term == "email_consent" and consent.ageSeconds >= 7200
    # The hash identifies the content, not the moment it was read.
    again = build("cart_abandoned", "cart_recovery", stamped(), tenant(), DeterministicGateway())
    assert {b.domain: b.hash for b in again.bundles} == {d: b.hash for d, b in bundles.items()}
    other = stamped()
    other.engagement = 10
    changed = build("cart_abandoned", "cart_recovery", other, tenant(), DeterministicGateway())
    assert {b.domain: b.hash for b in changed.bundles}["Marketing"] != marketing.hash


def test_advice_sees_exactly_the_bundle_facts():
    seen: dict[str, dict] = {}

    class Recorder(DeterministicGateway):
        def advise(self, domain, facts):  # type: ignore[no-untyped-def]
            seen[domain] = dict(facts)
            return super().advise(domain, facts)

    plan = build("cart_abandoned", "cart_recovery", stamped(), tenant(), Recorder())
    assert {b.domain: b.facts() for b in plan.bundles} == seen


def test_decision_stores_bundles_and_explanation_shows_context(enterprise):
    enterprise.fixture(identity(), stamped())
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    view = enterprise.get(identity(), wid)
    assert len(view["decision"]["contextBundles"]) == 4
    marketing = next(c for c in view["explanation"]["context"] if c["domain"] == "Marketing")
    consent = next(f for f in marketing["fields"] if f["name"] == "emailConsent")
    assert consent["label"] == "Email consent" and consent["source"] == "Consent and preferences"
    assert consent["fresh"] is True and consent["definition"]
    assert marketing["blocked"] == []


def test_source_going_stale_after_planning_is_refused_before_execution(enterprise):
    enterprise.fixture(identity(), stamped())
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    enterprise.fixture(identity(), stamped(catalog=timedelta(hours=2)))
    view = enterprise.execute("tenant-demo", wid)
    actions = {a["domain"]: a for a in view["actions"]}
    assert actions["Commerce"]["state"] == "SUPPRESSED"
    assert actions["Commerce"]["reasonCode"] == "CONTEXT_SOURCE_STALE"
    assert actions["Marketing"]["state"] == "ACCEPTED"


def test_glossary_api(enterprise):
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
    with TestClient(app, headers={"Authorization": "Bearer " + token("viewer")}) as client:
        body = client.get("/v2/glossary").json()
    assert body["version"] == "glossary-v1"
    assert body["terms"]["critical_service_case"]["field"] == "severeCase"
    assert body["requiredSources"]["Commerce"] == ["service", "order", "catalog"]
