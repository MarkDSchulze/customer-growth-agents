"""Microsoft Dynamics 365 (Dataverse Web API) CRM and service adapter.

Reads contact, parent account, open leads, open opportunities, active service cases (incidents)
and existing Growth OS seller tasks, and optionally upserts an internal Task by a verified
alternate key in a sandbox environment. Opportunity, forecast and pipeline data are read-only:
the operation guard contains no write operation for them, so they cannot be reached even with
an over-privileged application user.
"""

import re
from typing import Any, Literal

import httpx
from pydantic import Field, SecretStr, model_validator

from growth.adapters import AmbiguousVendorError, PermanentVendorError, RetryableVendorError
from growth.connectors.contract import Operation, OperationGuard, classify, https_origin
from growth.connectors.http import TokenProvider, entra_client_credentials, guarded_json, new_client
from growth.contracts import DTO
from growth.enterprise.contracts import Purpose, Scope, Tool
from growth.enterprise.execution import validate_parameters

GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
LOGICAL = r"^[a-z][a-z0-9_]{1,63}$"
TASK_SUBJECTS = {
    "create_seller_task": "Growth: qualified follow-up",
    "create_service_recovery_task": "Growth: service recovery",
}


class EntraCredentials(DTO):
    tenantId: str = Field(pattern=f"^{GUID}$")
    clientId: str = Field(pattern=f"^{GUID}$")
    clientSecret: SecretStr


class DynamicsConfig(DTO):
    environmentUrl: str
    environmentType: Literal["sandbox", "production"]
    apiVersion: str = Field(default="v9.2", pattern=r"^v9\.[0-9]$")
    accessToken: SecretStr | None = None
    entra: EntraCredentials | None = None
    contactId: str = ""
    fitScoreAttribute: str | None = Field(default=None, pattern=LOGICAL)
    engagementAttribute: str | None = Field(default=None, pattern=LOGICAL)
    strategicAccountAttribute: str | None = Field(default=None, pattern=LOGICAL)
    strategicValues: list[int] = Field(default_factory=list, max_length=10)
    purposeConsentAttributes: dict[Purpose, str] = Field(default_factory=dict)
    advertisingConsentAttribute: str | None = Field(default=None, pattern=LOGICAL)
    taskKeyAttribute: str = Field(default="growth_actionkey", pattern=LOGICAL)

    @model_validator(mode="after")
    def auth_and_mappings(self) -> "DynamicsConfig":
        if (self.accessToken is None) == (self.entra is None):
            raise ValueError("DYNAMICS_EXACTLY_ONE_AUTH_METHOD")
        if any(not re.fullmatch(LOGICAL, v) for v in self.purposeConsentAttributes.values()):
            raise ValueError("DYNAMICS_CONSENT_MAPPING_INVALID")
        return self


