"""Tenant connector composition, identity resolution and execution routing.

A tenant template composes optional providers per category:

* exactly one CRM/service system: Salesforce **or** Dynamics 365 (never both);
* a consent source: Adobe Experience Platform, or Dynamics 365 consent attributes;
* optional storefront commerce (Shopify) and optional authoritative ERP/OMS/PIM bridge;
* optional marketing journey execution (Adobe Journey Optimizer, which needs an AEP identity).

Failures anywhere fail closed: the resolved context marks sources unavailable, and the
deterministic gateway suppresses consequential actions. Purposes that need commerce data are
removed when no commerce or operational source is configured.
"""

import json
from datetime import datetime
from typing import Any

import httpx
from pydantic import model_validator
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from growth.adapters import AmbiguousVendorError, PermanentVendorError, RetryableVendorError
from growth.connectors.dynamics import DynamicsConfig, DynamicsConnector
from growth.connectors.journeys import (
    AdobeJourneyOptimizerExecutor,
    DeliveryEvidence,
    JourneyOptimizerConfig,
    simulated_evidence,
)
from growth.connectors.operations import (
    HttpOperationalContext,
    OperationalBridgeConfig,
    overlay,
)
from growth.connectors.vendors import (
    AdobeConfig,
    AdobeProfileConnector,
    SalesforceConfig,
    SalesforceConnector,
    ShopifyConfig,
    ShopifyConnector,
    verify_shopify_webhook,
)
from growth.contracts import DTO, Ref
from growth.db import now
from growth.enterprise.contracts import CustomerContext, IdentityBinding, Region, Scope, Tool
from growth.enterprise.execution import Executor, SyntheticExecutor
from growth.enterprise.models import IdentityRecord
from growth.enterprise.storage import digest

COMMERCE_PURPOSES = {"cart_recovery", "commerce_personalization"}
TASK_TOOLS = ("create_seller_task", "create_service_recovery_task")
ACTIVATION_REQUIREMENT = "Approved idempotent bridge with delivery confirmation"
SOURCE_ERRORS = (
    httpx.HTTPError,
    ValueError,
    KeyError,
    TypeError,
    PermanentVendorError,
    RetryableVendorError,
    AmbiguousVendorError,
)
PLACEHOLDERS = {
    "salesforce": ("contactId", "003000000000001AAA"),
    "dynamics": ("contactId", "00000000-0000-0000-0000-000000000001"),
    "adobe": ("profileId", "configuration-validation"),
    "shopify": ("customerId", "gid://shopify/Customer/1"),
    "journeyOptimizer": ("profileId", "configuration-validation"),
}


class ConnectorTemplate(DTO):
    tenantId: Ref
    region: Region
    salesforce: SalesforceConfig | None = None
    dynamics: DynamicsConfig | None = None
    adobe: AdobeConfig | None = None
    shopify: ShopifyConfig | None = None
    journeyOptimizer: JourneyOptimizerConfig | None = None
    operations: OperationalBridgeConfig | None = None
    allowSandboxTaskWrites: bool = False

    @model_validator(mode="after")
    def composition(self) -> "ConnectorTemplate":
        if (self.salesforce is None) == (self.dynamics is None):
            raise ValueError("EXACTLY_ONE_CRM_REQUIRED")
        if self.adobe is None and not (self.dynamics and self.dynamics.purposeConsentAttributes):
            raise ValueError("CONSENT_SOURCE_REQUIRED")
        if self.journeyOptimizer is not None and self.adobe is None:
            raise ValueError("JOURNEY_OPTIMIZER_REQUIRES_AEP_IDENTITY")
        return self

    def providers(self) -> dict[str, bool]:
        return {
            "salesforce": self.salesforce is not None,
            "dynamics_365": self.dynamics is not None,
            "adobe_experience_platform": self.adobe is not None,
            "shopify": self.shopify is not None,
            "adobe_journey_optimizer": self.journeyOptimizer is not None,
            "operational_bridge": self.operations is not None,
        }


class ConnectorProfile(ConnectorTemplate):
    customerRef: Ref


def _with(config: Any, field: str, value: Any) -> Any:
    return None if config is None else config.model_copy(update={field: value})


