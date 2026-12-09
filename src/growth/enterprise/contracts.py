from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import Field, model_validator

from growth.contracts import DTO, Currency, Ref

Region = Literal["us-east-1", "eu-west-1", "ap-southeast-2"]
Purpose = Literal[
    "cart_recovery",
    "lead_qualification",
    "audience_activation",
    "commerce_personalization",
    "service_recovery",
    "agent_commerce",
]
# Four business domains (ADR 0007): Marketing owns owned channels and paid media audiences.
Domain = Literal["Marketing", "Sales", "Commerce", "Service"]
Tool = Literal[
    "trigger_approved_journey",
    "create_seller_task",
    "activate_approved_audience",
    "publish_product_recommendation",
    "create_service_recovery_task",
    "issue_agent_quote",
    "create_agent_checkout",
]
Signal = Literal[
    "cart_abandoned",
    "lead_submitted",
    "audience_requested",
    "product_interest",
    "service_risk",
    "case_resolved",
    "order_fulfilled",
    "agent_purchase_request",
    # The customer asked to reach a person (ADR-021).
    "human_contact_requested",
]
SIGNAL_PURPOSE: dict[str, Purpose] = {
    "cart_abandoned": "cart_recovery",
    "lead_submitted": "lead_qualification",
    "audience_requested": "audience_activation",
    "product_interest": "commerce_personalization",
    "service_risk": "service_recovery",
    "case_resolved": "service_recovery",
    # Post-purchase onboarding is commerce personalization for consent and measurement.
    "order_fulfilled": "commerce_personalization",
    # A customer's own AI agent asks to buy (ADR-015). Must be explicitly allowed per tenant.
    "agent_purchase_request": "agent_commerce",
    "human_contact_requested": "service_recovery",
}
# Purposes a tenant gets by default; agent commerce is opt-in (ADR-015).
DEFAULT_PURPOSES: list[Purpose] = [
    p for p in dict.fromkeys(SIGNAL_PURPOSE.values()) if p != "agent_commerce"
]
DOMAIN_TOOLS: dict[str, tuple[Tool, ...]] = {
    "Marketing": ("trigger_approved_journey", "activate_approved_audience"),
    "Sales": ("create_seller_task",),
    "Commerce": ("publish_product_recommendation", "issue_agent_quote", "create_agent_checkout"),
    "Service": ("create_service_recovery_task",),
}
# Primary governed tool per domain (the first entry above).
TOOLS: dict[str, Tool] = {domain: tools[0] for domain, tools in DOMAIN_TOOLS.items()}


def approval_defaults() -> list[Domain]:
    return []


def approval_tool_defaults() -> list[Tool]:
    # Paid media audience activation always waits for a person, whatever the domain policy.
    return ["activate_approved_audience"]


# Agent identity and least privilege (ADR-019). Data classes group the minimized facts an agent
# or model may read; contact data (addresses, phone numbers) is its own class.
DataClass = Literal["consent", "service", "order", "commercial", "behavioral", "contact"]
DATA_CLASSES: tuple[DataClass, ...] = (
    "consent",
    "service",
    "order",
    "commercial",
    "behavioral",
    "contact",
)


class AgentIdentity(DTO):
    """Who an agent or model is, who owns it, and the most it may do (ADR-019).

    Scope is defined in code and reviewed like any other change. Tenants can only narrow it.
    """

    agentId: Ref
    kind: Literal["domain_agent", "model"]
    domain: Domain | None = None
    label: str = Field(min_length=1, max_length=80)
    owner: str = Field(min_length=1, max_length=80)
    tools: list[Tool]
    purposes: list[Purpose]
    dataClasses: list[DataClass]
    regions: list[Region]
    # The largest order value this agent may commit without a person; above it, approval.
    approvalLimit: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    enabled: bool = True
    version: Ref


