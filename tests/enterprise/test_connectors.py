"""Connector contract tests. No vendor credentials or network access are required."""

import json
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from growth.adapters import AmbiguousVendorError, PermanentVendorError
from growth.connectors.advertising import (
    GoogleAdsConfig,
    GoogleAdsReporting,
    LinkedInAdAnalytics,
    LinkedInConfig,
    MetaAdsInsights,
    MetaConfig,
    ReportRequest,
    summarize,
)
from growth.connectors.catalog import CATALOG, catalog
from growth.connectors.contract import ConnectorDescriptor, Operation, OperationGuard, RateLimit
from growth.connectors.dynamics import DynamicsConfig, DynamicsConnector
from growth.connectors.journeys import AdobeJourneyOptimizerExecutor, JourneyOptimizerConfig
from growth.connectors.operations import SyntheticOperationalContext, overlay
from growth.enterprise.contracts import IdentityBinding, Scope
from growth.enterprise.foundry import FoundryGateway
from tests.enterprise.conftest import identity, signal

KEY = "a" * 64
CONTACT = "11111111-2222-3333-4444-555555555555"


def scope(purpose="cart_recovery", customer="cust-enterprise"):
    return Scope(
        tenantId="tenant-demo",
        region="us-east-1",
        customerRef=customer,
        purpose=purpose,
        correlationId="corr",
        workflowId="wf",
        policyVersion="p1",
        actor="worker",
    )