class DynamicsConnector:
    provider = "Microsoft Dynamics 365"

    def __init__(
        self,
        tenant: str,
        region: str,
        config: DynamicsConfig,
        allow_writes: bool = False,
        client: httpx.Client | None = None,
        tokens: TokenProvider | None = None,
    ):
        origin = https_origin(config.environmentUrl, (".dynamics.com",), "DYNAMICS_URL_INVALID")
        if not re.fullmatch(r"https://[a-z0-9-]+\.crm[0-9]*\.dynamics\.com", origin):
            raise ValueError("DYNAMICS_URL_INVALID")
        if not re.fullmatch(GUID, config.contactId):
            raise ValueError("DYNAMICS_CONTACT_ID_INVALID")
        # Task writes are possible only for an environment declared as a sandbox.
        writes = allow_writes and config.environmentType == "sandbox"
        self.tenant, self.region, self.config, self.writes = tenant, region, config, writes
        self.client = client or new_client()
        if tokens is not None:
            self.tokens = tokens
        elif config.accessToken is not None:
            self.tokens = TokenProvider.static(config.accessToken)
        elif config.entra is not None:
            self.tokens = entra_client_credentials(
                config.entra.tenantId,
                config.entra.clientId,
                config.entra.clientSecret,
                f"{origin}/.default",
                self.client,
            )
        else:
            raise ValueError("DYNAMICS_EXACTLY_ONE_AUTH_METHOD")
        api = f"/api/data/{config.apiVersion}"
        self.url = origin + api
        key = re.escape(config.taskKeyAttribute)
        p = re.escape(api)
        self.guard = OperationGuard(
            origin,
            (
                Operation(name="read_contact", method="GET", path=f"{p}/contacts\\({GUID}\\)"),
                Operation(name="read_account", method="GET", path=f"{p}/accounts\\({GUID}\\)"),
                Operation(name="read_leads", method="GET", path=f"{p}/leads"),
                Operation(name="read_opportunities", method="GET", path=f"{p}/opportunities"),
                Operation(name="read_incidents", method="GET", path=f"{p}/incidents"),
                Operation(name="read_tasks", method="GET", path=f"{p}/tasks"),
                Operation(
                    name="read_task_by_key",
                    method="GET",
                    path=f"{p}/tasks\\({key}='[a-f0-9]{{64}}'\\)",
                ),
                Operation(
                    name="read_task_keys",
                    method="GET",
                    path=f"{p}/EntityDefinitions\\(LogicalName='task'\\)/Keys",
                ),
                Operation(
                    name="upsert_task_by_key",
                    method="PATCH",
                    path=f"{p}/tasks\\({key}='[a-f0-9]{{64}}'\\)",
                    write=True,
                ),
            ),
            allow_writes=writes,
        )

    def _scope(self, scope: Scope) -> None:
        if scope.tenantId != self.tenant or scope.region != self.region:
            raise PermanentVendorError("CONNECTOR_SCOPE_MISMATCH")

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        value = guarded_json(
            self.client,
            self.guard,
            "GET",
            self.url + path,
            params=params,
            headers={
                "Authorization": f"Bearer {self.tokens.token()}",
                "OData-MaxVersion": "4.0",
                "OData-Version": "4.0",
                "Accept": "application/json",
            },
        )
        if not isinstance(value, dict):
            raise ValueError("PROVIDER_SCHEMA_INVALID")
        return value

    def _rows(self, path: str, filter_: str, select: str, top: int) -> list[dict[str, Any]]:
        value = self._get(path, {"$filter": filter_, "$select": select, "$top": str(top)})
        rows = value.get("value")
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise ValueError("PROVIDER_SCHEMA_INVALID")
        return rows

    def read(self, scope: Scope) -> dict[str, Any]:
        """CRM/service context. Raises ValueError/HTTPError on failure (caller fails closed)."""
        self._scope(scope)
        cfg, cid = self.config, self.config.contactId
        fields = ["contactid", "donotbulkemail", "donotemail", "_parentcustomerid_value"]
        fields += [
            a
            for a in (
                cfg.fitScoreAttribute,
                cfg.engagementAttribute,
                cfg.advertisingConsentAttribute,
            )
            if a
        ]
        fields += list(cfg.purposeConsentAttributes.values())
        contact = self._get(f"/contacts({cid})", {"$select": ",".join(dict.fromkeys(fields))})
        if str(contact.get("contactid", "")).lower() != cid.lower():
            raise ValueError("PROVIDER_IDENTITY_MISMATCH")
        tier = "self_service"
        parent = contact.get("_parentcustomerid_value")
        if cfg.strategicAccountAttribute and isinstance(parent, str) and re.fullmatch(GUID, parent):
            account = self._get(
                f"/accounts({parent})", {"$select": f"accountid,{cfg.strategicAccountAttribute}"}
            )
            if account.get(cfg.strategicAccountAttribute) in cfg.strategicValues:
                tier = "strategic"
        # GUIDs are validated above; OData literals cannot carry injected syntax.
        leads = self._rows(
            "/leads",
            f"_parentcontactid_value eq {cid} and statecode eq 0",
            "leadid,leadqualitycode",
            5,
        )
        opportunities = self._rows(
            "/opportunities",
            f"_parentcontactid_value eq {cid} and statecode eq 0",
            "opportunityid",
            1,
        )
        incidents = self._rows(
            "/incidents",
            f"_customerid_value eq {cid} and statecode eq 0",
            "incidentid,prioritycode",
            50,
        )
        tasks = self._rows(
            "/tasks",
            f"_regardingobjectid_value eq {cid} and statecode eq 0 and "
            f"subject eq '{TASK_SUBJECTS['create_seller_task']}'",
            "activityid",
            1,
        )
        quality = {1: 90, 2: 65, 3: 30}  # Dataverse lead quality: hot, warm, cold
        fit = contact.get(cfg.fitScoreAttribute) if cfg.fitScoreAttribute else None
        lead_fit = (
            int(fit)
            if isinstance(fit, int | float)
            else max([quality.get(int(r.get("leadqualitycode") or 0), 0) for r in leads] or [0])
        )
        engagement = contact.get(cfg.engagementAttribute) if cfg.engagementAttribute else None
        purposes = [
            p for p, attr in cfg.purposeConsentAttributes.items() if contact.get(attr) is True
        ]
        return {
            "leadFit": max(0, min(100, lead_fit)),
            "engagement": max(0, min(100, int(engagement)))
            if isinstance(engagement, int | float)
            else 0,
            "accountTier": tier,
            "openOpportunity": bool(opportunities),
            # Dataverse incident priority 1 = High.
            "severeCase": any(r.get("prioritycode") == 1 for r in incidents),
            "serviceRecovered": not incidents,
            "sellerTaskExists": bool(tasks),
            "consent": {
                "purposeAllowed": purposes,
                "emailConsent": contact.get("donotbulkemail") is False
                and contact.get("donotemail") is False,
                "advertisingConsent": bool(cfg.advertisingConsentAttribute)
                and contact.get(cfg.advertisingConsentAttribute or "") is True,
                "identityKnown": True,
            },
        }

    def _task_path(self, key: str) -> str:
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise PermanentVendorError("IDEMPOTENCY_KEY_INVALID")
        return f"/tasks({self.config.taskKeyAttribute}='{key}')"

    def status(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str | None:
        self._scope(scope)
        if tool not in TASK_SUBJECTS:
            raise PermanentVendorError("DYNAMICS_TOOL_DENIED")
        try:
            row = self._get(self._task_path(key), {"$select": "activityid"})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise AmbiguousVendorError("DYNAMICS_STATUS_UNCONFIRMED") from None
        except (httpx.HTTPError, ValueError):
            raise AmbiguousVendorError("DYNAMICS_STATUS_UNCONFIRMED") from None
        activity = row.get("activityid")
        if not isinstance(activity, str) or not re.fullmatch(GUID, activity):
            raise AmbiguousVendorError("DYNAMICS_STATUS_UNCONFIRMED")
        return f"dynamics-{activity.lower()}"

    def execute(self, scope: Scope, key: str, tool: Tool, payload: dict[str, str]) -> str:
        self._scope(scope)
        validate_parameters(tool, payload)
        if tool not in TASK_SUBJECTS or not self.writes:
            raise PermanentVendorError("DYNAMICS_TOOL_DENIED")
        try:
            keys = self._get(
                "/EntityDefinitions(LogicalName='task')/Keys", {"$select": "KeyAttributes"}
            )
            verified = any(
                r.get("KeyAttributes") == [self.config.taskKeyAttribute]
                for r in keys.get("value", [])
                if isinstance(r, dict)
            )
        except (httpx.HTTPError, ValueError):
            raise RetryableVendorError("DYNAMICS_METADATA_UNAVAILABLE") from None
        if not verified:
            raise PermanentVendorError("DYNAMICS_IDEMPOTENCY_NOT_VERIFIED")
        body = {
            "subject": TASK_SUBJECTS[tool],
            "prioritycode": 1,
            "regardingobjectid_contact@odata.bind": f"/contacts({self.config.contactId})",
        }
        try:
            guarded_json(
                self.client,
                self.guard,
                "PATCH",
                self.url + self._task_path(key),
                json_body=body,
                headers={
                    "Authorization": f"Bearer {self.tokens.token()}",
                    "OData-Version": "4.0",
                    "Prefer": "return=representation",
                },
            )
        except PermanentVendorError:
            raise
        except httpx.HTTPError as exc:
            raise classify(exc, operation_is_write=True) from None
        except ValueError:
            pass  # 204 No Content has no JSON body; acceptance is confirmed by status below.
        external = self.status(scope, key, tool, payload)
        if not external:
            raise AmbiguousVendorError("DYNAMICS_ACK_UNKNOWN")
        return external