class AgentOverride(DTO):
    """A tenant's narrowing of an agent's code-defined scope. It can never widen it."""

    enabled: bool | None = None
    approvalLimit: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    tools: list[Tool] | None = None
    purposes: list[Purpose] | None = None
    dataClasses: list[DataClass] | None = None
    regions: list[Region] | None = None


OfferAudience = Literal["any", "hesitant", "engaged", "business"]
ANY_AUDIENCE: tuple[OfferAudience, ...] = ("any",)


class Offer(DTO):
    """A business-approved offer (ADR-014). AI may choose it, never create or change it."""

    id: Ref
    name: str = Field(min_length=1, max_length=60)
    # The exact approved customer-facing wording, inserted into the message verbatim.
    text: str = Field(min_length=1, max_length=160, pattern=r"^[^{}<>]+$")
    # Share of order value the offer gives away (0.10 for 10% off), used for the margin floor.
    costRate: Decimal = Field(ge=0, le=1)
    # Product contribution margin that must remain after the offer.
    minMarginRate: Decimal = Field(default=Decimal("0.20"), ge=0, le=1)
    journeys: list[Ref] = Field(min_length=1)
    audiences: list[OfferAudience] = Field(default_factory=lambda: list(ANY_AUDIENCE), min_length=1)
    validFrom: datetime | None = None
    validUntil: datetime | None = None
    # Budget: maximum customers granted this offer (reserved at planning, not at redemption).
    maxGrants: int = Field(ge=1, le=1000000)
    # No customer receives any offer more often than this.
    maxPerCustomerDays: int = Field(default=30, ge=1, le=365)
    # Share of offer-eligible customers who get the same message without the offer, so the
    # offer's incremental effect can be measured.
    holdoutFraction: float = Field(default=0.5, ge=0, le=0.9)
    requiresApproval: bool = False