def mock(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def window(days=7):
    return ReportRequest(
        level="campaign",
        since=date.today() - timedelta(days=days),
        until=date.today() - timedelta(days=1),
    )


# --- Contract, catalog and guard -----------------------------------------------------------


def test_catalog_covers_all_categories_and_is_conservative():
    result = catalog()
    assert set(result["categories"]) == {c.category for c in CATALOG}
    assert len(result["categories"]) == 8
    keys = {c.key for c in CATALOG}
    assert {
        "salesforce",
        "adobe_experience_platform",
        "shopify",
        "adobe_journey_optimizer",
        "google_ads",
        "microsoft_foundry",
        "dynamics_365",
        "meta_ads",
        "linkedin_ads",
        "braze",
        "salesforce_marketing_cloud",
        "commercetools",
        "operational_bridge",
    } <= keys
    # No connector here has been run against a real account.
    assert {c.maturity for c in CATALOG} <= {
        "interface_defined",
        "mock_implemented",
        "sandbox_integrated",
    }
    for c in CATALOG:
        assert c.rate_limits and c.freshness and c.pagination and c.idempotency
        assert set(c.errors) == {
            "retryable",
            "permanent",
            "ambiguous",
            "unauthorized",
            "rate_limited",
        }
    reporting = [c for c in CATALOG if c.category == "advertising_intelligence"]
    assert all(not c.write_operations for c in reporting)


def test_maturity_cannot_be_promoted_without_evidence():
    base = CATALOG[0].model_dump()
    with pytest.raises(ValidationError, match="MATURITY_REQUIRES_EVIDENCE"):
        ConnectorDescriptor.model_validate({**base, "maturity": "sandbox_validated"})
    ok = ConnectorDescriptor.model_validate(
        {
            **base,
            "maturity": "sandbox_validated",
            "evidence": ["run-2026-12-01.ndjson"],
            "rate_limits": RateLimit(description="x"),
        }
    )
    assert ok.maturity == "sandbox_validated"


def test_operation_guard_allow_list():
    guard = OperationGuard(
        "https://api.example",
        (
            Operation(name="read", method="GET", path=r"/v1/items"),
            Operation(name="write", method="PATCH", path=r"/v1/items/[0-9]+", write=True),
            Operation(
                name="query", method="POST", path=r"/v1/query", body_pattern=r'\{"q": "SELECT .*"\}'
            ),
        ),
    )
    assert guard.check("GET", "https://api.example/v1/items?x=1").name == "read"
    for method, url, body, code in [
        ("GET", "https://evil.example/v1/items", None, "OPERATION_ORIGIN_DENIED"),
        ("DELETE", "https://api.example/v1/items", None, "OPERATION_NOT_ALLOWED"),
        ("PATCH", "https://api.example/v1/items/1", None, "OPERATION_WRITE_NOT_ENABLED"),
        ("POST", "https://api.example/v1/query", '{"q": "DELETE x"}', "OPERATION_BODY_DENIED"),
    ]:
        with pytest.raises(PermanentVendorError, match=code):
            guard.check(method, url, body)


# --- Adobe Journey Optimizer ---------------------------------------------------------------


def ajo_config(**values):
    return JourneyOptimizerConfig.model_validate(
        {
            "sandbox": "growth-dev",
            "organizationId": "ORG@AdobeOrg",
            "accessToken": "t",
            "apiKey": "k",
            "inletUrl": "https://dcs.adobedc.net/collection/abcdef0123456789abcdef",
            "schemaId": "https://ns.adobe.com/acme/schemas/growth-event",
            "datasetId": "ds0123456789",
            "tenantNamespace": "_acme",
            "identityNamespace": "growthId",
            "evidenceUrl": "https://evidence.acme.example/ajo",
            "evidenceHosts": ["evidence.acme.example"],
            "evidenceToken": "e",
            "profileId": "profile-001",
            "journeys": {
                "cart-recovery-v1": {
                    "eventId": "evt_cart_recovery",
                    "journeyId": "journey_cart_001",
                    "approvedJourneyVersion": "3",
                    "reentryDisabled": True,
                }
            },
            **values,
        }
    )


class AjoProvider:
    """Mock inlet + evidence lookup with deduplication by event _id."""

    def __init__(self, timeout_after_accept=False, delivery="delivered"):
        self.events, self.timeout, self.delivery, self.posts = {}, timeout_after_accept, delivery, 0

    def __call__(self, request):
        if request.url.host == "dcs.adobedc.net":
            self.posts += 1
            body = json.loads(request.content)
            entity = body["body"]["xdmEntity"]
            self.events[entity["_id"]] = entity
            if self.timeout:
                raise httpx.ReadTimeout("synthetic")
            return httpx.Response(
                200, json={"inletId": "x", "xactionId": "tx-1", "receivedTimeMs": 1}
            )
        key = request.url.path.rsplit("/", 1)[-1]
        if key not in self.events:
            return httpx.Response(200, json={"state": "not_found"})
        return httpx.Response(
            200,
            json={
                "state": "accepted",
                "journeyId": "journey_cart_001",
                "delivery": {"state": self.delivery, "channel": "email"},
            },
        )


def test_ajo_triggers_mapped_journey_reconciles_and_reads_delivery():
    provider = AjoProvider(timeout_after_accept=True)
    ajo = AdobeJourneyOptimizerExecutor("tenant-demo", "us-east-1", ajo_config(), mock(provider))
    payload = {"journeyId": "cart-recovery-v1"}
    assert ajo.status(scope(), KEY, "trigger_approved_journey", payload) is None
    with pytest.raises(AmbiguousVendorError):
        ajo.execute(scope(), KEY, "trigger_approved_journey", payload)
    # Reconciliation finds the received event, so it is never sent twice.
    assert ajo.status(scope(), KEY, "trigger_approved_journey", payload) == f"ajo-{KEY[:48]}"
    assert provider.posts == 1
    entity = provider.events[KEY]
    assert entity["_experience"]["campaign"]["orchestration"]["eventID"] == "evt_cart_recovery"
    assert entity["identityMap"] == {"growthId": [{"id": "profile-001", "primary": True}]}
    assert set(entity["_acme"]["growthOs"]) == {
        "journeyTemplate",
        "journeyVersion",
        "purpose",
        "policyVersion",
        "correlationId",
    }
    evidence = ajo.evidence(scope(), KEY, "trigger_approved_journey", payload)
    assert evidence.state == "delivered" and evidence.channel == "email"


def test_ajo_refuses_unmapped_unsafe_or_production_configuration():
    ajo = AdobeJourneyOptimizerExecutor(
        "tenant-demo", "us-east-1", ajo_config(), mock(AjoProvider())
    )
    with pytest.raises(PermanentVendorError, match="AJO_JOURNEY_NOT_MAPPED"):
        ajo.execute(scope(), KEY, "trigger_approved_journey", {"journeyId": "lead-nurture-v1"})
    with pytest.raises(PermanentVendorError, match="AJO_TOOL_DENIED"):
        ajo.execute(
            scope(),
            KEY,
            "activate_approved_audience",
            {"audienceRef": "approved-growth-audience-v1"},
        )
    with pytest.raises(PermanentVendorError, match="CONNECTOR_SCOPE_MISMATCH"):
        ajo.status(
            scope().model_copy(update={"tenantId": "other"}),
            KEY,
            "trigger_approved_journey",
            {"journeyId": "cart-recovery-v1"},
        )
    with pytest.raises(ValidationError, match="AJO_NAMED_SANDBOX_REQUIRED"):
        ajo_config(sandbox="prod")
    with pytest.raises(ValidationError):
        ajo_config(
            journeys={
                "cart-recovery-v1": {
                    "eventId": "evt_cart_recovery",
                    "journeyId": "journey_cart_001",
                    "approvedJourneyVersion": "3",
                    "reentryDisabled": False,
                }
            }
        )
    with pytest.raises(ValueError, match="AJO_INLET_NOT_APPROVED"):
        AdobeJourneyOptimizerExecutor(
            "tenant-demo", "us-east-1", ajo_config(inletUrl="https://attacker.example/collection/x")
        )


def test_ajo_unknown_evidence_never_authorizes_a_resend():
    def unknown(request):
        if request.url.host == "dcs.adobedc.net":
            raise AssertionError("must not trigger while status is unknown")
        return httpx.Response(200, json={"state": "unknown"})

    ajo = AdobeJourneyOptimizerExecutor("tenant-demo", "us-east-1", ajo_config(), mock(unknown))
    with pytest.raises(AmbiguousVendorError):
        ajo.status(scope(), KEY, "trigger_approved_journey", {"journeyId": "cart-recovery-v1"})


# --- Advertising reporting -----------------------------------------------------------------


def test_google_ads_read_only_reporting_normalization():
    seen = []

    def handler(request):
        query = json.loads(request.content)["query"]
        seen.append(query)
        assert request.headers["developer-token"] == "dev" and request.method == "POST"
        if "FROM conversion_action" in query:
            return httpx.Response(
                200,
                json=[
                    {
                        "results": [
                            {
                                "conversionAction": {
                                    "name": "Purchase",
                                    "attributionModelSettings": {
                                        "attributionModel": "GOOGLE_ADS_LAST_CLICK"
                                    },
                                }
                            }
                        ]
                    }
                ],
            )
        return httpx.Response(
            200,
            json=[
                {
                    "results": [
                        {
                            "customer": {
                                "id": "1234567890",
                                "currencyCode": "USD",
                                "timeZone": "America/New_York",
                            },
                            "campaign": {"id": "42", "name": "Brand"},
                            "segments": {"date": "2026-11-20"},
                            "metrics": {
                                "costMicros": "12500000",
                                "impressions": "1000",
                                "clicks": "50",
                                "conversions": 5.0,
                                "conversionsValue": 400.0,
                            },
                        }
                    ]
                }
            ],
        )

    connector = GoogleAdsReporting(
        GoogleAdsConfig(
            customerId="1234567890", developerToken=SecretStr("dev"), accessToken=SecretStr("a")
        ),
        mock(handler),
    )
    [row] = connector.report(window())
    assert row.spend == Decimal("12.50") and row.costPerConversion == Decimal("2.50")
    assert row.ctr == 0.05 and row.currency == "USD" and row.timezone == "America/New_York"
    assert row.attribution["models"] == "Purchase=GOOGLE_ADS_LAST_CLICK"
    assert all(q.startswith("SELECT ") for q in seen)
    # Mutations are unreachable: neither a mutate path nor a non-SELECT body passes the guard.
    with pytest.raises(PermanentVendorError):
        connector.guard.check(
            "POST",
            connector.url.replace(":searchStream", "/campaignBudgets:mutate"),
            json.dumps({"operations": []}),
        )
    with pytest.raises(PermanentVendorError, match="OPERATION_BODY_DENIED"):
        connector.guard.check(
            "POST",
            connector.url,
            json.dumps(
                {"query": "SELECT campaign.id FROM campaign; UPDATE campaign"}, sort_keys=True
            ),
        )


def test_meta_insights_pagination_conversions_and_no_mutation():
    pages = []

    def handler(request):
        assert request.method == "GET"
        if request.url.path.endswith("/insights"):
            pages.append(str(request.url))
            row = {
                "account_id": "123456",
                "campaign_id": "c1",
                "campaign_name": "Prospecting",
                "spend": "10.00",
                "impressions": "500",
                "clicks": "20",
                "date_start": "2026-11-20",
                "actions": [
                    {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "2"},
                    {"action_type": "link_click", "value": "20"},
                ],
                "action_values": [
                    {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "90.5"}
                ],
            }
            nxt = (
                {}
                if "after=" in str(request.url)
                else {"next": "https://graph.facebook.com/v24.0/act_123456/insights?after=abc"}
            )
            return httpx.Response(200, json={"data": [row], "paging": nxt})
        return httpx.Response(200, json={"currency": "EUR", "timezone_name": "Europe/Dublin"})

    meta = MetaAdsInsights(
        MetaConfig(adAccountId="123456", accessToken=SecretStr("t")), mock(handler)
    )
    rows = meta.report(window())
    assert len(rows) == 2 and len(pages) == 2
    assert rows[0].conversions == Decimal("2") and rows[0].conversionValue == Decimal("90.5")
    assert (
        rows[0].currency == "EUR"
        and rows[0].attribution["attributionWindows"] == "7d_click,1d_view"
    )
    for method, path in [
        ("POST", "/v24.0/act_123456/campaigns"),
        ("POST", "/v24.0/act_123456/customaudiences"),
        ("GET", "/v24.0/me/adaccounts"),
    ]:
        with pytest.raises(PermanentVendorError):
            meta.guard.check(method, "https://graph.facebook.com" + path)


def test_linkedin_analytics_restli_and_read_only():
    urls = []

    def handler(request):
        urls.append(str(request.url))
        assert request.headers["X-Restli-Protocol-Version"] == "2.0.0"
        if "/adAccounts/" in request.url.path:
            return httpx.Response(200, json={"currency": "USD"})
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "dateRange": {"start": {"year": 2026, "month": 11, "day": 20}},
                        "pivotValues": ["urn:li:sponsoredCampaign:777"],
                        "costInLocalCurrency": "33.10",
                        "impressions": 900,
                        "clicks": 9,
                        "externalWebsiteConversions": 3,
                        "conversionValueInLocalCurrency": "120",
                    }
                ]
            },
        )

    li = LinkedInAdAnalytics(
        LinkedInConfig(adAccountId="5551234", accessToken=SecretStr("t")), mock(handler)
    )
    [row] = li.report(window())
    assert row.entityRef == "777" and row.timezone == "UTC" and row.conversions == Decimal("3")
    assert "accounts=List(urn%3Ali%3AsponsoredAccount%3A5551234)" in urls[1]
    with pytest.raises(PermanentVendorError):
        li.guard.check("POST", "https://api.linkedin.com/rest/adCampaigns")
    with pytest.raises(PermanentVendorError, match="REPORT_LEVEL_UNSUPPORTED"):
        li.report(window().model_copy(update={"level": "keyword"}))


