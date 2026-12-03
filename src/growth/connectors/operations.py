"""Authoritative commerce and operational context interfaces.

``CommerceContext`` is the storefront contract (Shopify implements it today; commercetools,
Adobe Commerce and Salesforce Commerce Cloud are interface-defined). ``OperationalContext`` is
the read-only ERP / OMS / PIM contract for authoritative orders, inventory, prices, product
eligibility and fulfillment. When configured it overrides storefront values: a product the
authoritative system does not confirm is treated as unavailable (fail closed).

SAP and Oracle are reached through a tenant-operated, read-only HTTPS bridge that implements
the normalized contract below; Growth OS does not connect to ERP databases directly.
"""

import re
from typing import Any, Literal, Protocol

import httpx
from pydantic import Field, SecretStr

from growth.adapters import PermanentVendorError
from growth.connectors.contract import Operation, OperationGuard, https_origin
from growth.connectors.http import guarded_json, new_client
from growth.contracts import DTO, Currency
from growth.enterprise.contracts import Scope


class CommerceContext(Protocol):
    def read(self) -> dict[str, Any]:
        """Return ``ordered``, ``products`` (Product dicts) and ``identityKnown``."""
        ...


class ProductState(DTO):
    productRef: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")
    available: bool
    entitled: bool
    priceCurrent: bool
    currency: Currency


class OperationalSnapshot(DTO):
    """Normalized ERP/OMS/PIM response for one customer and a bounded set of products."""

    customerRef: str
    openOrder: bool
    recentOrder: bool
    fulfillment: Literal["none", "pending", "shipped", "delivered", "delayed", "exception"]
    products: list[ProductState] = Field(default_factory=list, max_length=50)
    asOf: str
    system: str = Field(pattern=r"^[A-Za-z0-9 ._-]{1,48}$")


class OperationalContext(Protocol):
    def read(self, scope: Scope, product_refs: list[str]) -> OperationalSnapshot: ...


class OperationalBridgeConfig(DTO):
    baseUrl: str
    allowedHosts: list[str] = Field(min_length=1, max_length=4)
    token: SecretStr
    system: Literal["SAP S/4HANA", "Oracle Fusion", "Oracle NetSuite", "Other ERP/OMS"]


class HttpOperationalContext:
    """Read-only bridge client: one GET per decision, no write operations exist."""

    def __init__(
        self,
        tenant: str,
        region: str,
        config: OperationalBridgeConfig,
        client: httpx.Client | None = None,
    ):
        origin = https_origin(config.baseUrl, tuple(config.allowedHosts), "OPS_BRIDGE_NOT_APPROVED")
        base = httpx.URL(config.baseUrl).path.rstrip("/")
        self.tenant, self.region, self.config = tenant, region, config
        self.url = origin + base + "/v1/operational-context"
        self.client = client or new_client()
        self.guard = OperationGuard(
            origin,
            (
                Operation(
                    name="read_operational_context",
                    method="GET",
                    path=re.escape(base) + "/v1/operational-context",
                ),
            ),
        )

    def read(self, scope: Scope, product_refs: list[str]) -> OperationalSnapshot:
        if scope.tenantId != self.tenant or scope.region != self.region:
            raise PermanentVendorError("CONNECTOR_SCOPE_MISMATCH")
        value = guarded_json(
            self.client,
            self.guard,
            "GET",
            self.url,
            params={
                "customerRef": scope.customerRef,
                "products": ",".join(product_refs[:50]),
                "purpose": scope.purpose,
            },
            headers={
                "Authorization": f"Bearer {self.config.token.get_secret_value()}",
                "X-Correlation-ID": scope.correlationId,
            },
        )
        snapshot = OperationalSnapshot.model_validate(value)
        if snapshot.customerRef != scope.customerRef:
            raise ValueError("PROVIDER_IDENTITY_MISMATCH")
        return snapshot


class SyntheticOperationalContext:
    """Deterministic mock for local development and CI."""

    def __init__(
        self, unavailable: set[str] | None = None, delayed: bool = False, ordered: bool = False
    ):
        self.unavailable, self.delayed, self.ordered = unavailable or set(), delayed, ordered

    def read(self, scope: Scope, product_refs: list[str]) -> OperationalSnapshot:
        from growth.db import now

        return OperationalSnapshot(
            customerRef=scope.customerRef,
            openOrder=False,
            recentOrder=self.ordered,
            fulfillment="delayed" if self.delayed else "none",
            asOf=now().isoformat(),
            system="Synthetic ERP",
            products=[
                ProductState(
                    productRef=r,
                    available=r not in self.unavailable,
                    entitled=True,
                    priceCurrent=True,
                    currency="USD",
                )
                for r in product_refs
            ],
        )


def overlay(context: dict[str, Any], snapshot: OperationalSnapshot) -> dict[str, Any]:
    """Apply authoritative operational state over storefront context (fail closed)."""
    states = {p.productRef: p for p in snapshot.products}
    products = []
    for product in context.get("products", []):
        state = states.get(product["productRef"])
        products.append(
            {
                **product,
                "inStock": bool(state and state.available and product.get("inStock", True)),
                "entitled": bool(state and state.entitled and product.get("entitled", True)),
                "priceCurrent": bool(
                    state and state.priceCurrent and product.get("priceCurrent", True)
                ),
            }
        )
    if not context.get("products"):
        products = [
            {
                "productRef": p.productRef,
                "inStock": p.available,
                "entitled": p.entitled,
                "priceCurrent": p.priceCurrent,
                "currency": p.currency,
            }
            for p in snapshot.products
        ]
    return {
        **context,
        "products": products,
        "ordered": bool(context.get("ordered")) or snapshot.recentOrder or snapshot.openOrder,
        "fulfillmentDelayed": snapshot.fulfillment in ("delayed", "exception"),
    }