class TenantConfig(DTO):
    tenantId: Ref
    region: Region
    brand: Ref = "demo-brand"
    enabled: bool = True
    policyVersion: Ref = "enterprise-policy-v1"
    allowedPurposes: list[Purpose] = Field(default_factory=lambda: list(DEFAULT_PURPOSES))
    allowedDomains: list[Domain] = Field(default_factory=lambda: [cast(Domain, d) for d in TOOLS])
    holdoutFraction: float = Field(default=0.2, ge=0, le=1)
    maxPending: int = Field(default=1000, ge=1, le=100000)
    signalsPerMinute: int = Field(default=1000, ge=1, le=100000)
    actionsPerHour: int = Field(default=1000, ge=1, le=1000000)
    contactHours: int = Field(default=24, ge=1, le=720)
    requireApproval: list[Domain] = Field(default_factory=approval_defaults)
    requireApprovalTools: list[Tool] = Field(default_factory=approval_tool_defaults)
    simulationEnabled: bool = False
    # Approved model profiles chosen by the tenant (ADR-013): one advises, one writes message
    # copy inside approved templates. Neither grants authority; deterministic policy decides.
    reasoningModel: Ref = "platform-default"
    contentModel: Ref = "platform-default"
    # Approved offers (ADR-014). Part of tenant policy: changing them requires a new policy
    # version. Offers costing at least offerApprovalCostRate always wait for a person.
    offers: list[Offer] = Field(default_factory=list, max_length=50)
    offerApprovalCostRate: Decimal = Field(default=Decimal("0.15"), ge=0, le=1)
    # Agentic commerce (ADR-015): registry of agent platforms and agents this tenant trusts,
    # checkout approval threshold, behavior during a critical service case, quote validity.
    agentCommerceEnabled: bool = False
    agentPlatforms: list["AgentPlatform"] = Field(default_factory=list)
    agentIds: list[Ref] = Field(default_factory=list, max_length=500)
    agentCheckoutApprovalAbove: Decimal = Field(default=Decimal("5000"), ge=0)
    agentCriticalCasePolicy: Literal["allow_without_offers", "hold"] = "allow_without_offers"
    agentQuoteValidityMinutes: int = Field(default=30, ge=1, le=1440)
    returnPolicy: str = Field(
        default="Unused items can be returned within 30 days for a refund.", max_length=200
    )
    # Per-agent narrowing (ADR-019): disable an agent or model, or reduce its tools, purposes,
    # data classes, regions or approval limit. Changes are audited.
    agentOverrides: dict[Ref, AgentOverride] = Field(default_factory=dict, max_length=100)
    # Unit economics (ADR-018): what handling one action of each domain manually costs, set by
    # the tenant from its own operating data. Defaults are illustrative synthetic assumptions.
    humanHandlingCost: dict[Domain, Decimal] = Field(
        default_factory=lambda: {  # type: ignore[arg-type]
            "Marketing": Decimal("2.50"),
            "Sales": Decimal("18.00"),
            "Commerce": Decimal("3.00"),
            "Service": Decimal("9.00"),
        }
    )
    humanHandlingCurrency: Currency = "USD"

    @model_validator(mode="before")
    @classmethod
    def _upgrade_advertising_domain(cls, data: Any) -> Any:
        """Read pre-0.6 configs (ADR-011): Advertising is part of Marketing.

        A stored Advertising approval requirement becomes an approval requirement on the
        paid-media audience tool, so no tenant loses a human-approval control on upgrade.
        """
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if "Advertising" in (data.get("allowedDomains") or []):
            data["allowedDomains"] = [d for d in data["allowedDomains"] if d != "Advertising"]
            if "Marketing" not in data["allowedDomains"]:
                data["allowedDomains"].append("Marketing")
        if "Advertising" in (data.get("requireApproval") or []):
            data["requireApproval"] = [d for d in data["requireApproval"] if d != "Advertising"]
            tools = list(data.get("requireApprovalTools") or approval_tool_defaults())
            if "activate_approved_audience" not in tools:
                tools.append("activate_approved_audience")
            data["requireApprovalTools"] = tools
        return data

    def needs_approval(
        self,
        domain: str,
        tool: str,
        message: "PersonalizedMessage | dict[str, Any] | None" = None,
        quote: "AgentQuote | dict[str, Any] | None" = None,
    ) -> bool:
        if domain in self.requireApproval or tool in self.requireApprovalTools:
            return True
        if quote is not None and tool == "create_agent_checkout":
            total = Decimal(str(quote["total"] if isinstance(quote, dict) else quote.total))
            if total > self.agentCheckoutApprovalAbove:
                return True
            from growth.enterprise.agents_registry import domain_agent

            if total > domain_agent(self, domain).approvalLimit:
                return True
            message = {
                "offerId": quote.get("offerId") if isinstance(quote, dict) else quote.offerId
            }
        offer_id = (
            message.get("offerId")
            if isinstance(message, dict)
            else getattr(message, "offerId", None)
        )
        offer = next((o for o in self.offers if o.id == offer_id), None) if offer_id else None
        return bool(
            offer and (offer.requiresApproval or offer.costRate >= self.offerApprovalCostRate)
        )


class Product(DTO):
    productRef: Ref
    # Customer-facing catalog name, used in approved message copy (ADR-012).
    name: str | None = Field(default=None, max_length=80, pattern=r"^[\w .,'&°/()+-]+$")
    # Contribution margin rate from the catalog; offers fail closed when it is unknown (ADR-014).
    marginRate: Decimal | None = Field(default=None, ge=0, le=1)
    # Order-system facts for agent quotes (ADR-015): unit price, units on hand, delivery days.
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    stockQuantity: int | None = Field(default=None, ge=0)
    deliveryDays: int | None = Field(default=None, ge=0, le=90)
    inStock: bool
    entitled: bool = True
    priceCurrent: bool = True
    currency: Currency = "USD"


# Context engineering (ADR-020): where each part of the customer context came from.
ContextSource = Literal["identity", "consent", "crm", "service", "order", "catalog"]
ConsentBasis = Literal["consent", "contract", "legitimate_interest", "not_applicable"]