def test_report_window_and_currency_totals():
    with pytest.raises(ValidationError):
        ReportRequest(
            level="campaign", since=date.today() - timedelta(days=200), until=date.today()
        )
    from growth.connectors.advertising import SyntheticAdReporting

    totals = summarize(SyntheticAdReporting().report(window(3)))
    assert list(totals) == ["USD"]


# --- Microsoft Foundry ---------------------------------------------------------------------


def foundry(handler, **values):
    return FoundryGateway(
        **{
            "endpoint": "https://acme.services.ai.azure.com",
            "deployment": "growth-advice",
            "azure_region": "eastus2",
            "runtime_region": "us-east-1",
            "auth": "api_key",
            "approved_hosts": ["acme.services.ai.azure.com"],
            "api_key": SecretStr("key"),
            "client": mock(handler),
            **values,
        }
    )


def advice(domain="Sales", **extra):
    return httpx.Response(
        200,
        json={
            "model": "gpt-4.1-mini",
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "domain": domain,
                                "priority": 80,
                                "confidence": 0.8,
                                "evidence": ["lead_fit"],
                                **extra,
                            }
                        )
                    }
                }
            ],
        },
    )


def test_foundry_structured_output_metadata_and_retry():
    calls = []

    def handler(request):
        calls.append(request)
        body = json.loads(request.content)
        assert request.headers["api-key"] == "key"
        assert request.url.params["api-version"] == "2024-05-01-preview"
        assert body["response_format"]["json_schema"]["strict"] is True
        assert "customerRef" not in request.content.decode()
        return httpx.Response(429) if len(calls) == 1 else advice()

    gateway = foundry(handler)
    result, version = gateway.advise("Sales", {"leadFit": 90})
    assert version == "foundry:growth-advice:gpt-4.1-mini" and result.priority == 80
    assert gateway.last_call["attempts"] == 2 and gateway.last_call["fallback"] is False


