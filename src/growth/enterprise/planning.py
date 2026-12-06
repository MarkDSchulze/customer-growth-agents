from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, Protocol, cast

from growth.db import now
from growth.enterprise import agents_registry as domain_agents
from growth.enterprise.agent_commerce import AgentRequestView, build_quote, mandate_refusals
from growth.enterprise.context import bundle as context_bundle
from growth.enterprise.contracts import (
    DOMAIN_TOOLS,
    Advice,
    Candidate,
    ContextBundle,
    CustomerContext,
    Domain,
    TenantConfig,
)
from growth.enterprise.messaging import Personalizer, compose
from growth.enterprise.offers import OfferUsage
from growth.enterprise.offers import arm as offer_arm
from growth.enterprise.offers import eligible as eligible_offers
from growth.enterprise.storage import aware

DOMAINS: tuple[Domain, ...] = ("Service", "Commerce", "Sales", "Marketing")


ASSESSMENTS = ThreadPoolExecutor(max_workers=16, thread_name_prefix="growth-agent")


class ModelGateway(Protocol):
    def advise(self, domain: Domain, facts: dict[str, bool | int]) -> tuple[Advice, str]: ...


EvidenceName = Literal[
    "consent", "service", "order", "inventory", "lead_fit", "engagement", "recovery"
]


def lead_score(lead_fit: int, engagement: int) -> int:
    """Sales qualification score: fit carries 70%, observed engagement 30%."""
    return (lead_fit * 7 + engagement * 3) // 10


def lead_tier(score: int) -> str:
    return "PRIORITY_A" if score >= 80 else "PRIORITY_B" if score >= 60 else "PRIORITY_C"


class DeterministicGateway:
    """Domain-specific deterministic baseline; also the fallback for any model provider."""

    def advise(self, domain: Domain, facts: dict[str, bool | int]) -> tuple[Advice, str]:
        # Missing facts take the conservative interpretation (no priority for promotion).
        def fact(name: str, default: bool | int) -> int:
            return int(facts.get(name, default))

        severe = bool(fact("severeCase", True))
        evidence: list[EvidenceName]
        if domain == "Service":
            priority = 100 if severe else 60 if fact("serviceRecovered", False) else 20
            evidence = ["service", "recovery"]
        elif domain == "Commerce":
            open_cart = not fact("ordered", True) and fact("availableProducts", 0) > 0
            priority = 0 if severe else 70 if open_cart else 10
            evidence = ["order", "inventory"]
        elif domain == "Sales":
            priority = 0 if severe else lead_score(fact("leadFit", 0), fact("engagement", 0))
            evidence = ["lead_fit", "engagement"]
        else:  # Marketing: owned channels (email consent) and paid media (advertising consent)
            consented = fact("emailConsent", False) or fact("advertisingConsent", False)
            priority = 0 if severe or not consented else fact("engagement", 0)
            evidence = ["consent", "engagement", "service"]
        return Advice(
            domain=domain, priority=priority, confidence=1, evidence=evidence
        ), "deterministic-v3"


# Signals each domain acts on with its governed tool; other domains contribute context only.
ACTS_ON: dict[Domain, set[str]] = {
    "Marketing": {
        "cart_abandoned",
        "lead_submitted",
        "case_resolved",
        "order_fulfilled",
        "audience_requested",
    },
    "Sales": {"lead_submitted", "product_interest"},
    "Commerce": {"product_interest", "cart_abandoned"},
    "Service": {"service_risk", "case_resolved", "order_fulfilled", "human_contact_requested"},
}


