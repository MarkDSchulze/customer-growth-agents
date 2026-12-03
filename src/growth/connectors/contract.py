"""Vendor-neutral connector contract.

Every integration declares a typed descriptor (identity, scope, authentication, objects,
operations, purposes, limits, freshness, pagination, retry, errors, idempotency, audit events,
sandbox status and maturity) and routes every outbound HTTP call through an
``OperationGuard``. The guard is an allow-list: anything not declared, including mutations an
over-broad vendor credential would permit, is refused before a request is sent.

Core decisioning, policy and orchestration never import vendor modules; they depend only on the
small protocols in ``growth.enterprise`` (context resolver, executor, model gateway).
"""

import re
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import Field, model_validator

from growth.adapters import AmbiguousVendorError, PermanentVendorError, RetryableVendorError
from growth.contracts import DTO

Category = Literal[
    "ai_runtime",
    "crm_sales",
    "identity_cdp",
    "marketing_execution",
    "advertising_intelligence",
    "commerce",
    "erp_oms_pim",
    "analytics_measurement",
    "agent_commerce",
]
CATEGORY_LABELS: dict[str, str] = {
    "ai_runtime": "AI model and agent runtimes",
    "crm_sales": "CRM and Sales",
    "identity_cdp": "Customer identity and CDP",
    "marketing_execution": "Marketing automation and journey execution",
    "advertising_intelligence": "Advertising and media intelligence",
    "commerce": "Commerce",
    "erp_oms_pim": "ERP, OMS, product and inventory context",
    "analytics_measurement": "Analytics and measurement",
    "agent_commerce": "Agent commerce protocols",
}
Maturity = Literal[
    "interface_defined",
    "mock_implemented",
    "sandbox_integrated",
    "sandbox_validated",
    "production_capable_pending_approval",
    "production_validated",
]
MATURITY_ORDER: list[str] = list(Maturity.__args__)  # type: ignore[attr-defined]
MATURITY_DEFINITIONS: dict[str, str] = {
    "interface_defined": "Typed descriptor and protocol only; no client.",
    "mock_implemented": "Mock implementation and contract tests; no vendor API client.",
    "sandbox_integrated": "Client written to the documented vendor API with sandbox-only guards "
    "and contract tests against recorded responses; not yet run against a real account.",
    "sandbox_validated": "Executed against a real vendor sandbox with retained evidence.",
    "production_capable_pending_approval": "Sandbox validated plus security, privacy and "
    "business review complete; awaiting production approval.",
    "production_validated": "Operating in production with approved controls and evidence.",
}
AuthMethod = Literal[
    "oauth2_bearer",
    "oauth2_client_credentials",
    "api_key",
    "developer_token_oauth2",
    "hmac_webhook",
    "entra_id",
    "none",
]
ErrorClass = Literal["retryable", "permanent", "ambiguous", "unauthorized", "rate_limited"]


class Operation(DTO):
    """One allow-listed HTTP operation. ``path`` is a full-match regular expression."""

    name: str
    method: Literal["GET", "POST", "PATCH", "PUT", "DELETE"]
    path: str
    write: bool = False
    # Optional full-match pattern that a JSON or GraphQL query body must satisfy.
    body_pattern: str | None = None


class RateLimit(DTO):
    description: str
    retry_after_honored: bool = True


class ConnectorDescriptor(DTO):
    provider: str = Field(min_length=1, max_length=64)
    key: str = Field(pattern=r"^[a-z0-9_]{2,48}$")
    category: Category
    description: str
    tenant_scoped: bool = True
    region_scoped: bool = True
    auth: AuthMethod
    objects: list[str]
    read_operations: list[str]
    write_operations: list[str] = Field(default_factory=list)
    purposes: list[str] = Field(default_factory=list)
    consent_requirements: list[str] = Field(default_factory=list)
    rate_limits: RateLimit
    freshness: str
    pagination: str
    retry: str
    errors: dict[ErrorClass, str]
    idempotency: str
    audit_events: list[str]
    sandbox: str
    simulation: str
    maturity: Maturity
    evidence: list[str] = Field(default_factory=list)
    prohibited: list[str] = Field(default_factory=list)
    separate_read_and_execute_credentials: bool = False

    @model_validator(mode="after")
    def evidence_for_maturity(self) -> "ConnectorDescriptor":
        # Never promote above sandbox integration without recorded evidence.
        if (
            MATURITY_ORDER.index(self.maturity) >= MATURITY_ORDER.index("sandbox_validated")
            and not self.evidence
        ):
            raise ValueError("MATURITY_REQUIRES_EVIDENCE")
        return self


@dataclass(frozen=True)
class OperationGuard:
    """Allow-list enforcement for one connector instance and one origin."""

    origin: str
    operations: tuple[Operation, ...]
    allow_writes: bool = False

    def check(self, method: str, url: str, body: str | None = None) -> Operation:
        parsed = httpx.URL(url)
        origin = f"{parsed.scheme}://{parsed.host}" + (f":{parsed.port}" if parsed.port else "")
        if origin != self.origin:
            raise PermanentVendorError("OPERATION_ORIGIN_DENIED")
        for op in self.operations:
            if op.method != method.upper() or not re.fullmatch(op.path, parsed.path):
                continue
            if op.write and not self.allow_writes:
                raise PermanentVendorError("OPERATION_WRITE_NOT_ENABLED")
            if op.body_pattern is not None and (
                body is None or not re.fullmatch(op.body_pattern, body, flags=re.S)
            ):
                raise PermanentVendorError("OPERATION_BODY_DENIED")
            return op
        raise PermanentVendorError("OPERATION_NOT_ALLOWED")


def classify(exc: Exception, operation_is_write: bool = False) -> Exception:
    """Map transport and HTTP failures onto the shared error taxonomy."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 429:
            return RetryableVendorError("PROVIDER_RATE_LIMITED")
        if status in (401, 403):
            return PermanentVendorError("PROVIDER_UNAUTHORIZED")
        if status >= 500:
            return (
                AmbiguousVendorError("PROVIDER_ACK_UNKNOWN")
                if operation_is_write
                else RetryableVendorError("PROVIDER_UNAVAILABLE")
            )
        return PermanentVendorError("PROVIDER_REJECTED")
    if isinstance(exc, httpx.TransportError):
        return (
            AmbiguousVendorError("PROVIDER_ACK_UNKNOWN")
            if operation_is_write
            else RetryableVendorError("PROVIDER_UNAVAILABLE")
        )
    return PermanentVendorError("PROVIDER_SCHEMA_INVALID")


def https_origin(url: str, suffixes: tuple[str, ...], error: str) -> str:
    """Validate a configured base URL against approved host suffixes; return its origin."""
    parsed = httpx.URL(url)
    host = parsed.host or ""
    if (
        parsed.scheme != "https"
        or not host
        or parsed.userinfo
        or parsed.query
        or parsed.fragment
        or not any(host == s.lstrip(".") or host.endswith(s) for s in suffixes)
    ):
        raise ValueError(error)
    return f"https://{host}"