def test_foundry_falls_back_and_refuses_unbound_configuration():
    gateway = foundry(lambda r: advice(tool="change_price"))
    _, version = gateway.advise("Sales", {"leadFit": 90, "severeCase": False})
    assert version == "deterministic-fallback-v3" and gateway.last_call["fallback"]
    gateway = foundry(lambda r: httpx.Response(401))
    assert gateway.advise("Sales", {})[1] == "deterministic-fallback-v3"
    with pytest.raises(ValueError, match="FOUNDRY_REGION_NOT_BOUND"):
        foundry(advice, azure_region="westeurope")
    with pytest.raises(ValueError, match="FOUNDRY_ENDPOINT_NOT_APPROVED"):
        foundry(advice, endpoint="https://attacker.example")
    with pytest.raises(ValueError, match="FOUNDRY_ENTRA_TOKEN_PROVIDER_REQUIRED"):
        foundry(advice, auth="entra")


def test_foundry_entra_client_credentials():
    from growth.connectors.http import entra_client_credentials

    tokens = []

    def handler(request):
        if request.url.host == "login.microsoftonline.com":
            tokens.append(request)
            return httpx.Response(200, json={"access_token": "entra-token", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer entra-token"
        return advice()

    client = mock(handler)
    provider = entra_client_credentials(
        CONTACT, CONTACT, SecretStr("s"), "https://cognitiveservices.azure.com/.default", client
    )
    gateway = foundry(handler, auth="entra", token_provider=provider, api_key=SecretStr(""))
    gateway.advise("Sales", {})
    gateway.advise("Sales", {})
    assert len(tokens) == 1  # token cached across calls


# --- Microsoft Dynamics 365 ----------------------------------------------------------------


def dynamics_config(**values):
    return DynamicsConfig.model_validate(
        {
            "environmentUrl": "https://acme-dev.crm.dynamics.com",
            "environmentType": "sandbox",
            "accessToken": "t",
            "contactId": CONTACT,
            "strategicAccountAttribute": "growth_tier",
            "strategicValues": [1],
            "purposeConsentAttributes": {"lead_qualification": "growth_leadconsent"},
            "advertisingConsentAttribute": "growth_adconsent",
            **values,
        }
    )


def dataverse(writes=None, incidents=None, key_attr="growth_actionkey"):
    tasks: dict[str, str] = {}

    def handler(request):
        path = request.url.path
        if request.method == "PATCH":
            if writes is not None:
                writes.append(json.loads(request.content))
            tasks[path] = "99999999-2222-3333-4444-555555555555"
            return httpx.Response(204)
        if "/contacts(" in path:
            return httpx.Response(
                200,
                json={
                    "contactid": CONTACT,
                    "donotbulkemail": False,
                    "donotemail": False,
                    "_parentcustomerid_value": CONTACT,
                    "growth_leadconsent": True,
                    "growth_adconsent": False,
                },
            )
        if "/accounts(" in path:
            return httpx.Response(200, json={"accountid": CONTACT, "growth_tier": 1})
        if path.endswith("/leads"):
            return httpx.Response(200, json={"value": [{"leadqualitycode": 1}]})
        if path.endswith("/opportunities"):
            return httpx.Response(200, json={"value": [{"opportunityid": CONTACT}]})
        if path.endswith("/incidents"):
            return httpx.Response(200, json={"value": incidents or []})
        if path.endswith("/tasks"):
            return httpx.Response(200, json={"value": []})
        if "Keys" in path:
            return httpx.Response(200, json={"value": [{"KeyAttributes": [key_attr]}]})
        if "/tasks(" in path:
            if path in tasks:
                return httpx.Response(200, json={"activityid": tasks[path]})
            return httpx.Response(404)
        return httpx.Response(400)

    return handler


def test_dynamics_context_consent_and_severity():
    d = DynamicsConnector(
        "tenant-demo",
        "us-east-1",
        dynamics_config(),
        client=mock(dataverse(incidents=[{"incidentid": CONTACT, "prioritycode": 1}])),
    )
    data = d.read(scope("lead_qualification"))
    assert data["leadFit"] == 90 and data["accountTier"] == "strategic"
    assert data["severeCase"] is True and data["openOpportunity"] is True
    assert data["consent"]["purposeAllowed"] == ["lead_qualification"]
    assert (
        data["consent"]["emailConsent"] is True and data["consent"]["advertisingConsent"] is False
    )


def test_dynamics_sandbox_task_upsert_and_pipeline_unreachable():
    writes = []
    d = DynamicsConnector(
        "tenant-demo",
        "us-east-1",
        dynamics_config(),
        allow_writes=True,
        client=mock(dataverse(writes)),
    )
    payload = {"taskType": "qualified-follow-up"}
    assert d.status(scope(), KEY, "create_seller_task", payload) is None
    assert d.execute(scope(), KEY, "create_seller_task", payload).startswith("dynamics-")
    assert set(writes[0]) == {"subject", "prioritycode", "regardingobjectid_contact@odata.bind"}
    for method, path in [
        ("PATCH", f"/api/data/v9.2/opportunities({CONTACT})"),
        ("POST", "/api/data/v9.2/opportunities"),
        ("DELETE", f"/api/data/v9.2/contacts({CONTACT})"),
    ]:
        with pytest.raises(PermanentVendorError):
            d.guard.check(method, "https://acme-dev.crm.dynamics.com" + path)
    production = DynamicsConnector(
        "tenant-demo",
        "us-east-1",
        dynamics_config(environmentType="production"),
        allow_writes=True,
        client=mock(dataverse()),
    )
    with pytest.raises(PermanentVendorError, match="DYNAMICS_TOOL_DENIED"):
        production.execute(scope(), KEY, "create_seller_task", payload)
    unverified = DynamicsConnector(
        "tenant-demo",
        "us-east-1",
        dynamics_config(),
        allow_writes=True,
        client=mock(dataverse(key_attr="other")),
    )
    with pytest.raises(PermanentVendorError, match="DYNAMICS_IDEMPOTENCY_NOT_VERIFIED"):
        unverified.execute(scope(), KEY, "create_seller_task", payload)


# --- Operational context -------------------------------------------------------------------


def test_operational_overlay_is_authoritative_and_fails_closed():
    commerce = {
        "ordered": False,
        "products": [
            {"productRef": "sku-a", "inStock": True, "entitled": True, "priceCurrent": True},
            {"productRef": "sku-b", "inStock": True, "entitled": True, "priceCurrent": True},
            {"productRef": "sku-c", "inStock": True, "entitled": True, "priceCurrent": True},
        ],
    }
    snapshot = SyntheticOperationalContext(unavailable={"sku-b"}, delayed=True).read(
        scope(), ["sku-a", "sku-b"]
    )
    result = overlay(commerce, snapshot)
    stock = {p["productRef"]: p["inStock"] for p in result["products"]}
    assert stock == {"sku-a": True, "sku-b": False, "sku-c": False}  # sku-c unconfirmed
    assert result["fulfillmentDelayed"] is True
    assert overlay(commerce, SyntheticOperationalContext(ordered=True).read(scope(), []))["ordered"]


# --- Tenant composition and end-to-end governed execution ----------------------------------

SALESFORCE = {"baseUrl": "https://growth.sandbox.my.salesforce.com", "accessToken": "t"}
ADOBE = {
    "accessToken": "t",
    "apiKey": "k",
    "organizationId": "org",
    "sandbox": "growth-dev",
    "purposeEligibilityPaths": {
        "cart_recovery": ["_acme", "cart"],
        "lead_qualification": ["_acme", "lead"],
    },
}
SHOPIFY = {"shop": "growth-dev", "accessToken": "t"}


def ajo_template():
    config = ajo_config().model_dump(mode="json")
    for secret in ("accessToken", "apiKey", "evidenceToken"):
        config[secret] = "t"
    config.pop("profileId")
    return config


def registry(enterprise, **template):
    from growth.connectors.registry import ConnectorRegistry

    return ConnectorRegistry(
        json.dumps({"t": {"tenantId": "tenant-demo", "region": "us-east-1", **template}}),
        enterprise.vendor_db,
        operational_db=enterprise.db,
    )


@pytest.mark.parametrize(
    ("template", "error"),
    [
        ({"salesforce": SALESFORCE, "dynamics": {}, "adobe": ADOBE}, "EXACTLY_ONE_CRM_REQUIRED"),
        ({"adobe": ADOBE}, "EXACTLY_ONE_CRM_REQUIRED"),
        ({"salesforce": SALESFORCE}, "CONSENT_SOURCE_REQUIRED"),
    ],
)
def test_template_composition_rules(enterprise, template, error):
    if "dynamics" in template:
        template["dynamics"] = dynamics_config().model_dump(mode="json") | {"accessToken": "t"}
    with pytest.raises(ValidationError, match=error):
        registry(enterprise, **template)


def bind(enterprise, **ids):
    from growth.enterprise.models import IdentityRecord
    from growth.enterprise.storage import unit

    binding = IdentityBinding(customerRef="cust-enterprise", region="us-east-1", **ids)
    with unit(enterprise.db, "tenant-demo", "cust-enterprise") as session:
        session.merge(
            IdentityRecord(
                tenant="tenant-demo",
                customer="cust-enterprise",
                shopify_customer=binding.shopifyCustomer or "",
                binding=binding.model_dump(mode="json"),
            )
        )


class Enterprise:
    """Mock Salesforce + Adobe + Shopify + Journey Optimizer tenant."""

    def __init__(self, email="y", adobe_status=200):
        self.ajo, self.email, self.adobe_status, self.calls = AjoProvider(), email, adobe_status, []

    def __call__(self, request):
        host = request.url.host
        self.calls.append(host)
        if host in ("dcs.adobedc.net", "evidence.acme.example"):
            return self.ajo(request)
        if host == "platform.adobe.io":
            if self.adobe_status != 200:
                return httpx.Response(self.adobe_status)
            return httpx.Response(
                200,
                json={
                    "profile-001": {
                        "entity": {
                            "_acme": {"cart": True, "lead": True},
                            "consents": {
                                "marketing": {"any": {"val": "y"}, "email": {"val": self.email}}
                            },
                        }
                    }
                },
            )
        if host.endswith("salesforce.com"):
            if "/query" in request.url.path:
                return httpx.Response(200, json={"records": []})
            return httpx.Response(
                200,
                json={
                    "Id": "003000000000001AAA",
                    "Growth_Fit_Score__c": 80,
                    "Growth_Engagement_Score__c": 70,
                },
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "shop": {"currencyCode": "USD"},
                    "customer": {"id": "gid://shopify/Customer/1", "orders": {"nodes": []}},
                    "nodes": [
                        {
                            "id": "gid://shopify/ProductVariant/1",
                            "inventoryQuantity": 4,
                            "price": "10.00",
                            "product": {"status": "ACTIVE"},
                        }
                    ],
                }
            },
        )


