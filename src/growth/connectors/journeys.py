"""Marketing journey execution adapters.

Growth OS never designs or edits journeys. It triggers *existing, previously approved* journeys
in the tenant's marketing platform, after the deterministic gateway has rechecked eligibility.

``JourneyExecutor`` is the provider-neutral contract (the shared ``Executor`` protocol plus
``evidence``). Adobe Journey Optimizer is implemented; Salesforce Marketing Cloud Engagement
and Braze are interface-defined so a tenant without Journey Optimizer can be served without
changing core code. Real-Time CDP audience activation is deliberately *not* part of this module.
"""

import re
from typing import Literal, Protocol

import httpx
from pydantic import Field, SecretStr, model_validator

from growth.adapters import AmbiguousVendorError, PermanentVendorError
from growth.connectors.contract import Operation, OperationGuard, classify, https_origin
from growth.connectors.http import guarded_json, new_client
from growth.contracts import DTO
from growth.db import now
from growth.enterprise.contracts import Scope, Tool
from growth.enterprise.execution import external_reference, validate_parameters

GrowthJourney = Literal[
    "cart-recovery-v1", "lead-nurture-v1", "service-retention-v1", "onboarding-v1"
]
KEY = r"[a-f0-9]{64}"


class DeliveryEvidence(DTO):
    """Delivery is separate from acceptance: an accepted trigger may still not deliver."""

    state: Literal[
        "delivered", "pending", "failed", "suppressed_by_provider", "unknown", "simulated"
    ]
    provider: str
    observedAt: str
    journeyRef: str | None = None
    channel: str | None = None
    detail: str | None = None


