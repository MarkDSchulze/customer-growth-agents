from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import StreamingResponse

from growth.auth import Identity, require
from growth.engine import DomainError
from growth.enterprise.contracts import (
    AgentMandate,
    AgentOverride,
    AgentPurchaseRequest,
    ApprovalDecision,
    BudgetDraft,
    CustomerContext,
    IdentityBinding,
    ModelSelection,
    OutcomeEvent,
    SignalEvent,
    TenantConfig,
)
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import unit
from growth.enterprise.trust import with_notice


def routes(
    service: EnterpriseService,
    execution: str,
    source_bindings: str = "{}",
    runtime_mode: str = "development",
) -> APIRouter:
    router = APIRouter(prefix="/v2", tags=["Enterprise orchestration"])

    def reporting() -> Any:
        from growth.connectors.advertising import AdReportingRegistry

        # With no configured profiles, only synthetic reporting exists, and only in development.
        return service.ad_reporting or AdReportingRegistry(
            "{}", service.region, runtime_mode == "development"
        )

    @router.put("/tenants")
    def provision(body: TenantConfig, identity: Identity) -> dict[str, str]:
        require(identity, "platform_admin")
        service.provision(body, identity.subject)
        return {"tenantId": body.tenantId, "region": body.region}

    @router.put("/identity-bindings")
    def identity_binding(body: IdentityBinding, identity: Identity) -> dict[str, str]:
        require(identity, "admin")
        from uuid import uuid4

        from growth.enterprise.contracts import Scope
        from growth.enterprise.models import IdentityRecord
        from growth.enterprise.storage import digest, journal

        with unit(service.db, identity.tenant, body.customerRef) as session:
            config = service.config(session, identity.tenant, identity.region)
            if body.region != identity.region:
                raise DomainError("REGION_DENIED", 403)
            session.merge(
                IdentityRecord(
                    tenant=identity.tenant,
                    customer=body.customerRef,
                    shopify_customer=body.shopifyCustomer or "",
                    binding=body.model_dump(mode="json"),
                )
            )
            scope = Scope(
                tenantId=identity.tenant,
                region=identity.region,
                customerRef=body.customerRef,
                purpose="cart_recovery",
                correlationId=str(uuid4()),
                workflowId=digest([identity.tenant, body.customerRef, "identity"]),
                policyVersion=config.policyVersion,
                actor=identity.subject,
            )
            journal(session, scope, "identity.binding", "UPDATED")
        return {"status": "IDENTITY_BINDING_UPDATED"}

    @router.post("/webhooks/shopify/orders", status_code=202)
    async def shopify_order(request: Request) -> dict[str, Any]:
        from growth.adapters import PermanentVendorError

        if service.connector_registry is None:
            raise DomainError("WEBHOOK_CONNECTOR_NOT_CONFIGURED", 404)
        payload = bytearray()
        async for chunk in request.stream():
            payload.extend(chunk)
            if len(payload) > 65536:
                raise DomainError("SOURCE_MESSAGE_TOO_LARGE", 413)
        try:
            profile, order, occurred = service.connector_registry.authenticate_order(
                request.headers.get("X-Shopify-Shop-Domain", ""),
                request.headers.get("X-Shopify-Hmac-Sha256", ""),
                bytes(payload),
            )
        except (ValueError, KeyError, TypeError, PermanentVendorError):
            raise DomainError("SOURCE_SIGNATURE_OR_CONTRACT_DENIED", 401) from None
        accepted = service.record_order(
            profile.tenantId, profile.region, profile.customerRef, order, occurred
        )
        return {"accepted": accepted, "duplicate": not accepted}

    @router.post("/simulation/demo")
    def demo(
        identity: Identity, population: int = Query(default=0, ge=0, le=1000)
    ) -> dict[str, Any]:
        """Seed the deterministic synthetic enterprise; ``population`` adds the experiment
        cohort. Development runtime only."""
        require(identity, "admin")
        if runtime_mode != "development":
            raise DomainError("SYNTHETIC_FIXTURE_API_DISABLED", 403)
        from growth.enterprise.demo import epoch, seed

        workflows = seed(service, identity, execution, population)
        return {
            "workflows": workflows,
            "cohort": population,
            "epoch": epoch(service, identity.tenant),
        }

    @router.get("/simulation/directory")
    def directory(identity: Identity) -> dict[str, Any]:
        """Synthetic source records (people, products, accounts, cases, campaigns) for display.
        These stand in for systems of record; development runtime only."""
        require(identity, "viewer", "operator", "admin")
        if runtime_mode != "development":
            raise DomainError("SYNTHETIC_FIXTURE_API_DISABLED", 403)
        from growth.enterprise.demo_data import COHORT_SIZE
        from growth.enterprise.demo_data import directory as records

        with unit(service.db, identity.tenant) as session:
            config = service.config(session, identity.tenant, identity.region)
        return records(identity.tenant, config.policyVersion, config.holdoutFraction, COHORT_SIZE)

    @router.get("/tenant")
    def tenant(identity: Identity) -> dict[str, Any]:
        require(identity, "viewer", "operator", "admin", "platform_admin")
        with unit(service.db, identity.tenant) as session:
            config = service.config(session, identity.tenant, identity.region)
            return {
                **config.model_dump(),
                "killSwitch": service.killed(session, config),
                "runtimeRegion": service.region,
                "execution": execution,
                "liveActionsEnabled": False,
            }

    @router.post("/agent/mandates")
    def agent_mandate(body: AgentMandate, identity: Identity) -> dict[str, Any]:
        """An agent platform presents a customer's mandate; validity is decided by rules only."""
        require(identity, "producer", "admin")
        from growth.enterprise import agent_channel

        return with_notice(agent_channel.register_mandate(service, identity, body))

    @router.post("/agent/mandates/{mandate_id}/revoke")
    def agent_mandate_revoke(
        identity: Identity,
        mandate_id: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        require(identity, "producer", "admin")
        from growth.enterprise import agent_channel

        return with_notice(agent_channel.revoke_mandate(service, identity, mandate_id))

    @router.get("/agent/catalog")
    def agent_catalog(
        identity: Identity,
        mandate: str = Query(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        """Agent-legible catalog: governed facts and approved offers verbatim, nothing else."""
        require(identity, "producer", "operator", "admin")
        from growth.enterprise import agent_channel

        return with_notice(agent_channel.catalog(service, identity, mandate))

    @router.post("/agent/requests", status_code=202)
    def agent_request(body: AgentPurchaseRequest, identity: Identity) -> dict[str, Any]:
        require(identity, "producer", "admin")
        from growth.enterprise import agent_channel

        result = agent_channel.submit_request(service, identity, body)
        if execution == "inline" and result.get("workflowId") and not result.get("duplicate"):
            service.plan(identity.tenant, result["workflowId"])
            service.execute(identity.tenant, result["workflowId"])
        return with_notice(result)

    @router.get("/agent/requests/{request_id}")
    def agent_request_status(
        identity: Identity,
        request_id: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
        mandate: str = Query(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        """One request as its agent may see it: verdict, governed quote, checkout (ADR-016)."""
        require(identity, "producer", "admin")
        from growth.enterprise import agent_channel

        return with_notice(agent_channel.request_status(service, identity, request_id, mandate))

    @router.get("/agent/requests")
    def agent_requests(identity: Identity) -> dict[str, Any]:
        require(identity, "viewer", "operator", "admin", "platform_admin")
        from growth.enterprise import agent_channel

        return {"items": agent_channel.requests(service, identity)}

    @router.get("/models")
    def models(identity: Identity) -> dict[str, Any]:
        """Approved model profiles and this tenant's choice. No endpoints or credentials."""
        require(identity, "viewer", "operator", "admin", "platform_admin")
        with unit(service.db, identity.tenant) as session:
            config = service.config(session, identity.tenant, identity.region)
        return {
            "profiles": service.models.catalog(),
            "selection": {
                "reasoningModel": config.reasoningModel,
                "contentModel": config.contentModel,
            },
        }

    @router.put("/models/selection")
    def select_models(body: ModelSelection, identity: Identity) -> dict[str, str]:
        require(identity, "admin")
        updated = service.select_models(identity, body)
        return {"reasoningModel": updated.reasoningModel, "contentModel": updated.contentModel}

    @router.get("/glossary")
    def glossary(identity: Identity) -> dict[str, Any]:
        """Business glossary (ADR-020): the meaning, source and freshness of each context fact."""
        require(identity, "viewer", "operator", "admin", "platform_admin")
        from growth.enterprise.context import REQUIRED
        from growth.enterprise.context import glossary as terms

        return {**terms(), "requiredSources": {d: list(s) for d, s in REQUIRED.items()}}

    @router.get("/evals/latest")
    def evals_latest(identity: Identity) -> dict[str, Any]:
        """The committed agent-evaluation scorecard (ADR-017), read-only."""
        require(identity, "viewer", "operator", "admin")
        import json
        from pathlib import Path as FilePath

        path = FilePath(__file__).resolve().parents[3] / "evals" / "results" / "scorecard.json"
        if not path.exists():
            raise DomainError("EVALS_NOT_RUN", 404)
        result: dict[str, Any] = json.loads(path.read_text())
        return result

    @router.get("/agents")
    def agents(identity: Identity) -> dict[str, Any]:
        """Agent identities (ADR-019): owner, scope, kill switch and recent attributable actions."""
        require(identity, "viewer", "operator", "admin", "platform_admin")
        return service.agents(identity)

    @router.put("/agents/{agent_id}")
    def override_agent(
        body: AgentOverride,
        identity: Identity,
        agent_id: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        """Tenant admin narrows an agent's scope or disables it. Widening is refused (422)."""
        require(identity, "admin")
        return service.override_agent(identity, agent_id, body).model_dump(mode="json")

    @router.put("/simulation/context")
    def fixture(body: CustomerContext, identity: Identity) -> dict[str, str]:
        require(identity, "admin")
        if runtime_mode != "development":
            raise DomainError("SYNTHETIC_FIXTURE_API_DISABLED", 403)
        service.fixture(identity, body)
        return {"status": "SYNTHETIC_CONTEXT_UPDATED"}

    @router.post("/events", status_code=202)
    def ingest(body: SignalEvent, identity: Identity) -> dict[str, Any]:
        require(identity, "producer", "admin")
        import json

        binding = json.loads(source_bindings).get(body.source)
        if (
            not binding
            or binding.get("tenantId") != identity.tenant
            or binding.get("region") != identity.region
        ):
            raise DomainError("SOURCE_BINDING_DENIED", 403)
        result = service.ingest(identity, body)
        if execution == "inline":
            service.plan(identity.tenant, result["workflowId"])
            service.execute(identity.tenant, result["workflowId"])
        return result

    @router.post("/outcomes", status_code=202)
    def outcome(body: OutcomeEvent, identity: Identity) -> dict[str, Any]:
        """Authoritative business outcome used for measurement and order suppression."""
        require(identity, "producer", "admin")
        import json

        from growth.enterprise.measurement import record_outcome

        binding = json.loads(source_bindings).get(body.source)
        if (
            not binding
            or binding.get("tenantId") != identity.tenant
            or binding.get("region") != identity.region
        ):
            raise DomainError("SOURCE_BINDING_DENIED", 403)
        accepted = record_outcome(service, identity, body)
        return {"accepted": accepted, "duplicate": not accepted}

    @router.get("/catalog")
    def catalog(identity: Identity) -> dict[str, Any]:
        """Explanation catalog shared by the console; descriptive only, never authority."""
        require(identity, "viewer", "operator", "admin", "platform_admin")
        from growth.enterprise import explain

        return {
            "signals": explain.SIGNALS,
            "tools": explain.TOOLS,
            "reasons": {
                code: {"category": category, "explanation": text}
                for code, (category, text) in explain.REASONS.items()
            },
            "findings": explain.FINDINGS,
            "gatewayChecks": explain.GATEWAY_CHECKS,
        }

    @router.get("/measurement")
    def measurement(identity: Identity) -> dict[str, Any]:
        require(identity, "viewer", "operator", "admin")
        from growth.enterprise.measurement import report

        return report(service, identity)

    @router.get("/value")
    def value(identity: Identity) -> dict[str, Any]:
        """AI unit economics (ADR-018): metered cost, and value only from randomized holdouts."""
        require(identity, "viewer", "operator", "admin")
        from growth.enterprise.economics import value as economics

        return economics(service, identity)

    @router.get("/customers/{customer}/journey")
    def customer_journey(
        identity: Identity,
        customer: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        require(identity, "viewer", "operator", "admin")
        from growth.enterprise.measurement import journey

        return journey(service, identity, customer)

    @router.post("/customers/{customer}/human-contact", status_code=202)
    def human_contact(
        identity: Identity,
        customer: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
        request: str = Query(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        """The customer asked to reach a person (ADR-021): a service handoff task, and
        automated marketing contact paused for 72 hours. Idempotent per request ID."""
        require(identity, "producer", "admin")
        from growth.enterprise.trust import request_person

        result = request_person(service, identity, customer, request)
        if execution == "inline" and not result["duplicate"]:
            service.plan(identity.tenant, result["workflowId"])
            service.execute(identity.tenant, result["workflowId"])
        return result

    @router.get("/customers/{customer}/data-use")
    def customer_data_use(
        identity: Identity,
        customer: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$"),
    ) -> dict[str, Any]:
        """What was used to decide about this customer, in plain language (ADR-021)."""
        require(identity, "viewer", "operator", "admin")
        from growth.enterprise.trust import data_use

        return data_use(service, identity, customer)

    @router.get("/workflows/{wid}/trace")
    def workflow_trace(wid: str, identity: Identity) -> dict[str, Any]:
        require(identity, "operator", "admin")
        from growth.enterprise.measurement import trace

        return trace(service, identity, wid)

    @router.get("/workflows")
    def workflows(
        identity: Identity,
        cursor: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        state: str | None = Query(
            default=None,
            pattern=(
                "^(RECEIVED|PLANNED|EXECUTING|APPROVAL_PENDING|COMPLETED|SUPPRESSED|"
                "HOLDOUT|CANCELLED|EXPIRED|FAILED_REVIEW|DRY_RUN)$"
            ),
        ),
        customer: str | None = Query(default=None, min_length=1, max_length=96),
    ) -> dict[str, Any]:
        require(identity, "viewer", "operator", "admin")
        return service.list_workflows(identity, cursor, limit, state, customer)

    @router.get("/workflows/{wid}")
    def workflow(wid: str, identity: Identity) -> dict[str, Any]:
        require(identity, "viewer", "operator", "admin")
        return service.get(identity, wid)

    @router.post("/workflows/{wid}/plan")
    def plan(wid: str, identity: Identity) -> dict[str, Any]:
        require(identity, "operator", "admin")
        service.get(identity, wid)
        return service.plan(identity.tenant, wid, identity.subject)

    @router.post("/workflows/{wid}/execute")
    def execute(wid: str, identity: Identity, request: Request) -> dict[str, Any]:
        require(identity, "operator", "admin")
        service.get(identity, wid)
        if request.headers.get("Idempotency-Key") != wid:
            raise DomainError("IDEMPOTENCY_KEY_MUST_MATCH_WORKFLOW", 400)
        return service.execute(identity.tenant, wid)

    @router.post("/workflows/{wid}/approval")
    def approve(wid: str, body: ApprovalDecision, identity: Identity) -> dict[str, Any]:
        service.get(identity, wid)
        return service.approve(identity, wid, body.decision, body.planHash)

    @router.post("/workflows/{wid}/cancel")
    def cancel(wid: str, identity: Identity) -> dict[str, Any]:
        require(identity, "operator", "admin")
        service.get(identity, wid)
        return service.control(identity, wid, "cancel")

    @router.post("/workflows/{wid}/replay")
    def replay(wid: str, identity: Identity) -> dict[str, Any]:
        require(identity, "operator", "admin")
        service.get(identity, wid)
        return service.control(identity, wid, "replay")

    @router.get("/audit/export")
    def audit(identity: Identity) -> StreamingResponse:
        import json

        require(identity, "admin", "operator")
        records = service.iter_audit(identity)
        # Begin iteration before sending headers so authorization failures remain a JSON 403.
        first = next(records, None)

        def lines() -> Iterator[str]:
            if first is not None:
                yield json.dumps(first, sort_keys=True) + "\n"
            for record in records:
                yield json.dumps(record, sort_keys=True) + "\n"

        return StreamingResponse(
            lines(),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="growth-audit.ndjson"'},
        )

    @router.post("/advertising/budget-drafts")
    def budget_draft(body: BudgetDraft, identity: Identity) -> dict[str, Any]:
        require(identity, "operator", "admin")
        if "audience_activation" not in identity.purposes:
            raise DomainError("PURPOSE_DENIED", 403)
        with unit(service.db, identity.tenant) as session:
            service.config(session, identity.tenant, identity.region)
        from growth.enterprise.budgets import recommend

        return recommend(body)

    @router.get("/connectors/catalog")
    def connector_catalog(identity: Identity) -> dict[str, Any]:
        """Capability discovery across all eight integration categories."""
        require(identity, "viewer", "operator", "admin", "platform_admin")
        from growth.connectors.catalog import catalog

        configured = (
            service.connector_registry.configured(identity.tenant)
            if service.connector_registry
            else {}
        )
        for name in reporting().available(identity.tenant):
            configured[
                {
                    "google_ads": "google_ads",
                    "meta": "meta_ads",
                    "linkedin": "linkedin_ads",
                    "synthetic": "synthetic_ads",
                }[name]
            ] = True
        configured["synthetic_execution"] = True
        configured["outcome_ingestion"] = True
        providers = service.models.providers()
        configured["microsoft_foundry"] = "azure_foundry" in providers
        configured["openai_compatible"] = "openai_compatible" in providers
        return catalog(configured)

    @router.get("/advertising/performance")
    def advertising_performance(
        identity: Identity,
        provider: str = Query(pattern="^(google_ads|meta|linkedin|synthetic)$"),
        level: str = Query(default="campaign", pattern="^(account|campaign|ad_group|keyword|ad)$"),
        since: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
        until: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        """Normalized read-only reporting. There is no endpoint that changes media."""
        require(identity, "operator", "admin")
        if "audience_activation" not in identity.purposes:
            raise DomainError("PURPOSE_DENIED", 403)
        from uuid import uuid4

        from pydantic import ValidationError

        from growth.adapters import PermanentVendorError, RetryableVendorError
        from growth.connectors.advertising import CHANNEL, ReportRequest, summarize
        from growth.enterprise.contracts import Scope
        from growth.enterprise.storage import digest, journal

        try:
            request = ReportRequest.model_validate({"level": level, "since": since, "until": until})
        except ValidationError:
            raise DomainError("REPORT_WINDOW_INVALID", 422) from None
        try:
            rows = reporting().connector(identity.tenant, provider).report(request)
        except PermanentVendorError as exc:
            raise DomainError(str(exc) or "REPORTING_REJECTED", 409) from None
        except RetryableVendorError:
            raise DomainError("REPORTING_PROVIDER_UNAVAILABLE", 503) from None
        with unit(service.db, identity.tenant) as session:
            config = service.config(session, identity.tenant, identity.region)
            journal(
                session,
                Scope(
                    tenantId=identity.tenant,
                    region=identity.region,
                    customerRef="system",
                    purpose="audience_activation",
                    correlationId=str(uuid4()),
                    workflowId=digest([identity.tenant, "reporting", provider, since, until]),
                    policyVersion=config.policyVersion,
                    actor=identity.subject,
                ),
                "connector.read",
                f"{provider.upper()}:{level.upper()}:{len(rows)}",
            )
        totals = summarize(rows)
        evidence = None
        if len(totals) == 1:
            ((currency, t),) = totals.items()
            evidence = {
                "currency": currency,
                "channel": CHANNEL[provider],
                "spend": float(t["spend"]),
                "conversions": int(float(t["conversions"])),
                # Conversion value approximates contribution; no margin model is applied.
                "contribution": float(t["conversionValue"]),
            }
        # Channel evidence grouped by each row's channel (synthetic rows carry one; real
        # providers map to a single channel). Currencies are never combined.
        channels: dict[str, dict[str, float]] = {}
        if evidence is not None:
            for r in rows:
                name = r.attribution.get("channel", CHANNEL[provider])
                c = channels.setdefault(
                    name, {"spend": 0.0, "conversions": 0.0, "contribution": 0.0, "clicks": 0.0}
                )
                c["spend"] += float(r.spend)
                c["conversions"] += float(r.conversions)
                c["contribution"] += float(r.conversionValue or 0)
                c["clicks"] += r.clicks
        return {
            "provider": provider,
            "level": level,
            "channels": [
                {
                    "channel": k,
                    "spend": round(v["spend"], 2),
                    "conversions": int(v["conversions"]),
                    "contribution": round(v["contribution"], 2),
                    "clicks": int(v["clicks"]),
                }
                for k, v in sorted(channels.items())
                if k in ("paid_search", "paid_social", "display")
            ],
            "rows": [r.model_dump(mode="json") for r in rows[:2000]],
            "rowCount": len(rows),
            "totalsByCurrency": totals,
            "channelEvidence": evidence,
            "dataClassification": "synthetic" if provider == "synthetic" else "provider_reported",
            "readOnly": True,
        }

    @router.get("/workflows/{wid}/delivery")
    def workflow_delivery(wid: str, identity: Identity) -> dict[str, Any]:
        require(identity, "operator", "admin")
        return service.delivery(identity, wid)

    @router.get("/connectors")
    def connectors(identity: Identity) -> dict[str, Any]:
        require(identity, "admin", "operator")
        with unit(service.db, identity.tenant) as session:
            service.config(session, identity.tenant, identity.region)
        return {
            "liveActionsEnabled": False,
            "reportingProviders": reporting().available(identity.tenant),
            "providers": service.connector_registry.capabilities(identity.tenant)
            if service.connector_registry
            else [
                {"provider": p, "configuredProfiles": 0, "mode": "synthetic"}
                for p in ["Salesforce", "Adobe Experience Platform", "Shopify"]
            ],
        }

    @router.get("/operations")
    def operations(identity: Identity) -> dict[str, Any]:
        require(identity, "admin", "operator")
        from sqlalchemy import func, select

        from growth.enterprise.models import Action, Outbox, Receipt, Workflow

        with unit(service.db, identity.tenant) as session:
            service.config(session, identity.tenant, identity.region)
            counts = dict(
                session.execute(
                    select(Workflow.state, func.count())
                    .where(
                        Workflow.tenant == identity.tenant, Workflow.purpose.in_(identity.purposes)
                    )
                    .group_by(Workflow.state)
                ).all()
            )
            denied = dict(
                session.execute(
                    select(Action.reason, func.count())
                    .join(
                        Workflow,
                        (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow),
                    )
                    .where(
                        Action.tenant == identity.tenant,
                        Workflow.purpose.in_(identity.purposes),
                        Action.state == "SUPPRESSED",
                    )
                    .group_by(Action.reason)
                ).all()
            )
            pending = session.scalar(
                select(func.count())
                .select_from(Outbox)
                .join(
                    Workflow, (Workflow.tenant == Outbox.tenant) & (Workflow.id == Outbox.workflow)
                )
                .where(
                    Outbox.tenant == identity.tenant,
                    Workflow.purpose.in_(identity.purposes),
                    Outbox.published.is_(False),
                )
            )
            action_counts = dict(
                session.execute(
                    select(Action.state, func.count())
                    .join(
                        Workflow,
                        (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow),
                    )
                    .where(
                        Action.tenant == identity.tenant, Workflow.purpose.in_(identity.purposes)
                    )
                    .group_by(Action.state)
                ).all()
            )
            by_domain: dict[str, dict[str, int]] = {}
            for domain, state, count in session.execute(
                select(Action.domain, Action.state, func.count())
                .join(
                    Workflow,
                    (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow),
                )
                .where(Action.tenant == identity.tenant, Workflow.purpose.in_(identity.purposes))
                .group_by(Action.domain, Action.state)
            ).all():
                by_domain.setdefault(domain, {})[state] = count
            domain_reasons: dict[str, dict[str, int]] = {}
            for domain, reason, count in session.execute(
                select(Action.domain, Action.reason, func.count())
                .join(
                    Workflow,
                    (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow),
                )
                .where(
                    Action.tenant == identity.tenant,
                    Workflow.purpose.in_(identity.purposes),
                    Action.state == "SUPPRESSED",
                )
                .group_by(Action.domain, Action.reason)
            ).all():
                domain_reasons.setdefault(domain, {})[reason or "UNKNOWN"] = count
            signals = dict(
                session.execute(
                    select(Workflow.signal, func.count())
                    .where(
                        Workflow.tenant == identity.tenant, Workflow.purpose.in_(identity.purposes)
                    )
                    .group_by(Workflow.signal)
                ).all()
            )
            receipts = session.scalar(
                select(func.count())
                .select_from(Receipt)
                .join(
                    Workflow,
                    (Workflow.tenant == Receipt.tenant) & (Workflow.id == Receipt.workflow),
                )
                .where(Receipt.tenant == identity.tenant, Workflow.purpose.in_(identity.purposes))
            )
            return {
                "actions": action_counts,
                "workflows": counts,
                "domains": {
                    d: {"actions": by_domain.get(d, {}), "suppressions": domain_reasons.get(d, {})}
                    for d in ("Marketing", "Sales", "Commerce", "Service")
                },
                "signals": signals,
                # Distinct accepted event IDs that joined an existing workflow (no new actions).
                "deduplicatedSignals": max(0, (receipts or 0) - sum(signals.values())),
                "policyDenials": denied,
                "outboxPending": pending,
                "region": service.region,
                "policyAuthority": "deterministic",
            }

    return router