class SourceStamp(DTO):
    """Provenance of one context source: the system of record and when it last confirmed it."""

    system: Ref
    observedAt: datetime
    consentBasis: ConsentBasis

    @model_validator(mode="after")
    def timezone(self) -> "SourceStamp":
        if self.observedAt.tzinfo is None:
            raise ValueError("observedAt requires timezone")
        return self


class ContextField(DTO):
    name: Ref
    value: bool | int
    term: Ref
    dataClass: Ref
    source: ContextSource
    system: Ref
    ageSeconds: int = Field(ge=0)
    freshnessSeconds: int = Field(ge=1)
    consentBasis: ConsentBasis


class ContextBundle(DTO):
    """The typed, minimized context one domain decided with (ADR-020)."""

    domain: Domain
    glossaryVersion: Ref
    fields: list[ContextField]
    sources: list[ContextSource]
    refusals: list[Ref] = Field(default_factory=list)
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    def facts(self) -> dict[str, bool | int]:
        return {f.name: f.value for f in self.fields}


class CustomerContext(DTO):
    customerRef: Ref
    region: Region
    observedAt: datetime
    identityKnown: bool = True
    identityVersion: Ref = "synthetic-v1"
    purposeAllowed: list[Purpose] = Field(
        default_factory=lambda: list(set(SIGNAL_PURPOSE.values()))
    )
    emailConsent: bool = False
    advertisingConsent: bool = False
    severeCase: bool = False
    ordered: bool = False
    accountTier: Literal["strategic", "self_service"] = "self_service"
    leadFit: int = Field(default=0, ge=0, le=100)
    engagement: int = Field(default=0, ge=0, le=100)
    sellerTaskExists: bool = False
    # Informational context from CRM / OMS; explained to people, never used for authorization.
    openOpportunity: bool = False
    fulfillmentDelayed: bool = False
    products: list[Product] = Field(default_factory=list, max_length=50)
    serviceRecovered: bool = False
    sourceAvailable: bool = True
    audienceRef: Literal["approved-growth-audience-v1"] = "approved-growth-audience-v1"
    # Per-source provenance (ADR-020). When absent, every source is taken as observed at
    # observedAt by the context resolver, as before.
    provenance: dict[ContextSource, SourceStamp] | None = None
    # The customer asked for a person in the last 72 hours (ADR-021): no AI-written contact.
    humanContactRequested: bool = False

    @model_validator(mode="after")
    def timezone(self) -> "CustomerContext":
        if self.observedAt.tzinfo is None:
            raise ValueError("observedAt requires timezone")
        return self


class SignalEvent(DTO):
    eventId: UUID
    eventType: Literal["growth.signal.v2"] = "growth.signal.v2"
    schemaVersion: Literal["2.0.0"] = "2.0.0"
    tenantId: Ref
    region: Region
    aggregateId: Ref
    customerRef: Ref
    signal: Signal
    occurredAt: datetime
    correlationId: UUID
    source: Ref

    @model_validator(mode="after")
    def timezone(self) -> "SignalEvent":
        if self.occurredAt.tzinfo is None:
            raise ValueError("occurredAt requires timezone")
        return self


class Scope(DTO):
    model_config = {"extra": "forbid", "frozen": True}
    tenantId: Ref
    region: Region
    customerRef: Ref
    purpose: Purpose
    correlationId: str
    workflowId: str
    policyVersion: Ref
    actor: Ref


class Advice(DTO):
    domain: Domain
    priority: int = Field(ge=0, le=100)
    evidence: list[
        Literal["consent", "service", "order", "inventory", "lead_fit", "engagement", "recovery"]
    ]
    confidence: float = Field(ge=0, le=1)