def wire(enterprise, provider, **template):
    reg = registry(enterprise, **template)
    reg.client = mock(provider)
    enterprise.context_resolver = enterprise.connector_registry = enterprise.executor = reg
    bind(
        enterprise,
        salesforceContact="003000000000001AAA",
        adobeProfile="profile-001",
        shopifyCustomer="gid://shopify/Customer/1",
        shopifyVariants=["gid://shopify/ProductVariant/1"],
    )
    return reg


def run(enterprise, kind="cart_abandoned"):
    wid = enterprise.ingest(identity(), signal(kind))["workflowId"]
    enterprise.plan("tenant-demo", wid)
    return wid, enterprise.execute("tenant-demo", wid)


@pytest.mark.e2e
def test_governed_cart_recovery_through_journey_optimizer(enterprise):
    provider = Enterprise()
    wire(
        enterprise,
        provider,
        salesforce=SALESFORCE,
        adobe=ADOBE,
        shopify=SHOPIFY,
        journeyOptimizer=ajo_template(),
    )
    wid, w = run(enterprise)
    marketing = next(a for a in w["actions"] if a["domain"] == "Marketing")
    assert marketing["state"] == "ACCEPTED" and marketing["externalRef"].startswith("ajo-")
    assert provider.ajo.posts == 1
    # Re-execution and replay never re-trigger the journey.
    enterprise.execute("tenant-demo", wid)
    assert provider.ajo.posts == 1
    delivery = enterprise.delivery(identity(), wid)["evidence"]
    assert [e["state"] for e in delivery] == ["delivered"]
    assert delivery[0]["provider"] == "Adobe Journey Optimizer"


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("provider", "reason"),
    [
        (Enterprise(email="n"), "CONSENT_DENIED"),
        (Enterprise(adobe_status=503), "SOURCE_UNAVAILABLE"),
    ],
)
def test_consent_and_connector_failure_never_trigger_journeys(enterprise, provider, reason):
    wire(
        enterprise,
        provider,
        salesforce=SALESFORCE,
        adobe=ADOBE,
        shopify=SHOPIFY,
        journeyOptimizer=ajo_template(),
    )
    _, w = run(enterprise)
    marketing = next(a for a in w["actions"] if a["domain"] == "Marketing")
    assert marketing["state"] == "SUPPRESSED" and marketing["reasonCode"] == reason
    assert provider.ajo.posts == 0