class JourneyExecutor(Protocol):
    def status(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str | None: ...
    def execute(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str: ...
    def evidence(
        self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]
    ) -> DeliveryEvidence: ...


class JourneyMapping(DTO):
    """Explicit mapping from a Growth OS journey template to an approved provider journey."""

    eventId: str = Field(pattern=r"^[A-Za-z0-9_-]{8,128}$")
    journeyId: str = Field(pattern=r"^[A-Za-z0-9_-]{8,128}$")
    approvedJourneyVersion: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    # The provider journey must refuse re-entry so a reconciled duplicate cannot re-trigger it.
    reentryDisabled: Literal[True]


class JourneyOptimizerConfig(DTO):
    sandbox: str
    organizationId: str = Field(pattern=r"^[A-Za-z0-9@._-]{1,96}$")
    accessToken: SecretStr
    apiKey: SecretStr
    inletUrl: str
    schemaId: str = Field(pattern=r"^https://ns\.adobe\.com/[A-Za-z0-9_/.-]{1,200}$")
    datasetId: str = Field(pattern=r"^[A-Za-z0-9]{8,64}$")
    tenantNamespace: str = Field(pattern=r"^_[a-z0-9]{2,32}$")
    identityNamespace: str = Field(pattern=r"^[A-Za-z0-9_]{2,32}$")
    evidenceUrl: str
    evidenceHosts: list[str] = Field(min_length=1, max_length=4)
    evidenceToken: SecretStr
    journeys: dict[GrowthJourney, JourneyMapping] = Field(min_length=1)
    profileId: str = ""

    @model_validator(mode="after")
    def sandbox_only(self) -> "JourneyOptimizerConfig":
        if self.sandbox.lower() in ("", "prod", "production"):
            raise ValueError("AJO_NAMED_SANDBOX_REQUIRED")
        return self


class AdobeJourneyOptimizerExecutor:
    """Trigger approved, unitary event-triggered journeys through an Experience Platform
    streaming inlet; reconcile and read delivery evidence through a tenant-approved lookup
    over the Journey Optimizer step-event dataset.

    The streaming inlet has no idempotent status endpoint, so execution refuses to run without
    the evidence lookup: status must be checked before every trigger and after every
    ambiguous acknowledgement. The lookup must answer ``unknown`` (never ``not_found``) while
    ingestion lag could still hide a received event.
    """

    provider = "Adobe Journey Optimizer"

    def __init__(
        self,
        tenant: str,
        region: str,
        config: JourneyOptimizerConfig,
        client: httpx.Client | None = None,
    ):
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,96}", config.profileId):
            raise ValueError("AJO_PROFILE_REFERENCE_INVALID")
        inlet = https_origin(config.inletUrl, ("dcs.adobedc.net",), "AJO_INLET_NOT_APPROVED")
        inlet_path = httpx.URL(config.inletUrl).path
        if not re.fullmatch(r"/collection/[A-Za-z0-9]{16,128}", inlet_path):
            raise ValueError("AJO_INLET_NOT_APPROVED")
        evidence = https_origin(
            config.evidenceUrl, tuple(config.evidenceHosts), "AJO_EVIDENCE_NOT_APPROVED"
        )
        self.tenant, self.region, self.config = tenant, region, config
        self.client = client or new_client()
        self.inlet_guard = OperationGuard(
            inlet,
            (
                Operation(
                    name="trigger_unitary_event",
                    method="POST",
                    path=re.escape(inlet_path),
                    write=True,
                ),
            ),
            allow_writes=True,
        )
        base = httpx.URL(config.evidenceUrl).path.rstrip("/")
        self.evidence_url = evidence + base
        self.evidence_guard = OperationGuard(
            evidence,
            (
                Operation(
                    name="journey_event_evidence",
                    method="GET",
                    path=re.escape(base) + r"/v1/journey-events/" + KEY,
                ),
            ),
        )

    def _check(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> JourneyMapping:
        if scope.tenantId != self.tenant or scope.region != self.region:
            raise PermanentVendorError("CONNECTOR_SCOPE_MISMATCH")
        if tool != "trigger_approved_journey" or not re.fullmatch(KEY, key):
            raise PermanentVendorError("AJO_TOOL_DENIED")
        validate_parameters(tool, payload)
        mapping: JourneyMapping | None = next(
            (m for name, m in self.config.journeys.items() if name == payload["journeyId"]), None
        )
        if mapping is None:
            raise PermanentVendorError("AJO_JOURNEY_NOT_MAPPED")
        return mapping

    def _lookup(self, key: str) -> dict[str, object]:
        try:
            value = guarded_json(
                self.client,
                self.evidence_guard,
                "GET",
                f"{self.evidence_url}/v1/journey-events/{key}",
                headers={"Authorization": f"Bearer {self.config.evidenceToken.get_secret_value()}"},
            )
        except PermanentVendorError:
            raise
        except (httpx.HTTPError, ValueError):
            raise AmbiguousVendorError("AJO_STATUS_UNCONFIRMED") from None
        if not isinstance(value, dict):
            raise AmbiguousVendorError("AJO_STATUS_UNCONFIRMED")
        return value

    def status(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str | None:
        mapping = self._check(scope, key, tool, payload)
        value = self._lookup(key)
        if value.get("state") == "not_found":
            return None
        if value.get("state") == "accepted" and value.get("journeyId") == mapping.journeyId:
            return external_reference(f"ajo-{key[:48]}")
        raise AmbiguousVendorError("AJO_STATUS_UNCONFIRMED")

    def execute(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str:
        mapping = self._check(scope, key, tool, payload)
        cfg = self.config
        # Only references and governance metadata leave Growth OS; no free-form content.
        event = {
            "header": {
                "schemaRef": {
                    "id": cfg.schemaId,
                    "contentType": "application/vnd.adobe.xed-full+json;version=1",
                },
                "imsOrgId": cfg.organizationId,
                "datasetId": cfg.datasetId,
                "source": {"name": "growth-os"},
            },
            "body": {
                "xdmMeta": {
                    "schemaRef": {
                        "id": cfg.schemaId,
                        "contentType": "application/vnd.adobe.xed-full+json;version=1",
                    }
                },
                "xdmEntity": {
                    "_id": key,
                    "timestamp": now().isoformat(),
                    "eventType": "growthOs.approvedJourneyTrigger",
                    "identityMap": {
                        cfg.identityNamespace: [{"id": cfg.profileId, "primary": True}]
                    },
                    "_experience": {"campaign": {"orchestration": {"eventID": mapping.eventId}}},
                    cfg.tenantNamespace: {
                        "growthOs": {
                            "journeyTemplate": payload["journeyId"],
                            "journeyVersion": mapping.approvedJourneyVersion,
                            "purpose": scope.purpose,
                            "policyVersion": scope.policyVersion,
                            "correlationId": scope.correlationId,
                        }
                    },
                },
            },
        }
        try:
            result = guarded_json(
                self.client,
                self.inlet_guard,
                "POST",
                cfg.inletUrl,
                json_body=event,
                headers={
                    "Authorization": f"Bearer {cfg.accessToken.get_secret_value()}",
                    "x-api-key": cfg.apiKey.get_secret_value(),
                    "x-gw-ims-org-id": cfg.organizationId,
                    "x-sandbox-name": cfg.sandbox,
                },
            )
        except PermanentVendorError:
            raise
        except httpx.HTTPError as exc:
            raise classify(exc, operation_is_write=True) from None
        except ValueError:
            raise AmbiguousVendorError("AJO_ACK_UNKNOWN") from None
        # The inlet acknowledges receipt with a transaction ID; that is the acceptance receipt.
        if not isinstance(result, dict) or not isinstance(result.get("xactionId"), str):
            raise AmbiguousVendorError("AJO_ACK_UNKNOWN")
        return external_reference(f"ajo-{key[:48]}")

    def evidence(
        self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]
    ) -> DeliveryEvidence:
        mapping = self._check(scope, key, tool, payload)
        value = self._lookup(key)
        delivery = value.get("delivery")
        if not isinstance(delivery, dict) or value.get("journeyId") != mapping.journeyId:
            return DeliveryEvidence(
                state="unknown",
                provider=self.provider,
                observedAt=now().isoformat(),
                journeyRef=mapping.journeyId,
            )
        state = delivery.get("state")
        return DeliveryEvidence(
            state=state
            if state in ("delivered", "pending", "failed", "suppressed_by_provider")
            else "unknown",
            provider=self.provider,
            observedAt=now().isoformat(),
            journeyRef=mapping.journeyId,
            channel=delivery.get("channel")
            if delivery.get("channel") in ("email", "push", "sms", "in_app", "web")
            else None,
        )


def simulated_evidence(provider: str = "Synthetic simulation adapter") -> DeliveryEvidence:
    return DeliveryEvidence(
        state="simulated",
        provider=provider,
        observedAt=now().isoformat(),
        detail="Simulated acceptance only; this is not evidence of delivery to a customer.",
    )


__all__ = [
    "AdobeJourneyOptimizerExecutor",
    "DeliveryEvidence",
    "JourneyExecutor",
    "JourneyMapping",
    "JourneyOptimizerConfig",
    "simulated_evidence",
]