class ConnectorRegistry:
    """Tenant credentials and customer identity bindings have separate lifecycles and storage."""

    def __init__(
        self,
        profiles_json: str,
        vendor_db: Engine,
        fallback: Executor | None = None,
        operational_db: Engine | None = None,
        region: str = "us-east-1",
    ):
        entries = json.loads(profiles_json)
        if not isinstance(entries, dict):
            raise ValueError("CONNECTOR_PROFILES_INVALID")
        self.db = operational_db
        self.profiles: dict[tuple[str, str], ConnectorProfile] = {}
        self.templates: dict[str, ConnectorTemplate] = {}
        self.client = httpx.Client(timeout=5, follow_redirects=False)
        self.synthetic: Executor = fallback or SyntheticExecutor(vendor_db)
        for raw in entries.values():
            config = (
                ConnectorProfile.model_validate(raw)
                if "customerRef" in raw
                else ConnectorTemplate.model_validate(raw)
            )
            if config.region != region:
                raise ValueError("CONNECTOR_REGION_MISMATCH")
            # Construct every adapter once so invalid origins or mappings fail at startup.
            probe = (
                config
                if isinstance(config, ConnectorProfile)
                else config.model_copy(
                    update={
                        name: _with(getattr(config, name), field, value)
                        for name, (field, value) in PLACEHOLDERS.items()
                    }
                )
            )
            self._adapters(
                ConnectorProfile.model_validate(
                    {**probe.model_dump(), "customerRef": "configuration-validation"}
                )
            )
            if isinstance(config, ConnectorProfile):
                key = (config.tenantId, config.customerRef)
                if key in self.profiles:
                    raise ValueError("CONNECTOR_PROFILE_COLLISION")
                self.profiles[key] = config
            else:
                if config.tenantId in self.templates or self.db is None:
                    raise ValueError("CONNECTOR_TEMPLATE_COLLISION_OR_DATABASE_MISSING")
                self.templates[config.tenantId] = config

    def _adapters(self, p: ConnectorProfile) -> dict[str, Any]:
        writes = p.allowSandboxTaskWrites
        return {
            "salesforce": p.salesforce
            and SalesforceConnector(p.tenantId, p.region, p.salesforce, self.client),
            "dynamics": p.dynamics
            and DynamicsConnector(p.tenantId, p.region, p.dynamics, writes, self.client),
            "adobe": p.adobe and AdobeProfileConnector(p.adobe, self.client),
            "shopify": p.shopify and ShopifyConnector(p.shopify, self.client),
            "journeyOptimizer": p.journeyOptimizer
            and AdobeJourneyOptimizerExecutor(
                p.tenantId, p.region, p.journeyOptimizer, self.client
            ),
            "operations": p.operations
            and HttpOperationalContext(p.tenantId, p.region, p.operations, self.client),
        }

    def _binding(
        self, tenant: str, customer: str = "", shopify_customer: str = ""
    ) -> IdentityBinding | None:
        if self.db is None:
            return None
        # The outer customer guard serializes identity changes; avoid reacquiring that guard.
        with Session(self.db) as session, session.begin():
            if self.db.dialect.name == "postgresql":
                session.execute(
                    text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": tenant}
                )
            query = select(IdentityRecord).where(IdentityRecord.tenant == tenant)
            query = (
                query.where(IdentityRecord.customer == customer)
                if customer
                else query.where(IdentityRecord.shopify_customer == shopify_customer)
            )
            records = list(session.scalars(query.limit(2)))
            if len(records) != 1:
                return None
            return IdentityBinding.model_validate(records[0].binding)

    def _profile(self, scope: Scope) -> ConnectorProfile | None:
        static = self.profiles.get((scope.tenantId, scope.customerRef))
        if static:
            return static if static.region == scope.region else None
        template = self.templates.get(scope.tenantId)
        binding = self._binding(scope.tenantId, scope.customerRef) if template else None
        if (
            not template
            or not binding
            or binding.region != scope.region
            or template.region != scope.region
        ):
            return None
        # Every configured provider needs its identifier in the binding (fail closed).
        needed = {
            "salesforce": binding.salesforceContact,
            "dynamics": binding.dynamicsContact,
            "adobe": binding.adobeProfile,
            "shopify": binding.shopifyCustomer,
        }
        if any(getattr(template, name) is not None and not value for name, value in needed.items()):
            return None
        return ConnectorProfile(
            **{
                **template.model_dump(
                    exclude={
                        "salesforce",
                        "dynamics",
                        "adobe",
                        "shopify",
                        "journeyOptimizer",
                        "operations",
                    }
                ),
                "customerRef": scope.customerRef,
                "salesforce": _with(template.salesforce, "contactId", binding.salesforceContact),
                "dynamics": _with(template.dynamics, "contactId", binding.dynamicsContact),
                "adobe": _with(template.adobe, "profileId", binding.adobeProfile),
                "shopify": template.shopify
                and template.shopify.model_copy(
                    update={
                        "customerId": binding.shopifyCustomer,
                        "variantIds": binding.shopifyVariants,
                    }
                ),
                "journeyOptimizer": _with(
                    template.journeyOptimizer, "profileId", binding.adobeProfile
                ),
                "operations": template.operations,
            }
        )

    @staticmethod
    def _unavailable(scope: Scope) -> CustomerContext:
        return CustomerContext(
            customerRef=scope.customerRef,
            region=scope.region,
            observedAt=now(),
            identityKnown=False,
            sourceAvailable=False,
        )

    def read(self, scope: Scope) -> CustomerContext:
        profile = self._profile(scope)
        if not profile:
            return self._unavailable(scope)
        a = self._adapters(profile)
        try:
            # Purpose permission from the CDP is resolved before any other provider read.
            consent = a["adobe"].read() if a["adobe"] else None
            if consent is not None and scope.purpose not in consent["purposeAllowed"]:
                return CustomerContext(
                    customerRef=scope.customerRef,
                    region=scope.region,
                    observedAt=now(),
                    purposeAllowed=[],
                    identityKnown=consent["identityKnown"],
                    emailConsent=consent["emailConsent"],
                    advertisingConsent=consent["advertisingConsent"],
                )
            crm = (a["salesforce"] or a["dynamics"]).read(scope)
            crm_consent = crm.pop("consent", None)
            consent = consent if consent is not None else crm_consent
            if consent is None:
                return self._unavailable(scope)
            commerce: dict[str, Any] = (
                a["shopify"].read()
                if a["shopify"]
                else {"ordered": False, "products": [], "identityKnown": True}
            )
            if a["operations"]:
                refs = [p["productRef"] for p in commerce["products"]]
                commerce = overlay(commerce, a["operations"].read(scope, refs))
            purposes = list(consent["purposeAllowed"])
            if not a["shopify"] and not a["operations"]:
                purposes = [p for p in purposes if p not in COMMERCE_PURPOSES]
            known = bool(consent["identityKnown"]) and bool(commerce.pop("identityKnown"))
            # Provenance (ADR-020): only sources actually read are stamped; a domain whose
            # source is not connected fails closed with CONTEXT_FIELD_MISSING.
            read_at = now()
            crm_system = "salesforce" if a["salesforce"] else "dynamics-365"
            consent_system = "adobe-experience-platform" if a["adobe"] else crm_system
            stamps: dict[str, tuple[str, str]] = {
                "identity": (consent_system, "contract"),
                "consent": (consent_system, "consent"),
                "crm": (crm_system, "legitimate_interest"),
                "service": (crm_system, "contract"),
            }
            if a["shopify"] or a["operations"]:
                commerce_system = "shopify" if a["shopify"] else "erp-operations"
                stamps["order"] = (commerce_system, "contract")
                stamps["catalog"] = (commerce_system, "not_applicable")
            context = CustomerContext.model_validate(
                {
                    "customerRef": scope.customerRef,
                    "region": scope.region,
                    "observedAt": read_at,
                    "provenance": {
                        source: {"system": system, "observedAt": read_at, "consentBasis": basis}
                        for source, (system, basis) in stamps.items()
                    },
                    **crm,
                    **commerce,
                    "purposeAllowed": purposes,
                    "identityKnown": known,
                    "emailConsent": consent["emailConsent"],
                    "advertisingConsent": consent["advertisingConsent"],
                }
            )
        except SOURCE_ERRORS:
            return self._unavailable(scope)
        context.identityVersion = digest(
            [
                profile.tenantId,
                profile.region,
                profile.salesforce and [profile.salesforce.baseUrl, profile.salesforce.contactId],
                profile.dynamics and [profile.dynamics.environmentUrl, profile.dynamics.contactId],
                profile.adobe and [profile.adobe.sandbox, profile.adobe.profileId],
                profile.shopify
                and [profile.shopify.shop, profile.shopify.customerId, profile.shopify.variantIds],
            ]
        )
        return context

    def _executor(self, scope: Scope, tool: Tool) -> Any:
        profile = self._profile(scope)
        if not profile:
            return self.synthetic
        if tool == "trigger_approved_journey" and profile.journeyOptimizer:
            return self._adapters(profile)["journeyOptimizer"]
        if profile.allowSandboxTaskWrites and tool in TASK_TOOLS:
            a = self._adapters(profile)
            return a["salesforce"] or a["dynamics"]
        return self.synthetic

    def status(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str | None:
        return self._executor(scope, tool).status(scope, key, tool, payload)  # type: ignore[no-any-return]

    def execute(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str:
        return self._executor(scope, tool).execute(scope, key, tool, payload)  # type: ignore[no-any-return]

    def evidence(
        self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]
    ) -> DeliveryEvidence:
        executor = self._executor(scope, tool)
        probe = getattr(executor, "evidence", None)
        if probe is None:
            return simulated_evidence()
        return probe(scope, key, tool, payload)  # type: ignore[no-any-return]

    def configured(self, tenant: str) -> dict[str, bool]:
        configs: list[ConnectorTemplate] = [
            p for p in self.profiles.values() if p.tenantId == tenant
        ]
        if tenant in self.templates:
            configs.append(self.templates[tenant])
        result: dict[str, bool] = {}
        for config in configs:
            for key, value in config.providers().items():
                result[key] = result.get(key, False) or value
        return result

    def capabilities(self, tenant: str) -> list[dict[str, Any]]:
        configs = [p for p in self.profiles.values() if p.tenantId == tenant]
        template = self.templates.get(tenant)
        count = len(configs) + (1 if template else 0)
        writes = any(p.allowSandboxTaskWrites for p in configs) or bool(
            template and template.allowSandboxTaskWrites
        )
        on = self.configured(tenant)
        rows: list[tuple[str, str, dict[str, Any]]] = [
            ("Salesforce", "salesforce", {"context": True, "sandboxTasks": writes}),
            ("Microsoft Dynamics 365", "dynamics_365", {"context": True, "sandboxTasks": writes}),
            (
                "Adobe Experience Platform",
                "adobe_experience_platform",
                {
                    "context": True,
                    "nativeActivation": False,
                    "activationRequirement": ACTIVATION_REQUIREMENT,
                },
            ),
            ("Adobe Journey Optimizer", "adobe_journey_optimizer", {"journeyExecution": True}),
            ("Shopify", "shopify", {"context": True, "priceMutation": False}),
            ("Operational context bridge", "operational_bridge", {"context": True}),
        ]
        return [
            {
                "provider": name,
                **extra,
                "productionWrites": False,
                "configuredProfiles": count if on.get(key) else 0,
            }
            for name, key, extra in rows
            if on.get(key) or name in ("Salesforce", "Adobe Experience Platform", "Shopify")
        ]

    def authenticate_order(
        self, shop: str, signature: str, body: bytes
    ) -> tuple[ConnectorProfile, str, datetime]:
        configurations: list[ConnectorTemplate] = [
            *self.profiles.values(),
            *self.templates.values(),
        ]
        matches = [
            p
            for p in configurations
            if p.shopify is not None
            and p.shopify.shop + ".myshopify.com" == shop
            and p.shopify.webhookSecret.get_secret_value()
            and verify_shopify_webhook(body, signature, p.shopify.webhookSecret)
        ]
        if not matches:
            raise PermanentVendorError("SOURCE_SIGNATURE_DENIED")
        value = json.loads(body)
        if type(value.get("id")) is not int or type(value.get("customer", {}).get("id")) is not int:
            raise ValueError("ORDER_REFERENCE_INVALID")
        native = "gid://shopify/Customer/" + str(value["customer"]["id"])
        profiles = []
        for config in matches:
            if isinstance(config, ConnectorProfile):
                if config.shopify is not None and config.shopify.customerId == native:
                    profiles.append(config)
                continue
            binding = self._binding(config.tenantId, shopify_customer=native)
            if binding:
                profile = self._profile(
                    Scope(
                        tenantId=config.tenantId,
                        region=config.region,
                        customerRef=binding.customerRef,
                        purpose="cart_recovery",
                        correlationId="source",
                        workflowId="source",
                        policyVersion="source",
                        actor="shopify-webhook",
                    )
                )
                if profile:
                    profiles.append(profile)
        if len(profiles) != 1:
            raise ValueError("SOURCE_IDENTITY_AMBIGUOUS")
        occurred = datetime.fromisoformat(value["created_at"])
        if occurred.tzinfo is None:
            raise ValueError("ORDER_TIME_REQUIRED")
        return profiles[0], "shopify-order-" + digest([shop, value["id"]])[:48], occurred
