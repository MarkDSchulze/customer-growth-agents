"""Agentic commerce (ADR-015): customers' AI agents as a governed sales channel.

A customer's (or account's) AI agent presents a mandate: who it acts for, what it may do, up
to what amount, with which merchants, until when, and whether it may accept offers. Growth OS
decides mandate validity with deterministic rules only, shows the agent governed facts (price,
stock, delivery promise, return policy and approved offers verbatim), issues a sealed quote and
creates a checkout through the simulation commerce adapter. Large orders wait for a person, and
the policy gateway rechecks mandate, quote, price, stock and service state before execution.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from growth.enterprise.contracts import (
    AgentMandate,
    AgentPurchaseRequest,
    AgentQuote,
    CustomerContext,
    Offer,
    Product,
    QuoteLine,
    TenantConfig,
)
from growth.enterprise.messaging import display_name
from growth.enterprise.offers import OfferUsage, blockers
from growth.enterprise.storage import aware, digest

AGENT_JOURNEY = "agent-commerce"  # offers apply to agent purchases when they list this journey
CENT = Decimal("0.01")
SCOPES = {"browse": 0, "quote": 1, "purchase": 2}


@dataclass(frozen=True)
class AgentRequestView:
    """What planning needs about an agent request: the mandate as verified and the request."""

    mandate: AgentMandate
    request: AgentPurchaseRequest


def mandate_refusals(
    mandate: AgentMandate,
    config: TenantConfig,
    context: CustomerContext | None,
    at: datetime,
    need: str = "browse",
    amount: Decimal | None = None,
) -> list[str]:
    """Deterministic reasons an agent may not act now. Empty means the mandate is valid."""
    reasons = []
    if not config.agentCommerceEnabled or "agent_commerce" not in config.allowedPurposes:
        reasons.append("AGENT_COMMERCE_DISABLED")
    if mandate.agentPlatform not in config.agentPlatforms:
        reasons.append("AGENT_PLATFORM_NOT_ALLOWED")
    if mandate.agentId not in config.agentIds:
        reasons.append("AGENT_UNKNOWN")
    if mandate.verification == "unverified":
        reasons.append("AGENT_UNVERIFIED")
    if mandate.verification == "revoked":
        reasons.append("MANDATE_REVOKED")
    if aware(mandate.expiresAt) <= at:
        reasons.append("MANDATE_EXPIRED")
    if SCOPES[mandate.scope] < SCOPES[need]:
        reasons.append("MANDATE_SCOPE_INSUFFICIENT")
    if config.brand not in mandate.allowedMerchants:
        reasons.append("MANDATE_MERCHANT_NOT_ALLOWED")
    if context is None or not context.identityKnown or context.customerRef != mandate.principal:
        reasons.append("MANDATE_PRINCIPAL_MISMATCH")
    if amount is not None and amount > mandate.maxAmount:
        reasons.append("MANDATE_AMOUNT_EXCEEDED")
    return reasons


def product_facts(product: Product, at: datetime, config: TenantConfig) -> dict[str, Any]:
    """Structured, governed facts an agent may read. No model-written claims or persuasion."""
    promise = (
        at + timedelta(days=product.deliveryDays) if product.deliveryDays is not None else None
    )
    return {
        "productRef": product.productRef,
        "name": display_name(product),
        "price": str(product.price) if product.price is not None and product.priceCurrent else None,
        "currency": product.currency,
        "inStock": product.inStock,
        "stockQuantity": product.stockQuantity,
        "deliveryPromise": promise.date().isoformat() if promise else None,
        "returnPolicy": config.returnPolicy,
    }


def price_lines(
    request: AgentPurchaseRequest, context: CustomerContext
) -> tuple[list[QuoteLine], list[str], list[Product]]:
    lines, problems, products = [], [], []
    catalog = {p.productRef: p for p in context.products}
    for line in request.lines:
        p = catalog.get(line.productRef)
        if p is None:
            problems.append("PRODUCT_UNKNOWN")
            continue
        products.append(p)
        if not p.entitled:
            problems.append("NOT_ENTITLED")
        if not p.inStock or (p.stockQuantity is not None and p.stockQuantity < line.quantity):
            problems.append("OUT_OF_STOCK")
        if p.price is None or not p.priceCurrent:
            problems.append("PRICE_NOT_CURRENT")
            continue
        lines.append(
            QuoteLine(
                productRef=p.productRef,
                name=display_name(p),
                quantity=line.quantity,
                unitPrice=p.price,
                lineTotal=(p.price * line.quantity).quantize(CENT),
            )
        )
    return lines, list(dict.fromkeys(problems)), products


def delivery_promise(products: list[Product], at: datetime) -> datetime | None:
    days = [p.deliveryDays for p in products if p.deliveryDays is not None]
    return at + timedelta(days=max(days)) if days and len(days) == len(products) else None


def agent_offer(
    view: AgentRequestView,
    context: CustomerContext,
    config: TenantConfig,
    products: list[Product],
    usage: OfferUsage,
    at: datetime,
) -> Offer | None:
    """The approved offer this mandate qualifies for, if any. Deterministic, never generated."""
    if not view.mandate.offersAllowed:
        return None
    scoped = context.model_copy(update={"products": products})
    for offer in config.offers:
        if AGENT_JOURNEY in offer.journeys and not blockers(offer, scoped, at, usage):
            return offer
    return None


def seal(quote: dict[str, Any]) -> str:
    body = {k: v for k, v in quote.items() if k not in ("hash", "issuedAt", "validUntil")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def build_quote(
    view: AgentRequestView,
    context: CustomerContext,
    config: TenantConfig,
    usage: OfferUsage,
    at: datetime,
) -> tuple[AgentQuote | None, list[str]]:
    """Price the request from systems-of-record facts. Returns the quote and any blockers."""
    lines, problems, products = price_lines(view.request, context)
    promise = delivery_promise(products, at)
    if view.request.deliverBy and (promise is None or promise > aware(view.request.deliverBy)):
        problems.append("DELIVERY_INFEASIBLE")
    if problems or not lines:
        return None, problems or ["PRODUCT_UNKNOWN"]
    subtotal = sum((line.lineTotal for line in lines), Decimal("0")).quantize(CENT)
    offer = None if context.severeCase else agent_offer(view, context, config, products, usage, at)
    discount = (
        (subtotal * offer.costRate).quantize(CENT, rounding=ROUND_HALF_UP) if offer else Decimal(0)
    )
    fields: dict[str, Any] = {
        "requestId": view.request.requestId,
        "mandateId": view.mandate.mandateId,
        "lines": [line.model_dump(mode="json") for line in lines],
        "subtotal": str(subtotal),
        "offerId": offer.id if offer else None,
        "offerText": offer.text if offer else None,
        "discount": str(discount),
        "total": str(subtotal - discount),
        "currency": products[0].currency,
        "deliveryPromise": promise.date().isoformat() if promise else None,
        "deliverBy": view.request.deliverBy.isoformat() if view.request.deliverBy else None,
        "returnPolicy": config.returnPolicy,
    }
    # Stable quote ID: the same request priced the same way is the same quote (idempotency).
    quote_id = "q-" + digest([config.tenantId, fields])[:24]
    issued = at.replace(microsecond=0)
    quote = AgentQuote.model_validate(
        {
            **fields,
            "quoteId": quote_id,
            "deliveryPromise": promise,
            "deliverBy": view.request.deliverBy,
            "issuedAt": issued,
            "validUntil": issued + timedelta(minutes=config.agentQuoteValidityMinutes),
            "hash": "0" * 64,
        }
    )
    sealed = seal(quote_fields(quote.model_dump(mode="json")))
    return quote.model_copy(update={"hash": sealed}), []


def quote_fields(quote: dict[str, Any]) -> dict[str, Any]:
    """Canonical sealed content of a stored (JSON) quote."""
    return {
        "requestId": quote["requestId"],
        "mandateId": quote["mandateId"],
        "lines": [{k: str(v) for k, v in line.items()} for line in quote["lines"]],
        "subtotal": str(quote["subtotal"]),
        "offerId": quote.get("offerId"),
        "offerText": quote.get("offerText"),
        "discount": str(quote["discount"]),
        "total": str(quote["total"]),
        "currency": quote["currency"],
        "deliveryPromise": str(quote["deliveryPromise"])[:10]
        if quote.get("deliveryPromise")
        else None,
        "deliverBy": str(quote["deliverBy"])[:19] if quote.get("deliverBy") else None,
        "returnPolicy": quote["returnPolicy"],
        "quoteId": quote["quoteId"],
    }


def recheck(
    tool: str,
    quote: dict[str, Any] | None,
    view: AgentRequestView | None,
    context: CustomerContext,
    config: TenantConfig,
    at: datetime,
) -> list[str]:
    """Execution-time recheck for agent tools: mandate, quote, price, stock, offer, service."""
    if view is None:
        return ["AGENT_REQUEST_MISSING"]
    need = "purchase" if tool == "create_agent_checkout" else "quote"
    total = Decimal(str(quote["total"])) if quote else None
    reasons = mandate_refusals(view.mandate, config, context, at, need, total)
    if quote is None:
        return reasons + ["QUOTE_MISSING"]
    if seal(quote_fields(quote)) != quote.get("hash"):
        return reasons + ["QUOTE_ALTERED"]
    if aware(datetime.fromisoformat(str(quote["validUntil"]))) <= at:
        reasons.append("QUOTE_EXPIRED")
    lines, problems, _ = price_lines(view.request, context)
    reasons += problems
    fresh = {line.productRef: str(line.unitPrice) for line in lines}
    if any(fresh.get(q["productRef"]) not in (None, str(q["unitPrice"])) for q in quote["lines"]):
        reasons.append("QUOTE_PRICE_CHANGED")
    if tool == "create_agent_checkout" and context.severeCase:
        if config.agentCriticalCasePolicy == "hold":
            reasons.append("AGENT_PURCHASE_HELD_FOR_SERVICE")
    if quote.get("offerId"):
        offer = next((o for o in config.offers if o.id == quote["offerId"]), None)
        if offer is None or offer.text != quote.get("offerText") or not view.mandate.offersAllowed:
            reasons.append("OFFER_CHANGED")
        else:
            products = [p for p in context.products if p.productRef in fresh]
            reasons += blockers(offer, context.model_copy(update={"products": products}), at)
    return list(dict.fromkeys(reasons))


def payment_token(tenant: str, quote_id: str) -> str:
    """Simulated delegated-payment token. No payment provider is ever contacted."""
    return "simpay_" + digest([tenant, quote_id, "delegated-payment"])[:24]
