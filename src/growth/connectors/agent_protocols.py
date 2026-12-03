"""Agent commerce protocol adapters (ADR-015).

Map UCP-style and ACP-style agent requests onto the neutral ``AgentMandate`` and
``AgentPurchaseRequest`` contract, so the policy gateway never depends on one protocol.

These are illustrative field mappings for the demonstration: they are NOT validated against
any published version of the Universal Commerce Protocol or the Agentic Commerce Protocol,
and no conformance is claimed. They never call an external endpoint. A production adapter
would pin a specification version, verify the platform's signatures and add conformance
tests against that version.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from growth.enterprise.contracts import AgentMandate, AgentPurchaseRequest


def _minor(value: Any) -> Decimal:
    return (Decimal(int(value)) / 100).quantize(Decimal("0.01"))


def from_ucp(envelope: dict[str, Any], verified: bool) -> tuple[AgentMandate, AgentPurchaseRequest]:
    """UCP-style envelope: {agent, mandate: {...}, cart: {items, delivery}} (illustrative).

    ``verified`` is the outcome of the platform's signature check, done outside this mapper.
    """
    agent, mandate, cart = envelope["agent"], envelope["mandate"], envelope["cart"]
    neutral = AgentMandate(
        mandateId=mandate["id"],
        agentId=agent["id"],
        agentPlatform="ucp",
        principal=mandate["on_behalf_of"],
        scope={"checkout": "purchase", "quote": "quote"}.get(mandate["intent"], "browse"),
        maxAmount=_minor(mandate["limit"]["amount_minor"]),
        currency=mandate["limit"]["currency"],
        allowedMerchants=list(mandate["merchants"]),
        expiresAt=datetime.fromisoformat(mandate["expires_at"]),
        offersAllowed=bool(mandate.get("accept_promotions", False)),
        verification="revoked"
        if mandate.get("revoked")
        else "verified"
        if verified
        else "unverified",
    )
    request = AgentPurchaseRequest(
        requestId=envelope["request_id"],
        mandateId=neutral.mandateId,
        intent="purchase" if mandate["intent"] == "checkout" else "quote",
        lines=[{"productRef": i["sku"], "quantity": i["quantity"]} for i in cart["items"]],
        deliverBy=datetime.fromisoformat(cart["delivery"]["by"]) if cart.get("delivery") else None,
    )
    return neutral, request


def from_acp(payload: dict[str, Any], verified: bool) -> tuple[AgentMandate, AgentPurchaseRequest]:
    """ACP-style checkout session: {buyer, items, payment: {delegated: {...}}} (illustrative)."""
    delegated = payload["payment"]["delegated"]
    neutral = AgentMandate(
        mandateId=delegated["allowance_id"],
        agentId=payload["agent_id"],
        agentPlatform="acp",
        principal=payload["buyer"]["customer_ref"],
        scope="purchase" if payload.get("mode", "checkout") == "checkout" else "quote",
        maxAmount=_minor(delegated["max_amount"]),
        currency=delegated["currency"],
        allowedMerchants=[delegated["merchant_id"]],
        expiresAt=datetime.fromisoformat(delegated["expires_at"]),
        offersAllowed=bool(payload.get("promotions_allowed", False)),
        verification="verified" if verified else "unverified",
    )
    request = AgentPurchaseRequest(
        requestId=payload["id"],
        mandateId=neutral.mandateId,
        intent="purchase" if payload.get("mode", "checkout") == "checkout" else "quote",
        lines=[{"productRef": i["id"], "quantity": i["quantity"]} for i in payload["items"]],
        deliverBy=datetime.fromisoformat(payload["fulfillment"]["deliver_by"])
        if payload.get("fulfillment", {}).get("deliver_by")
        else None,
    )
    return neutral, request