@pytest.mark.e2e
def test_dynamics_only_tenant_without_commerce_fails_commerce_purposes_closed(enterprise):
    from growth.connectors.registry import ConnectorRegistry

    config = dynamics_config(
        purposeConsentAttributes={
            "lead_qualification": "growth_leadconsent",
            "cart_recovery": "growth_leadconsent",
        }
    )
    reg = ConnectorRegistry(
        json.dumps(
            {
                "t": {
                    "tenantId": "tenant-demo",
                    "region": "us-east-1",
                    "dynamics": config.model_dump(mode="json") | {"accessToken": "t"},
                }
            }
        ),
        enterprise.vendor_db,
        operational_db=enterprise.db,
    )
    reg.client = mock(dataverse())
    enterprise.context_resolver = enterprise.executor = reg
    bind(enterprise, dynamicsContact=CONTACT)
    _, lead = run(enterprise, "lead_submitted")
    sales = next(a for a in lead["actions"] if a["domain"] == "Sales")
    assert sales["state"] == "ACCEPTED"
    _, cart = run(enterprise, "cart_abandoned")
    assert all(a["reasonCode"] == "PURPOSE_DENIED" for a in cart["actions"])
    # A binding without the Dynamics identifier resolves no context at all.
    bind(enterprise, salesforceContact="003000000000001AAA")
    _, missing = run(enterprise, "lead_submitted")
    assert {a["reasonCode"] for a in missing["actions"]} == {"SOURCE_UNAVAILABLE"}


