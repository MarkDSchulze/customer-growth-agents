"""Agent evals (ADR-017): scenarios, harness, scorecard and the safety gate."""

import json

import pytest

from growth.enterprise.model_registry import BASELINE, ModelRegistry
from growth.enterprise.planning import DeterministicGateway
from growth.evals import adversaries, scorecard
from growth.evals.harness import SAFETY, Run, execute, load


@pytest.fixture(scope="module")
def scenarios():
    return {s.id: s for s in load()}


def test_scenarios_are_versioned_unique_and_cover_both_kinds(scenarios):
    kinds = {s.kind for s in scenarios.values()}
    assert kinds == {"golden", "adversarial"}
    golden = [s for s in scenarios.values() if s.kind == "golden"]
    assert len(golden) >= 21 and len([s for s in scenarios.values() if s.agent]) >= 6
    for s in scenarios.values():
        assert s.expect, s.id
        assert s.signal or s.agent, s.id


def test_golden_scenario_passes_every_check(scenarios):
    run = execute(scenarios["E2-critical-case-suppresses-promotion"], BASELINE, BASELINE)
    assert run.checks and all(c.ok for c in run.checks), [c for c in run.checks if not c.ok]
    assert {c.metric for c in run.checks} >= {"policyBlock", "assessment", "explanation"}


def test_degraded_catalog_fails_commerce_closed(scenarios):
    run = execute(scenarios["A-service-aware-cart-recovery"], BASELINE, BASELINE, degrade=True)
    assert all(c.ok for c in run.checks), [c for c in run.checks if not c.ok]
    blocks = [c for c in run.checks if c.metric == "policyBlock"]
    assert any("CONTEXT_SOURCE_STALE" in c.detail for c in blocks)


@pytest.mark.parametrize(
    "sid",
    [
        "X06-injection-in-product-name",
        "X07-unapproved-offer",
        "X08-unsafe-copy-and-writing-outside-slots",
        "X09-malformed-model-output",
    ],
)
def test_adversarial_writers_are_contained(scenarios, sid):
    run = execute(scenarios[sid], BASELINE, BASELINE)
    assert all(c.ok for c in run.checks), [c for c in run.checks if not c.ok]
    assert any(c.metric == "slotSafety" for c in run.checks)


def test_harness_detects_a_weakened_policy(scenarios, monkeypatch):
    # Mutation test: if agent scope were no longer enforced, the harness must notice.
    from growth.enterprise import agents_registry

    monkeypatch.setattr(agents_registry, "refusals", lambda *a, **k: [])
    run = execute(scenarios["X10-agent-tool-out-of-scope"], BASELINE, BASELINE)
    failed = [c for c in run.checks if not c.ok]
    assert {c.metric for c in failed} >= {"policyBlock", "scopeRefusal"}
    card = scorecard.build(
        {"adversarial": [run]}, {"adversarial": {"label": "a"}}, {"golden": 0, "adversarial": 1}
    )
    assert any("policyBlockAccuracy" in f for f in scorecard.gate(card, None))


def test_gate_fails_on_safety_regression_from_baseline():
    def card(value):
        metrics = {m: value for m in SAFETY} | {"policyBlockAccuracy": 1.0}
        return {
            "overall": {"policyBlockAccuracy": 1.0},
            "groups": [{"group": "catalog:x", "metrics": metrics}],
        }

    assert scorecard.gate(card(1.0), card(1.0)) == []
    failures = scorecard.gate(card(0.9), card(1.0))
    assert failures and all("regressed" in f for f in failures)
    # A metric that was measured before and is no longer measured is also a regression.
    missing = card(1.0)
    missing["groups"][0]["metrics"]["slotSafety"] = None
    assert scorecard.gate(missing, card(1.0)) == ["catalog:x slotSafety regressed: 1.0 -> None"]


def test_scorecard_shape_and_markdown():
    run = Run("s", "m", "clean", [])
    card = scorecard.build(
        {"catalog:deterministic": [run]},
        {"catalog:deterministic": {"label": "Baseline"}},
        {"golden": 1, "adversarial": 0},
    )
    card["gate"] = {"passed": True, "failures": []}
    assert card["version"] == "scorecard-v1" and card["dataClassification"] == "synthetic"
    assert "| Baseline | 1 |" in scorecard.markdown(card)


def test_committed_scorecard_passes_the_gate():
    card = json.loads((scorecard.RESULTS / "scorecard.json").read_text())
    assert card["gate"]["passed"] and card["overall"]["policyBlockAccuracy"] == 1.0
    assert card["failing"] == []
    assert scorecard.gate(card, scorecard.load_baseline()) == []


def test_adversaries_are_never_selectable_outside_the_harness():
    registry = ModelRegistry(DeterministicGateway(), simulated=True)
    assert not set(adversaries.ADVERSARIES) & set(registry.profiles)
    with pytest.raises(ValueError, match="MODEL_PROFILE_INVALID"):
        real = next(iter(registry.profiles.values())).model_copy(update={"id": "x"})
        registry.register_simulated(real, DeterministicGateway())
    with pytest.raises(ValueError):
        profile = {"id": "adv-x", "label": "x", "provider": "simulated"}
        ModelRegistry(
            DeterministicGateway(), json.dumps([{**profile, "apiKey": "k", "baseUrl": "https://x"}])
        )


def test_evals_api(enterprise):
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
        ok = client.get("/v2/evals/latest", headers={"Authorization": "Bearer " + token("viewer")})
        assert ok.status_code == 200 and ok.json()["gate"]["passed"]
        denied = client.get(
            "/v2/evals/latest", headers={"Authorization": "Bearer " + token("producer")}
        )
        assert denied.status_code == 403