class PersonalizedMessage(DTO):
    """An approved-template message whose AI-written slots passed deterministic policy (ADR-012)."""

    templateId: Ref
    templateVersion: Ref
    # "model:<name>" when a configured model wrote at least one accepted slot, "baseline" for the
    # deterministic context-aware copy, "default" when every slot is the approved default copy.
    source: Ref
    subject: str = Field(max_length=200)
    body: str = Field(max_length=2000)
    slots: dict[str, str]
    personalizedSlots: list[Ref] = Field(default_factory=list)
    checks: list[Ref]
    rejected: list[Ref] = Field(default_factory=list)
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    # Approved offer (ADR-014): the offer chosen for this customer, the approved wording sent,
    # and the measurement arm ("offer", or "holdout" when the same message goes without it).
    offerConsidered: Ref | None = None
    offerId: Ref | None = None
    offerText: str | None = Field(default=None, max_length=160)
    offerArm: Literal["offer", "holdout"] | None = None
    # Disclosure (ADR-021): how AI was involved, and the fixed template line that says so.
    aiInvolvement: Literal["ai_assisted", "automated", "human"] | None = None
    disclosure: str | None = Field(default=None, max_length=200)


AgentPlatform = Literal["ucp", "acp", "a2a", "mcp", "direct"]


class AgentMandate(DTO):
    """What a customer's (or account's) AI agent may do on the principal's behalf (ADR-015).

    Validity is decided by deterministic rules only; a model never judges a mandate.
    """

    mandateId: Ref
    agentId: Ref
    agentPlatform: AgentPlatform
    principal: Ref  # the customerRef the agent acts for
    scope: Literal["browse", "quote", "purchase"]
    maxAmount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: Currency
    allowedMerchants: list[Ref] = Field(min_length=1, max_length=50)
    expiresAt: datetime
    offersAllowed: bool = False
    verification: Literal["verified", "unverified", "revoked"]


class AgentLine(DTO):
    productRef: Ref
    quantity: int = Field(ge=1, le=1000)


class AgentPurchaseRequest(DTO):
    requestId: Ref
    mandateId: Ref
    intent: Literal["quote", "purchase"] = "purchase"
    lines: list[AgentLine] = Field(min_length=1, max_length=20)
    deliverBy: datetime | None = None


class QuoteLine(DTO):
    productRef: Ref
    name: str = Field(max_length=80)
    quantity: int
    unitPrice: Decimal
    lineTotal: Decimal


class AgentQuote(DTO):
    """Machine-readable governed quote: structured facts only, sealed by hash (ADR-015)."""

    quoteId: Ref
    requestId: Ref
    mandateId: Ref
    lines: list[QuoteLine]
    subtotal: Decimal
    offerId: Ref | None = None
    offerText: str | None = Field(default=None, max_length=160)
    discount: Decimal = Decimal("0")
    total: Decimal
    currency: Currency
    deliveryPromise: datetime | None = None
    deliverBy: datetime | None = None
    returnPolicy: str = Field(max_length=200)
    issuedAt: datetime
    validUntil: datetime
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ModelSelection(DTO):
    reasoningModel: Ref
    contentModel: Ref


class Candidate(DTO):
    domain: Domain
    tool: Tool
    score: int = Field(ge=0, le=100)
    parameters: dict[str, str]
    reasonCodes: list[Ref]
    disposition: Literal["eligible", "suppressed", "recommendation"]
    # Positive, deterministic evidence for an eligible candidate. Never grants authority.
    rationale: list[Ref] = Field(default_factory=list, max_length=12)
    # Journey candidates only: the exact message an approval binds and execution sends.
    message: PersonalizedMessage | None = None
    # Agent commerce candidates only: the governed quote an approval binds (ADR-015).
    quote: AgentQuote | None = None


class Decision(DTO):
    requestedBy: Ref = "enterprise-worker"
    workflowId: str
    policyVersion: Ref
    arm: Literal["treatment", "control"]
    contextHash: str
    identityVersion: Ref = "synthetic-v1"
    candidates: list[Candidate]
    # The context bundle each domain decided with (ADR-020); absent on older decisions.
    contextBundles: list[ContextBundle] = Field(default_factory=list)
    agents: list[dict[str, Any]]