def findings(domain: Domain, context: CustomerContext) -> list[str]:
    """Deterministic, explainable domain assessment codes computed from authorized context."""
    eligible = [p for p in context.products if p.inStock and p.entitled and p.priceCurrent]
    if domain == "Service":
        return [
            "CRITICAL_CASE_OPEN" if context.severeCase else "NO_CRITICAL_CASE",
            *(["RECOVERY_CONFIRMED"] if context.serviceRecovered else []),
            *(["FULFILLMENT_DELAYED"] if context.fulfillmentDelayed else []),
            *(
                ["RETENTION_RISK"]
                if context.engagement < 40 and (context.serviceRecovered or context.severeCase)
                else []
            ),
        ]
    if domain == "Commerce":
        return [
            "ORDER_COMPLETED" if context.ordered else "NO_RECENT_ORDER",
            "ELIGIBLE_PRODUCT_AVAILABLE" if eligible else "NO_ELIGIBLE_PRODUCT",
            *(["PRICE_NOT_CURRENT"] if any(not p.priceCurrent for p in context.products) else []),
        ]
    if domain == "Sales":
        score = lead_score(context.leadFit, context.engagement)
        return [
            lead_tier(score),
            "STRATEGIC_ACCOUNT" if context.accountTier == "strategic" else "SELF_SERVICE_ACCOUNT",
            *(["SELLER_TASK_EXISTS"] if context.sellerTaskExists else []),
            *(["OPEN_OPPORTUNITY"] if context.openOpportunity else []),
        ]
    # Marketing covers owned channels and paid media audiences.
    return [
        "EMAIL_CONSENT_GRANTED" if context.emailConsent else "CONSENT_DENIED",
        "ADVERTISING_CONSENT_GRANTED"
        if context.advertisingConsent
        else "ADVERTISING_CONSENT_DENIED",
        "ENGAGEMENT_HIGH" if context.engagement >= 60 else "ENGAGEMENT_LOW",
        *(["PROMOTION_SUPPRESSED_BY_SERVICE"] if context.severeCase else []),
    ]


@dataclass(frozen=True)
class Plan:
    candidates: list[Candidate]
    agents: list[dict[str, object]]
    bundles: list[ContextBundle]


def eligibility(context: CustomerContext, purpose: str) -> list[str]:
    denied = []
    if not context.sourceAvailable:
        denied.append("SOURCE_UNAVAILABLE")
    if not context.identityKnown:
        denied.append("IDENTITY_UNKNOWN")
    if purpose not in context.purposeAllowed:
        denied.append("PURPOSE_DENIED")
    stamp = aware(context.observedAt)
    if stamp < now() - timedelta(minutes=5) or stamp > now() + timedelta(minutes=1):
        denied.append("CONTEXT_STALE")
    return denied


