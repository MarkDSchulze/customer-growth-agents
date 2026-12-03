"""Approved offers (ADR-014).

The business defines offers in tenant policy; deterministic rules decide who qualifies; AI
reasoning may choose one eligible offer, or none; the approved wording is inserted verbatim;
costly offers wait for a person; and every offer is rechecked just before sending. A share of
offer-eligible customers receives the same message without the offer, so the offer's
incremental effect can be measured.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from growth.enterprise.contracts import CustomerContext, Offer, TenantConfig
from growth.enterprise.storage import aware, digest


@dataclass(frozen=True)
class OfferUsage:
    """Usage known at planning time: grants per offer and this customer's last offer."""

    grants: dict[str, int] = field(default_factory=dict)
    last_offer_at: datetime | None = None


def audience_ok(offer: Offer, context: CustomerContext) -> bool:
    checks = {
        "any": True,
        "hesitant": context.engagement < 60,
        "engaged": context.engagement >= 60,
        "business": context.accountTier == "strategic",
    }
    return any(checks[a] for a in offer.audiences)


def blockers(
    offer: Offer, context: CustomerContext, at: datetime, usage: OfferUsage | None = None
) -> list[str]:
    """Deterministic reasons this customer may not receive this offer now (empty = eligible)."""
    reasons = []
    if offer.validFrom and aware(offer.validFrom) > at:
        reasons.append("OFFER_NOT_STARTED")
    if offer.validUntil and aware(offer.validUntil) <= at:
        reasons.append("OFFER_EXPIRED")
    if context.severeCase:
        reasons.append("OFFER_SERVICE_CASE_OPEN")
    if context.ordered:
        reasons.append("OFFER_ALREADY_ORDERED")
    if not context.emailConsent:
        reasons.append("OFFER_NO_CONSENT")
    if not audience_ok(offer, context):
        reasons.append("OFFER_AUDIENCE")
    products = [p for p in context.products if p.inStock and p.entitled and p.priceCurrent]
    if not products:
        reasons.append("OFFER_NO_ELIGIBLE_PRODUCT")
    # Margin floor: every product the offer would apply to must keep the minimum margin.
    elif any(
        p.marginRate is None or p.marginRate - offer.costRate < offer.minMarginRate
        for p in products
    ):
        reasons.append("OFFER_MARGIN_FLOOR")
    if usage is not None:
        if usage.grants.get(offer.id, 0) >= offer.maxGrants:
            reasons.append("OFFER_BUDGET_EXHAUSTED")
        if usage.last_offer_at and aware(usage.last_offer_at) > at - timedelta(
            days=offer.maxPerCustomerDays
        ):
            reasons.append("OFFER_FREQUENCY")
    return reasons


def eligible(
    template_id: str,
    context: CustomerContext,
    config: TenantConfig,
    usage: OfferUsage,
    at: datetime,
) -> list[Offer]:
    return [
        o
        for o in config.offers
        if template_id in o.journeys and not blockers(o, context, at, usage)
    ]


def arm(tenant: str, customer: str, offer: Offer) -> Literal["offer", "holdout"]:
    """Stable randomized assignment per tenant, customer and offer."""
    draw = int(digest([tenant, customer, "offer", offer.id])[:16], 16) / 2**64
    return "holdout" if draw < offer.holdoutFraction else "offer"


def experiment(purpose: str, offer_id: str) -> str:
    return f"{purpose}:offer-{offer_id}"


def recheck(
    message: dict[str, Any], context: CustomerContext, config: TenantConfig, at: datetime
) -> list[str]:
    """Just before sending: the offer must still exist unchanged and still be eligible."""
    offer_id = message.get("offerId")
    if not offer_id:
        return []
    offer = next((o for o in config.offers if o.id == offer_id), None)
    if offer is None or offer.text != message.get("offerText"):
        return ["OFFER_CHANGED"]
    return blockers(offer, context, at)