class ApprovalDecision(DTO):
    decision: Literal["approved", "rejected"]
    planHash: str


class CursorPage(DTO):
    items: list[dict[str, Any]]
    nextCursor: str | None


class ChannelEvidence(DTO):
    channel: Literal["paid_search", "paid_social", "display"]
    spend: float = Field(ge=0, le=100000000, allow_inf_nan=False)
    conversions: int = Field(ge=0, le=10000000)
    contribution: float = Field(ge=0, le=100000000, allow_inf_nan=False)


class BudgetDraft(DTO):
    currency: Currency
    totalBudget: float = Field(ge=0, le=1000000, allow_inf_nan=False)
    observations: int = Field(ge=0, le=100000000)
    channels: list[ChannelEvidence] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def unique(self) -> "BudgetDraft":
        if len({c.channel for c in self.channels}) != len(self.channels):
            raise ValueError("duplicate channel")
        return self


class IdentityBinding(DTO):
    customerRef: Ref
    region: Region
    # Provider identifiers are optional individually; the tenant's connector template decides
    # which are required. A binding missing a required identifier resolves no context.
    salesforceContact: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?$"
    )
    dynamicsContact: str | None = Field(
        default=None,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
    )
    adobeProfile: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.:-]{1,96}$")
    shopifyCustomer: str | None = Field(default=None, pattern=r"^gid://shopify/Customer/[0-9]+$")
    shopifyVariants: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def variant_references(self) -> "IdentityBinding":
        import re

        if any(
            not re.fullmatch(r"gid://shopify/ProductVariant/[0-9]+", v)
            for v in self.shopifyVariants
        ):
            raise ValueError("invalid product variant reference")
        return self


OutcomeKind = Literal[
    "order_placed",
    "lead_converted",
    "audience_converted",
    "case_resolved",
    "retention_renewed",
    # Trust measures (ADR-021): the customer asked for a person, complained or opted out.
    "escalation_requested",
    "complaint",
    "opt_out",
]
TRUST_OUTCOMES: tuple[str, ...] = ("escalation_requested", "complaint", "opt_out")
# Outcomes that count as conversion for each experiment purpose.
PURPOSE_OUTCOMES: dict[str, set[str]] = {
    "cart_recovery": {"order_placed"},
    "commerce_personalization": {"order_placed"},
    "lead_qualification": {"lead_converted"},
    "audience_activation": {"audience_converted", "order_placed"},
    "service_recovery": {"retention_renewed", "order_placed"},
    "agent_commerce": {"order_placed"},
}


class OutcomeEvent(DTO):
    """Authoritative business outcome (order, conversion, renewal) from a system of record."""

    outcomeId: Ref
    eventType: Literal["growth.outcome.v1"] = "growth.outcome.v1"
    tenantId: Ref
    region: Region
    customerRef: Ref
    outcome: OutcomeKind
    occurredAt: datetime
    source: Ref
    amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    contributionMargin: Decimal | None = Field(
        default=None, ge=-10000000, max_digits=12, decimal_places=2
    )
    currency: Currency | None = None
    # Channel the outcome came through, for example "agent" for an AI agent purchase (ADR-015).
    channel: Literal["web", "store", "agent", "seller", "service"] | None = None

    @model_validator(mode="after")
    def consistent(self) -> "OutcomeEvent":
        if self.occurredAt.tzinfo is None:
            raise ValueError("occurredAt requires timezone")
        if (self.amount is not None or self.contributionMargin is not None) != (
            self.currency is not None
        ):
            raise ValueError("currency required exactly when a value is supplied")
        return self


# Forward references (AgentPlatform is declared after TenantConfig).
TenantConfig.model_rebuild()