def build(
    signal: str,
    purpose: str,
    context: CustomerContext,
    tenant: TenantConfig,
    gateway: ModelGateway,
    assess: bool = True,
    writer: object | None = None,
    offer_usage: "OfferUsage | None" = None,
    agent: "AgentRequestView | None" = None,
) -> Plan:
    # Only minimized typed facts cross the model boundary. Models never supply tools or recipients.
    facts = {
        "emailConsent": context.emailConsent,
        "advertisingConsent": context.advertisingConsent,
        "severeCase": context.severeCase,
        "ordered": context.ordered,
        "availableProducts": sum(
            p.inStock and p.entitled and p.priceCurrent for p in context.products
        ),
        "leadFit": context.leadFit,
        "engagement": context.engagement,
        "serviceRecovered": context.serviceRecovered,
    }

    # Agent identity (ADR-019): a disabled model is not called, and each domain's advice sees
    # only the facts whose data classes both the domain agent and the model may read.
    model = domain_agents.model_agent(tenant, tenant.reasoningModel)
    advisor = (
        gateway if not eligibility(context, purpose) and model.enabled else DeterministicGateway()
    )

    # Context engineering (ADR-020): each domain decides with a typed, minimized bundle whose
    # fields carry glossary term, source, age and consent basis. Its facts are what advise() sees.
    at = now()
    bundles: dict[str, ContextBundle] = {
        domain: context_bundle(
            context, domain, facts, domain_agents.domain_agent(tenant, domain), model, at=at
        )
        for domain in DOMAINS
    }

    def reason(domain: Domain) -> dict[str, object]:
        identity = domain_agents.domain_agent(tenant, domain)
        source = advisor if identity.enabled else DeterministicGateway()
        advice, version = source.advise(domain, bundles[domain].facts())
        return {
            "domain": domain,
            "contextHash": bundles[domain].hash,
            "agentId": identity.agentId,
            "agentEnabled": identity.enabled,
            "advice": advice.model_dump(),
            "modelVersion": version,
            "state": "COMPLETED",
            "role": "constraint" if domain in ("Service", "Commerce") else "growth",
            "actsOnSignal": signal in ACTS_ON[domain],
            "findings": findings(domain, context),
            "dependencies": [] if domain in ("Service", "Commerce") else ["Service", "Commerce"],
        }

    # Shared assessment stage precedes the growth planners, with bounded parallelism.
    agents: list[dict[str, object]] = []
    if assess:
        assessments = list(ASSESSMENTS.map(reason, DOMAINS[:2]))
        proposals = list(ASSESSMENTS.map(reason, DOMAINS[2:]))
        agents = assessments + proposals
    candidates: list[Candidate] = []
    base_denials = eligibility(context, purpose)

    def add(
        domain: Domain,
        score: int,
        parameters: dict[str, str],
        extra: list[str],
        rationale: list[str] | None = None,
        tool: str | None = None,
    ) -> None:
        denied = base_denials + extra
        if domain not in tenant.allowedDomains:
            denied.append("DOMAIN_DENIED")
        tool = tool or DOMAIN_TOOLS[domain][0]
        denied += bundles[domain].refusals
        denied += domain_agents.refusals(
            domain_agents.domain_agent(tenant, domain), tool, purpose, tenant.region
        )
        candidates.append(
            Candidate(
                domain=domain,
                tool=tool,
                score=score,
                parameters=parameters,
                reasonCodes=denied or ["ELIGIBLE"],
                disposition="suppressed" if denied else "eligible",
                rationale=rationale or [],
            )
        )

    promotional = ["OPEN_CRITICAL_CASE"] if context.severeCase else []
    # A customer who asked for a person gets no automated marketing contact for 72 hours
    # (ADR-021); service work continues and is handled by people.
    if context.humanContactRequested:
        promotional = [*promotional, "HUMAN_CONTACT_REQUESTED"]
    email = [] if context.emailConsent else ["CONSENT_DENIED"]
    stock = next((p for p in context.products if p.inStock and p.entitled and p.priceCurrent), None)
    if signal in ("cart_abandoned", "lead_submitted", "case_resolved"):
        journey = {
            "cart_abandoned": "cart-recovery-v1",
            "lead_submitted": "lead-nurture-v1",
            "case_resolved": "service-retention-v1",
        }[signal]
        add(
            "Marketing",
            72,
            {"journeyId": journey},
            promotional
            + email
            + (["ORDER_COMPLETED"] if signal == "cart_abandoned" and context.ordered else [])
            + (
                ["RECOVERY_UNVERIFIED"]
                if signal == "case_resolved" and not context.serviceRecovered
                else []
            ),
            ["EMAIL_CONSENT_GRANTED", "APPROVED_JOURNEY_TEMPLATE"]
            + (["RECOVERY_CONFIRMED"] if signal == "case_resolved" else []),
        )
    if signal in ("lead_submitted", "product_interest"):
        score = lead_score(context.leadFit, context.engagement)
        add(
            "Sales",
            score,
            {"taskType": "qualified-follow-up"},
            promotional
            + (["LEAD_UNQUALIFIED"] if score < 60 else [])
            + (["SELLER_TASK_EXISTS"] if context.sellerTaskExists else []),
            [
                lead_tier(score),
                "ROUTE_STRATEGIC_ACCOUNT_TEAM"
                if context.accountTier == "strategic"
                else "ROUTE_INSIDE_SALES",
                "ENGAGEMENT_HIGH" if context.engagement >= 60 else "ENGAGEMENT_LOW",
            ],
        )
    if signal in ("product_interest", "cart_abandoned"):
        add(
            "Commerce",
            70,
            {"productRef": stock.productRef if stock else "unavailable"},
            promotional
            + (["ORDER_COMPLETED"] if context.ordered else [])
            + ([] if stock else ["NO_ELIGIBLE_PRODUCT"]),
            ["IN_STOCK_ENTITLED_CURRENT_PRICE", "NO_RECENT_ORDER"],
        )
    if signal == "audience_requested":
        add(
            "Marketing",
            65,
            {"audienceRef": context.audienceRef},
            promotional + ([] if context.advertisingConsent else ["ADVERTISING_CONSENT_DENIED"]),
            ["ADVERTISING_CONSENT_GRANTED", "APPROVED_AUDIENCE_DEFINITION", "NO_SPEND_AUTHORITY"],
            tool="activate_approved_audience",
        )
    if signal == "order_fulfilled":
        # Fulfillment state from the order system decides between onboarding and recovery.
        delayed = ["FULFILLMENT_DELAYED"] if context.fulfillmentDelayed else []
        add(
            "Marketing",
            68,
            {"journeyId": "onboarding-v1"},
            promotional + email + delayed,
            ["EMAIL_CONSENT_GRANTED", "APPROVED_JOURNEY_TEMPLATE", "ORDER_DELIVERED_ON_TIME"],
        )
        add(
            "Service",
            90,
            {"taskType": "service-recovery"},
            [] if context.fulfillmentDelayed else ["NO_FULFILLMENT_ISSUE"],
            ["FULFILLMENT_DELAYED", "PROACTIVE_RECOVERY"],
        )
    if signal in ("service_risk", "case_resolved"):
        add(
            "Service",
            100 if context.severeCase else 80,
            {"taskType": "service-recovery"},
            []
            if context.severeCase or context.serviceRecovered
            else ["SERVICE_CONTEXT_UNVERIFIED"],
            ["CRITICAL_CASE_OPEN" if context.severeCase else "RECOVERY_CONFIRMED"],
        )
    if signal == "human_contact_requested":
        # The customer asked to reach a person (ADR-021): a handoff task for the service team.
        add(
            "Service",
            100,
            {"taskType": "customer-requested-person"},
            [],
            ["CUSTOMER_REQUESTED_PERSON"],
        )
    if signal == "agent_purchase_request" and agent is not None:
        # Agentic commerce (ADR-015): customer-initiated, so no holdout and no promotional
        # suppression; the mandate, quote and service state decide, and people approve big orders.
        quote, problems = build_quote(agent, context, tenant, offer_usage or OfferUsage(), at)
        total = quote.total if quote else None
        evidence = ["MANDATE_VERIFIED", "PRICE_CURRENT", "IN_STOCK"]
        if agent.request.deliverBy:
            evidence.append("DELIVERY_FEASIBLE")
        if quote and quote.offerId:
            evidence.append("APPROVED_OFFER_INCLUDED")
        rid = {"requestId": agent.request.requestId}
        quote_denials = mandate_refusals(agent.mandate, tenant, context, at, "quote", total)
        add("Commerce", 85, rid, quote_denials + problems, evidence, tool="issue_agent_quote")
        candidates[-1] = candidates[-1].model_copy(update={"quote": quote})
        limit = domain_agents.domain_agent(tenant, "Commerce").approvalLimit
        large = quote is not None and quote.total > min(tenant.agentCheckoutApprovalAbove, limit)
        over_agent_limit = quote is not None and quote.total > limit
        if agent.request.intent == "purchase":
            held = (
                ["AGENT_PURCHASE_HELD_FOR_SERVICE"]
                if context.severeCase and tenant.agentCriticalCasePolicy == "hold"
                else []
            )
            add(
                "Commerce",
                84,
                rid,
                mandate_refusals(agent.mandate, tenant, context, at, "purchase", total)
                + problems
                + held,
                evidence
                + (["HUMAN_APPROVAL_REQUIRED"] if large else [])
                + (["AGENT_APPROVAL_LIMIT"] if over_agent_limit else []),
                tool="create_agent_checkout",
            )
            candidates[-1] = candidates[-1].model_copy(update={"quote": quote})
        if large:
            add(
                "Sales",
                80,
                {"taskType": "agent-order-review"},
                quote_denials,
                [
                    "LARGE_AGENT_ORDER",
                    "ROUTE_STRATEGIC_ACCOUNT_TEAM"
                    if context.accountTier == "strategic"
                    else "ROUTE_INSIDE_SALES",
                ],
            )
        if context.severeCase:
            add(
                "Service",
                95,
                {"taskType": "service-recovery"},
                [],
                ["CRITICAL_CASE_OPEN", "AGENT_PURCHASE_DURING_CASE"],
            )
    if assess:
        # Governed personalization (ADR-012): a configured model may write the approved template's
        # slots; deterministic policy checks every slot. The decision stores the exact message, so
        # approval binds it and execution re-checks and sends it unchanged.
        # The tenant's content model writes copy; the deterministic baseline if it has none.
        source = advisor if writer is None or advisor is not gateway else writer
        personalizer = (
            cast(Personalizer, source) if callable(getattr(source, "personalize", None)) else None
        )

        def message(journey: str) -> Any:
            # Approved offers (ADR-014): only offers that pass every rule reach the composer.
            offers = eligible_offers(journey, context, tenant, offer_usage or OfferUsage(), now())
            return compose(
                journey,
                context,
                personalizer,
                offers,
                lambda o: offer_arm(tenant.tenantId, context.customerRef, o),
            )

        candidates = [
            c.model_copy(update={"message": message(c.parameters["journeyId"])})
            if c.tool == "trigger_approved_journey" and c.disposition == "eligible"
            else c
            for c in candidates
        ]
    candidates.sort(key=lambda c: (-c.score, c.domain))
    return Plan(candidates, agents, list(bundles.values()) if assess else [])