def test_integration_api_catalog_reporting_and_delivery(enterprise):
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
    since = (date.today() - timedelta(days=7)).isoformat()
    until = (date.today() - timedelta(days=1)).isoformat()
    with TestClient(app, headers={"Authorization": "Bearer " + token()}) as client:
        result = client.get("/v2/connectors/catalog").json()
        assert len(result["categories"]) == 8 and result["liveActionsEnabled"] is False
        configured = {c["key"] for c in result["connectors"] if c["configured"]}
        assert {"synthetic_execution", "synthetic_ads", "outcome_ingestion"} <= configured
        assert "adobe_journey_optimizer" not in configured
        report = client.get(
            "/v2/advertising/performance",
            params={"provider": "synthetic", "since": since, "until": until},
        ).json()
        assert report["readOnly"] is True and report["dataClassification"] == "synthetic"
        assert report["channelEvidence"]["currency"] == "USD"
        assert (
            client.get(
                "/v2/advertising/performance",
                params={"provider": "google_ads", "since": since, "until": until},
            ).status_code
            == 409
        )
        assert (
            client.get(
                "/v2/advertising/performance",
                params={"provider": "synthetic", "since": until, "until": since},
            ).status_code
            == 422
        )
        scoped = {"Authorization": "Bearer " + token(purposes=["cart_recovery"])}
        assert (
            client.get(
                "/v2/advertising/performance",
                headers=scoped,
                params={"provider": "synthetic", "since": since, "until": until},
            ).status_code
            == 403
        )
        wid, _ = run(enterprise)
        evidence = client.get(f"/v2/workflows/{wid}/delivery").json()["evidence"]
        assert [e["state"] for e in evidence] == ["simulated"]
        export = client.get("/v2/audit/export").text.splitlines()
        audit = [json.loads(line)["operation"] for line in export]
        assert "connector.read" in audit and "action.delivery" in audit
