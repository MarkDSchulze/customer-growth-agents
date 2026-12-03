"""Tenant model choice for reasoning and message content (ADR-013)."""

import json

import pytest

from growth.engine import DomainError
from growth.enterprise.contracts import Advice, ModelSelection, Product
from growth.enterprise.model_registry import BASELINE, PLATFORM_DEFAULT, ModelRegistry
from growth.enterprise.planning import DeterministicGateway
from tests.enterprise.conftest import context, identity, signal

PROFILES = [
    {
        "id": "frontier-us",
        "label": "Frontier model (US)",
        "provider": "openai_compatible",
        "model": "frontier-1",
        "region": "us-east-1",
        "tier": "frontier",
        "inputPricePerMTok": "5.00",
        "outputPricePerMTok": "25.00",
        "baseUrl": "https://models.example/v1",
        "apiKey": "synthetic-model-credential",
    },
    {
        "id": "efficient-us",
        "label": "Efficient model (US)",
        "provider": "openai_compatible",
        "model": "efficient-1",
        "region": "us-east-1",
        "tier": "efficient",
        "uses": ["content"],
        "baseUrl": "https://models.example/v1",
        "apiKey": "synthetic-model-credential",
    },
]


def registry(profiles=PROFILES):
    return ModelRegistry(DeterministicGateway(), json.dumps(profiles), "us-east-1")


def test_catalog_lists_baseline_platform_default_and_operator_profiles_without_secrets():
    catalog = registry().catalog()
    assert [p["id"] for p in catalog] == [BASELINE, PLATFORM_DEFAULT, "frontier-us", "efficient-us"]
    text = json.dumps(catalog)
    assert "synthetic-model-credential" not in text and "models.example" not in text
    assert catalog[2]["tier"] == "frontier" and catalog[2]["outputPricePerMTok"] == "25.00"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"region": "eu-west-1"}, "MODEL_REGION_NOT_BOUND"),
        ({"apiKey": ""}, "MODEL_PROFILE_CREDENTIALS_REQUIRED"),
        ({"id": BASELINE}, "MODEL_PROFILE_INVALID"),
    ],
)
def test_operator_profiles_are_validated(change, error):
    with pytest.raises(ValueError, match=error):
        registry([{**PROFILES[0], **change}])


def test_use_restrictions_and_unknown_profiles():
    models = registry()
    assert models.allowed("frontier-us", "reasoning") and models.allowed("efficient-us", "content")
    assert not models.allowed("efficient-us", "reasoning")
    assert isinstance(models.gateway("removed-profile"), DeterministicGateway)


class Recorder:
    def __init__(self, name):
        self.name, self.calls = name, []

    def advise(self, domain, facts):
        self.calls.append(("advise", domain))
        advice, _ = DeterministicGateway().advise(domain, facts)
        return Advice.model_validate(advice.model_dump()), self.name

    def personalize(self, template_id, brief):
        self.calls.append(("personalize", template_id))
        return {"opening": "Your cart is right where you left it."}, self.name


def test_tenant_selection_routes_reasoning_and_content_to_chosen_models(enterprise):
    enterprise.models = registry()
    reasoning, content = Recorder("frontier-1"), Recorder("efficient-1")
    enterprise.models._gateways.update({"frontier-us": reasoning, "efficient-us": content})
    enterprise.select_models(
        identity(), ModelSelection(reasoningModel="frontier-us", contentModel="efficient-us")
    )
    tent = Product(productRef="sku-basecamp-tent-4p", inStock=True).model_dump()
    enterprise.fixture(identity(), context(products=[tent]))
    wid = enterprise.ingest(identity(), signal("cart_abandoned"))["workflowId"]
    decision = enterprise.plan("tenant-demo", wid)
    assert {a["modelVersion"] for a in decision["agents"]} == {"frontier-1"}
    assert all(kind == "advise" for kind, _ in reasoning.calls)
    assert content.calls == [("personalize", "cart-recovery-v1")]
    journey = next(c for c in decision["candidates"] if c["tool"] == "trigger_approved_journey")
    assert journey["message"]["source"] == "model:efficient-1"


def test_selection_rejects_unapproved_or_misused_profiles(enterprise):
    enterprise.models = registry()
    for selection in (
        ModelSelection(reasoningModel="unknown", contentModel=BASELINE),
        ModelSelection(reasoningModel="efficient-us", contentModel=BASELINE),
    ):
        with pytest.raises(DomainError, match="MODEL_NOT_APPROVED"):
            enterprise.select_models(identity(), selection)


def test_selection_is_audited_and_survives_reprovisioning_rules(enterprise):
    from sqlalchemy import select

    from growth.enterprise.models import Journal
    from growth.enterprise.storage import unit

    enterprise.models = registry()
    enterprise.select_models(
        identity(), ModelSelection(reasoningModel=BASELINE, contentModel="frontier-us")
    )
    with unit(enterprise.db, "tenant-demo") as session:
        ops = [j.operation for j in session.scalars(select(Journal))]
        config = enterprise.config(session, "tenant-demo", "us-east-1")
    assert "tenant.models" in ops and config.contentModel == "frontier-us"
