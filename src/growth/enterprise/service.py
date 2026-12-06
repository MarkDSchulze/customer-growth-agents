from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from growth.adapters import AmbiguousVendorError, PermanentVendorError, RetryableVendorError
from growth.contracts import Principal
from growth.db import Tenant, now
from growth.engine import DomainError
from growth.enterprise import agents_registry as domain_agents
from growth.enterprise.agent_commerce import AgentRequestView, payment_token
from growth.enterprise.agent_commerce import recheck as recheck_agent
from growth.enterprise.contracts import (
    DOMAIN_TOOLS,
    SIGNAL_PURPOSE,
    AgentIdentity,
    AgentMandate,
    AgentOverride,
    AgentPurchaseRequest,
    CustomerContext,
    Decision,
    ModelSelection,
    Purpose,
    Region,
    Scope,
    SignalEvent,
    TenantConfig,
    Tool,
)
from growth.enterprise.execution import Executor, SyntheticExecutor, validate_parameters
from growth.enterprise.explain import explain
from growth.enterprise.messaging import recheck
from growth.enterprise.models import (
    Action,
    AgentMandateRecord,
    AgentRequestRecord,
    Assignment,
    CustomerFixture,
    IngestWindow,
    Journal,
    ModelUsage,
    OrderEvidence,
    Organization,
    Outbox,
    Outcome,
    Receipt,
    Workflow,
)
from growth.enterprise.offers import OfferUsage
from growth.enterprise.offers import experiment as offer_experiment
from growth.enterprise.offers import recheck as recheck_offer
from growth.enterprise.planning import DeterministicGateway, ModelGateway, build, eligibility
from growth.enterprise.storage import aware, digest, journal, unit

FINAL = {"COMPLETED", "SUPPRESSED", "HOLDOUT", "CANCELLED", "EXPIRED", "FAILED_REVIEW", "DRY_RUN"}
ACTION_FINAL = {"ACCEPTED", "SUPPRESSED", "HOLDOUT", "REJECTED", "DRY_RUN", "CANCELLED", "EXPIRED"}
CONTACT_TOOLS = {"trigger_approved_journey", "activate_approved_audience"}


class EnterpriseService:
    def __init__(
        self,
        db: Engine,
        vendor_db: Engine,
        region: str = "us-east-1",
        gateway: ModelGateway | None = None,
        executor: Executor | None = None,
    ):
        self.db, self.vendor_db, self.region = db, vendor_db, region
        self.context_resolver: Any = None
        self.connector_registry: Any = None
        self.ad_reporting: Any = None
        self.gateway = gateway or DeterministicGateway()
        from growth.enterprise.model_registry import ModelRegistry

        self.models = ModelRegistry(self.gateway, "[]", region, simulated=True)
        self.executor = executor or SyntheticExecutor(vendor_db)

    def provision(self, config: TenantConfig, actor: str = "platform-bootstrap") -> None:
        if config.region != self.region:
            raise DomainError("REGION_DENIED", 403)
        with unit(self.db, config.tenantId, exclusive=True) as session:
            row = session.get(Organization, config.tenantId)
            if row:
                if row.region != config.region:
                    raise DomainError("TENANT_REGION_IMMUTABLE")
                old = TenantConfig.model_validate(row.config)
                # Model choice is advisory and changed through select_models (ADR-013).
                advisory = {"simulationEnabled", "reasoningModel", "contentModel"}
                if old.policyVersion == config.policyVersion and old.model_dump(
                    exclude=advisory
                ) != config.model_dump(exclude=advisory):
                    raise DomainError("POLICY_VERSION_REQUIRED")
                row.config = config.model_dump(mode="json")
            else:
                session.add(
                    Organization(
                        id=config.tenantId,
                        region=config.region,
                        config=config.model_dump(mode="json"),
                    )
                )
            scope = Scope(
                tenantId=config.tenantId,
                region=config.region,
                customerRef="system",
                purpose="cart_recovery",
                correlationId=str(uuid4()),
                workflowId=digest([config.tenantId, "policy"]),
                policyVersion=config.policyVersion,
                actor=actor,
            )
            journal(session, scope, "tenant.policy", "CONFIGURED")

    def select_models(self, identity: Principal, selection: ModelSelection) -> TenantConfig:
        """Tenant admin chooses approved model profiles; recorded in the audit journal."""
        if not self.models.allowed(
            selection.reasoningModel, "reasoning"
        ) or not self.models.allowed(selection.contentModel, "content"):
            raise DomainError("MODEL_NOT_APPROVED", 422)
        with unit(self.db, identity.tenant, exclusive=True) as session:
            config = self.config(session, identity.tenant, identity.region)
            row = session.get(Organization, identity.tenant)
            if row is None:
                raise RuntimeError("record disappeared within its own transaction")
            updated = config.model_copy(update=selection.model_dump())
            row.config = updated.model_dump(mode="json")
            scope = Scope(
                tenantId=config.tenantId,
                region=config.region,
                customerRef="system",
                purpose="cart_recovery",
                correlationId=str(uuid4()),
                workflowId=digest([config.tenantId, "models"]),
                policyVersion=config.policyVersion,
                actor=identity.subject,
            )
            journal(
                session,
                scope,
                "tenant.models",
                f"{selection.reasoningModel}|{selection.contentModel}"[:96],
            )
            return updated

    def _metered(self, profile_id: str, use: str) -> object:
        from growth.enterprise.metering import MeteredGateway

        gateway = self.models.gateway(profile_id)
        profile = self.models.profiles.get(profile_id)
        if profile is None or profile.provider == "builtin":
            return gateway
        return MeteredGateway(gateway, profile, use)

    def agents(self, identity: Principal) -> dict[str, Any]:
        """The agent registry with this tenant's narrowing and recent attributable actions."""
        with unit(self.db, identity.tenant) as session:
            config = self.config(session, identity.tenant, identity.region)
            items = domain_agents.registry(config, self.models.profiles)
            ids = [a.agentId for a in items]
            rows = session.scalars(
                select(Journal)
                .where(Journal.tenant == identity.tenant, Journal.actor.in_(ids))
                .order_by(Journal.sequence.desc())
                .limit(200)
            ).all()
            recent: dict[str, list[dict[str, Any]]] = {i: [] for i in ids}
            for row in rows:
                if len(recent[row.actor]) < 8:
                    recent[row.actor].append(
                        {
                            "sequence": row.sequence,
                            "at": aware(row.created).isoformat(),
                            "operation": row.operation,
                            "outcome": row.outcome,
                            "workflowId": row.workflow,
                            "purpose": row.purpose,
                        }
                    )
            in_use = [
                (domain_agents.model_id(config.reasoningModel), "reasoning"),
                (domain_agents.model_id(config.contentModel), "content"),
            ]
            return {
                "version": domain_agents.REGISTRY_VERSION,
                "runtimeRegion": self.region,
                "items": [
                    {
                        **agent.model_dump(mode="json"),
                        "override": config.agentOverrides[agent.agentId].model_dump(
                            mode="json", exclude_none=True
                        )
                        if agent.agentId in config.agentOverrides
                        else None,
                        "selectedFor": [use for mid, use in in_use if mid == agent.agentId]
                        if agent.kind == "model"
                        else [],
                        "recentActions": recent[agent.agentId],
                    }
                    for agent in items
                ],
            }

    def override_agent(
        self, identity: Principal, agent_id: str, override: AgentOverride
    ) -> AgentIdentity:
        """Tenant admin narrows an agent's scope; widening is refused. Audited."""
        base = domain_agents.base_identity(agent_id, self.models.profiles)
        domain_agents.check_override(base, override)
        with unit(self.db, identity.tenant, exclusive=True) as session:
            config = self.config(session, identity.tenant, identity.region)
            row = session.get(Organization, identity.tenant)
            if row is None:
                raise RuntimeError("record disappeared within its own transaction")
            overrides = dict(config.agentOverrides)
            if override == AgentOverride():
                overrides.pop(agent_id, None)
            else:
                overrides[agent_id] = override
            updated = config.model_copy(update={"agentOverrides": overrides})
            row.config = updated.model_dump(mode="json")
            scope = Scope(
                tenantId=config.tenantId,
                region=config.region,
                customerRef="system",
                purpose="cart_recovery",
                correlationId=str(uuid4()),
                workflowId=digest([config.tenantId, "agents"]),
                policyVersion=config.policyVersion,
                actor=identity.subject,
            )
            effective = domain_agents.effective(base, overrides.get(agent_id))
            journal(
                session,
                scope,
                "tenant.agent",
                f"{agent_id}|{'enabled' if effective.enabled else 'disabled'}"[:96],
            )
            return effective

    def observe(self, tenant: str, wid: str) -> str:
        with unit(self.db, tenant) as session:
            w = self._workflow(session, tenant, wid)
            if w.state not in FINAL:
                for action in session.scalars(
                    select(Action).where(Action.tenant == tenant, Action.workflow == wid)
                ):
                    if (
                        action.state == "AWAITING_APPROVAL"
                        and action.approval_expires
                        and aware(action.approval_expires) <= now()
                    ):
                        action.state, action.reason = "EXPIRED", "APPROVAL_EXPIRED"
                if aware(w.deadline) <= now():
                    w.state, w.reason = "EXPIRED", "WINDOW_EXPIRED"
                else:
                    self._rollup(session, w)
            return w.state

    def config(self, session: Session, tenant: str, region: str) -> TenantConfig:
        row = session.get(Organization, tenant)
        if not row:
            raise DomainError("TENANT_NOT_PROVISIONED", 404)
        config = TenantConfig.model_validate(row.config)
        if config.region != region or region != self.region:
            raise DomainError("REGION_DENIED", 403)
        if not config.enabled:
            raise DomainError("TENANT_DISABLED", 403)
        return config

    @staticmethod
    def scope(w: Workflow, actor: str = "enterprise-worker") -> Scope:
        return Scope(
            tenantId=w.tenant,
            region=cast(Region, w.region),
            customerRef=w.customer,
            purpose=cast(Purpose, w.purpose),
            correlationId=w.correlation,
            workflowId=w.id,
            policyVersion=w.policy,
            actor=actor,
        )

    def fixture(self, identity: Principal, context: CustomerContext) -> None:
        with unit(self.db, identity.tenant, context.customerRef) as session:
            self.config(session, identity.tenant, identity.region)
            if context.region != identity.region:
                raise DomainError("REGION_DENIED", 403)
            row = session.get(CustomerFixture, (identity.tenant, context.customerRef))
            if row:
                row.context = context.model_dump(mode="json")
            else:
                session.add(
                    CustomerFixture(
                        tenant=identity.tenant,
                        customer=context.customerRef,
                        context=context.model_dump(mode="json"),
                    )
                )

    def context(self, session: Session, w: Workflow) -> CustomerContext:
        if self.context_resolver is not None:
            context = CustomerContext.model_validate(
                self.context_resolver.read(self.scope(w)).model_dump()
            )
        else:
            row = session.get(CustomerFixture, (w.tenant, w.customer))
            context = (
                CustomerContext.model_validate(row.context)
                if row
                else CustomerContext(
                    customerRef=w.customer,
                    region=cast(Region, w.region),
                    observedAt=now(),
                    identityKnown=False,
                    sourceAvailable=False,
                )
            )
        if context.region != w.region or context.customerRef != w.customer:
            raise DomainError("CONTEXT_SCOPE_MISMATCH", 403)
        recent = session.scalar(
            select(OrderEvidence.order_ref)
            .where(
                OrderEvidence.tenant == w.tenant,
                OrderEvidence.customer == w.customer,
                OrderEvidence.occurred >= now() - timedelta(hours=72),
            )
            .limit(1)
        )
        context.ordered |= bool(recent)
        # A request to reach a person suppresses automated contact for 72 hours (ADR-021).
        asked = session.scalar(
            select(Outcome.id)
            .where(
                Outcome.tenant == w.tenant,
                Outcome.customer == w.customer,
                Outcome.kind == "escalation_requested",
                Outcome.occurred >= now() - timedelta(hours=72),
            )
            .limit(1)
        )
        context.humanContactRequested |= bool(asked)
        return context

    def record_order(
        self, tenant: str, region: Region, customer: str, order_ref: str, occurred: datetime
    ) -> bool:
        if occurred.tzinfo is None or occurred > now() + timedelta(minutes=5):
            raise DomainError("ORDER_TIME_INVALID", 422)
        with unit(self.db, tenant, customer) as session:
            config = self.config(session, tenant, region)
            existing = session.get(OrderEvidence, (tenant, order_ref))
            if existing:
                if existing.customer != customer:
                    raise DomainError("ORDER_IDENTITY_CONFLICT")
                return False
            session.add(
                OrderEvidence(
                    tenant=tenant, order_ref=order_ref, customer=customer, occurred=occurred
                )
            )
            scope = Scope(
                tenantId=tenant,
                region=region,
                customerRef=customer,
                purpose="cart_recovery",
                correlationId=str(uuid4()),
                workflowId=digest([tenant, order_ref]),
                policyVersion=config.policyVersion,
                actor="shopify-webhook",
            )
            journal(session, scope, "order.observed", "AUTHORITATIVE_ORDER")
        return True

    def killed(self, session: Session, config: TenantConfig) -> bool:
        org = session.get(Organization, config.tenantId)
        legacy = session.get(Tenant, config.tenantId)
        global_control = session.get(Tenant, "__global__")
        return bool(
            (org and org.killed)
            or (legacy and legacy.killed)
            or (global_control and global_control.killed)
        )

    def ingest(self, identity: Principal, event: SignalEvent) -> dict[str, Any]:
        if event.tenantId != identity.tenant or event.region != identity.region:
            raise DomainError("TENANT_OR_REGION_MISMATCH", 403)
        purpose = SIGNAL_PURPOSE[event.signal]
        if purpose not in identity.purposes:
            raise DomainError("PURPOSE_DENIED", 403)
        if event.occurredAt > now() + timedelta(minutes=5):
            raise DomainError("EVENT_TIME_IN_FUTURE", 422)
        wid = digest([event.tenantId, event.region, event.signal, event.aggregateId, purpose])
        with unit(self.db, identity.tenant, event.customerRef) as session:
            config = self.config(session, identity.tenant, event.region)
            if purpose not in config.allowedPurposes:
                raise DomainError("PURPOSE_DENIED", 403)
            receipt = session.get(Receipt, (identity.tenant, str(event.eventId)))
            if receipt:
                if receipt.digest != digest(event.model_dump(mode="json")):
                    raise DomainError("EVENT_ID_CONFLICT")
                return {"workflowId": receipt.workflow, "duplicate": True}
            if self.db.dialect.name == "postgresql":
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:tenant,3))"),
                    {"tenant": identity.tenant},
                )
            minute = int(now().timestamp()) // 60
            bucket = session.get(IngestWindow, (identity.tenant, minute))
            if bucket is None:
                bucket = IngestWindow(tenant=identity.tenant, minute=minute, count=0)
                session.add(bucket)
            if bucket.count >= config.signalsPerMinute:
                raise DomainError("TENANT_INGEST_RATE_LIMIT", 429)
            bucket.count += 1
            w = session.get(Workflow, (identity.tenant, wid))
            if w and w.customer != event.customerRef:
                raise DomainError("AGGREGATE_CUSTOMER_MISMATCH")
            if not w:
                if self.db.dialect.name == "postgresql":
                    session.execute(
                        text("SELECT pg_advisory_xact_lock(hashtextextended(:tenant,3))"),
                        {"tenant": identity.tenant},
                    )
                pending = (
                    session.scalar(
                        select(func.count())
                        .select_from(Workflow)
                        .where(Workflow.tenant == identity.tenant, Workflow.state.not_in(FINAL))
                    )
                    or 0
                )
                if pending >= config.maxPending:
                    raise DomainError("TENANT_BACKPRESSURE", 429)
                w = Workflow(
                    tenant=identity.tenant,
                    id=wid,
                    region=event.region,
                    customer=event.customerRef,
                    purpose=purpose,
                    aggregate=event.aggregateId,
                    signal=event.signal,
                    source=event.source,
                    event_id=str(event.eventId),
                    correlation=str(event.correlationId),
                    policy=config.policyVersion,
                    state="RECEIVED",
                    deadline=event.occurredAt + timedelta(hours=72),
                )
                session.add(w)
                session.add(
                    Outbox(
                        tenant=identity.tenant,
                        id=wid,
                        region=event.region,
                        workflow=wid,
                        event=event.model_dump(mode="json"),
                    )
                )
                journal(session, self.scope(w, identity.subject), "event.accepted", "RECEIVED")
            session.add(
                Receipt(
                    tenant=identity.tenant,
                    id=str(event.eventId),
                    digest=digest(event.model_dump(mode="json")),
                    workflow=wid,
                )
            )
        return {"workflowId": wid, "duplicate": False}

    def _workflow(self, session: Session, tenant: str, wid: str) -> Workflow:
        w = session.get(Workflow, (tenant, wid))
        if not w:
            raise DomainError("NOT_FOUND", 404)
        self.config(session, tenant, w.region)
        return w

    def plan(self, tenant: str, wid: str, actor: str = "enterprise-worker") -> dict[str, Any]:
        # Locate customer under RLS first; then acquire only that customer's execution guard.
        with unit(self.db, tenant) as session:
            customer = self._workflow(session, tenant, wid).customer
        with unit(self.db, tenant, customer) as session:
            w = self._workflow(session, tenant, wid)
            if w.decision:
                return dict(w.decision)
            config = self.config(session, tenant, w.region)
            context = self.context(session, w)
            # Every call to a selected model is metered (ADR-018); the built-in baseline is free.
            reasoner, writer = (
                self._metered(config.reasoningModel, "reasoning"),
                self._metered(config.contentModel, "content"),
            )
            plan = build(
                w.signal,
                w.purpose,
                context,
                config,
                cast(ModelGateway, reasoner),
                writer=writer,
                offer_usage=self._offer_usage(session, tenant, customer, config),
                agent=self._agent_view(session, w),
            )
            experiment = f"{w.purpose}:{w.policy}"
            assigned = session.get(Assignment, (tenant, experiment, customer))
            if not assigned:
                arm = (
                    "treatment"
                    if w.purpose in ("service_recovery", "agent_commerce")
                    else (
                        "control"
                        if int(digest([tenant, customer, experiment])[:16], 16) / 2**64
                        < config.holdoutFraction
                        else "treatment"
                    )
                )
                assigned = Assignment(
                    tenant=tenant, experiment=experiment, customer=customer, arm=arm
                )
                session.add(assigned)
            arm = cast(Any, assigned.arm)
            decision = Decision(
                requestedBy=actor,
                workflowId=wid,
                policyVersion=w.policy,
                arm=arm,
                contextHash=digest(context.model_dump(mode="json")),
                identityVersion=context.identityVersion,
                candidates=plan.candidates,
                contextBundles=plan.bundles,
                agents=plan.agents,
            )
            if arm == "treatment":
                # Offer grants are reserved at planning: the budget counts them, and the arm
                # (offer or same message without it) is the offer experiment's assignment.
                for candidate in plan.candidates:
                    m = candidate.message
                    if m and m.offerConsidered:
                        offer_key = (
                            tenant,
                            offer_experiment(w.purpose, m.offerConsidered),
                            customer,
                        )
                        if not session.get(Assignment, offer_key):
                            session.add(
                                Assignment(
                                    tenant=tenant,
                                    experiment=offer_key[1],
                                    customer=customer,
                                    arm="treatment" if m.offerArm == "offer" else "control",
                                )
                            )
            for metered in (reasoner, writer):
                for i, usage in enumerate(getattr(metered, "records", [])):
                    session.add(
                        ModelUsage(
                            tenant=tenant,
                            id=digest([wid, usage.use, i, usage.agent]),
                            workflow=wid,
                            purpose=w.purpose,
                            agent=usage.agent,
                            profile=usage.profile,
                            use=usage.use,
                            input_tokens=usage.input_tokens,
                            output_tokens=usage.output_tokens,
                            token_source=usage.token_source,
                            latency_ms=usage.latency_ms,
                            cost_micros=usage.cost_micros,
                            currency=usage.currency,
                            fallback=usage.fallback,
                        )
                    )
            w.decision = decision.model_dump(mode="json")
            w.plan_hash = digest(w.decision)
            for candidate in plan.candidates:
                key = digest(
                    [tenant, wid, candidate.domain, candidate.tool, candidate.parameters, w.policy]
                )
                state = (
                    "SUPPRESSED"
                    if candidate.disposition == "suppressed"
                    else "HOLDOUT"
                    if (arm == "control" and candidate.domain != "Service")
                    else "AWAITING_APPROVAL"
                    if config.needs_approval(
                        candidate.domain, candidate.tool, candidate.message, candidate.quote
                    )
                    else "PLANNED"
                )
                session.add(
                    Action(
                        tenant=tenant,
                        id=key,
                        workflow=wid,
                        customer=customer,
                        domain=candidate.domain,
                        tool=candidate.tool,
                        parameters=candidate.parameters,
                        state=state,
                        reason=candidate.reasonCodes[0],
                        approval_expires=now() + timedelta(hours=1)
                        if state == "AWAITING_APPROVAL"
                        else None,
                    )
                )
            if aware(w.deadline) <= now():
                w.state, w.reason = "EXPIRED", "WINDOW_EXPIRED"
            elif self.killed(session, config):
                w.state, w.reason = "SUPPRESSED", "KILL_SWITCH"
            else:
                w.state = "PLANNED"
            for agent in plan.agents:
                journal(
                    session,
                    self.scope(w, str(agent.get("agentId", "enterprise-worker"))),
                    f"agent.{agent['domain']}",
                    "COMPLETED" if agent.get("agentEnabled", True) else "AGENT_DISABLED",
                )
            journal(session, self.scope(w), "plan.recorded", w.state)
            session.flush()
            self._rollup(session, w)
            return dict(w.decision)

    def _rollup(self, session: Session, w: Workflow) -> None:
        if w.state in {"CANCELLED", "EXPIRED", "SUPPRESSED"}:
            return
        actions = list(
            session.scalars(
                select(Action).where(Action.tenant == w.tenant, Action.workflow == w.id)
            )
        )
        states = {a.state for a in actions}
        if "AWAITING_APPROVAL" in states:
            w.state = "APPROVAL_PENDING"
        elif states & {"RECONCILING", "FAILED_REVIEW", "REJECTED"}:
            w.state = "FAILED_REVIEW"
        elif states & {"RETRY_PENDING", "PLANNED", "EXECUTING"}:
            w.state = "EXECUTING"
        elif "ACCEPTED" in states:
            w.state = "COMPLETED"
        elif states == {"EXPIRED"}:
            w.state = "EXPIRED"
        elif states == {"CANCELLED"}:
            w.state = "CANCELLED"
        elif states == {"HOLDOUT"}:
            w.state = "HOLDOUT"
        elif "DRY_RUN" in states:
            w.state = "DRY_RUN"
        else:
            w.state = "SUPPRESSED"

    @staticmethod
    def _offer_usage(
        session: Session, tenant: str, customer: str, config: TenantConfig
    ) -> OfferUsage:
        if not config.offers:
            return OfferUsage()
        grants: dict[str, int] = {}
        for offer in config.offers:
            grants[offer.id] = (
                session.scalar(
                    select(func.count())
                    .select_from(Assignment)
                    .where(
                        Assignment.tenant == tenant,
                        Assignment.experiment.like(f"%:offer-{offer.id}"),
                        Assignment.arm == "treatment",
                    )
                )
                or 0
            )
        last = session.scalar(
            select(func.max(Assignment.created)).where(
                Assignment.tenant == tenant,
                Assignment.customer == customer,
                Assignment.experiment.like("%:offer-%"),
                Assignment.arm == "treatment",
            )
        )
        return OfferUsage(grants=grants, last_offer_at=last)

    @staticmethod
    def _message(w: Workflow, a: Action) -> dict[str, Any] | None:
        """The exact message the plan (and any approval) bound for this journey action."""
        for c in (w.decision or {}).get("candidates", []):
            if c.get("tool") == a.tool and c.get("parameters") == a.parameters:
                message = c.get("message")
                return dict(message) if message else None
        return None

    @staticmethod
    def _quote(w: Workflow, a: Action) -> dict[str, Any] | None:
        """The exact governed quote the plan (and any approval) bound for an agent action."""
        for c in (w.decision or {}).get("candidates", []):
            if c.get("tool") == a.tool and c.get("parameters") == a.parameters:
                quote = c.get("quote")
                return dict(quote) if quote else None
        return None

    @staticmethod
    def _agent_view(session: Session, w: Workflow) -> AgentRequestView | None:
        if w.signal != "agent_purchase_request":
            return None
        record = session.get(AgentRequestRecord, (w.tenant, w.aggregate))
        if record is None or record.status != "VERIFIED":
            return None
        mandate = session.get(AgentMandateRecord, (w.tenant, record.mandate))
        if mandate is None:
            return None
        return AgentRequestView(
            mandate=AgentMandate.model_validate(mandate.mandate),
            request=AgentPurchaseRequest.model_validate(record.request),
        )

    def _payload(self, w: Workflow, a: Action) -> dict[str, str]:
        if a.tool in ("issue_agent_quote", "create_agent_checkout"):
            quote = self._quote(w, a)
            if not quote:
                return dict(a.parameters)
            payload = {
                **a.parameters,
                "quoteId": quote["quoteId"],
                "total": str(quote["total"]),
                "currency": quote["currency"],
            }
            if a.tool == "create_agent_checkout":
                payload["paymentToken"] = payment_token(w.tenant, quote["quoteId"])
            return payload
        message = self._message(w, a) if a.tool == "trigger_approved_journey" else None
        if not message:
            return dict(a.parameters)
        return {
            **a.parameters,
            "templateVersion": message["templateVersion"],
            "subject": message["subject"],
            "body": message["body"],
            "messageHash": message["hash"],
        }

    def _denied(
        self,
        session: Session,
        w: Workflow,
        a: Action,
        config: TenantConfig,
        context: CustomerContext,
    ) -> list[str]:
        denied = eligibility(context, w.purpose)
        if context.identityVersion != (w.decision or {}).get("identityVersion", "synthetic-v1"):
            denied.append("IDENTITY_CHANGED")
        if self.killed(session, config):
            denied.append("KILL_SWITCH")
        if w.policy != config.policyVersion:
            denied.append("POLICY_CHANGED")
        if w.purpose not in config.allowedPurposes or a.domain not in config.allowedDomains:
            denied.append("DOMAIN_OR_PURPOSE_DENIED")
        if a.tool not in DOMAIN_TOOLS.get(a.domain, ()):
            denied.append("TOOL_DENIED")
        if w.state in {"CANCELLED", "EXPIRED", "SUPPRESSED"} or aware(w.deadline) <= now():
            denied.append("WORKFLOW_NOT_EXECUTABLE")
        agent = self._agent_view(session, w)
        fresh = build(
            w.signal, w.purpose, context, config, DeterministicGateway(), assess=False, agent=agent
        )
        match = next(
            (c for c in fresh.candidates if c.tool == a.tool and c.parameters == a.parameters), None
        )
        if not match:
            denied.append("CANDIDATE_CHANGED")
        elif match.disposition != "eligible":
            denied.extend(match.reasonCodes)
        message = self._message(w, a)
        if message:
            # Content policy and any approved offer are re-checked just before sending.
            denied.extend(recheck(message, context))
            denied.extend(recheck_offer(message, context, config, now()))
        quote = self._quote(w, a)
        if a.tool in ("issue_agent_quote", "create_agent_checkout"):
            # Mandate, quote validity, price, stock, offer and service state, just before use.
            denied.extend(recheck_agent(a.tool, quote, agent, context, config, now()))
        if config.needs_approval(a.domain, a.tool, message, quote) and (
            a.approved_hash != w.plan_hash
            or not a.approval_expires
            or aware(a.approval_expires) <= now()
        ):
            denied.append("APPROVAL_REQUIRED")
        if a.tool in CONTACT_TOOLS:
            contacted = session.scalar(
                select(Action.id)
                .where(
                    Action.tenant == w.tenant,
                    Action.customer == w.customer,
                    Action.id != a.id,
                    Action.tool.in_(CONTACT_TOOLS),
                    Action.state.in_(["ACCEPTED", "RECONCILING", "EXECUTING"]),
                    Action.reserved >= now() - timedelta(hours=config.contactHours),
                )
                .limit(1)
            )
            if contacted:
                denied.append("FREQUENCY_CAP")
        return list(dict.fromkeys(denied))

    def _reserve(self, tenant: str, wid: str, action_id: str) -> bool:
        with unit(self.db, tenant) as session:
            w = self._workflow(session, tenant, wid)
            a = session.get(Action, (tenant, action_id))
            if (
                not a
                or a.workflow != wid
                or a.state in ACTION_FINAL
                or a.state == "AWAITING_APPROVAL"
            ):
                return False
            config = self.config(session, tenant, w.region)
            if not a.reserved:
                if self.db.dialect.name == "postgresql":
                    session.execute(
                        text("SELECT pg_advisory_xact_lock(hashtextextended(:tenant,3))"),
                        {"tenant": tenant},
                    )
                count = (
                    session.scalar(
                        select(func.count())
                        .select_from(Action)
                        .where(
                            Action.tenant == tenant, Action.reserved >= now() - timedelta(hours=1)
                        )
                    )
                    or 0
                )
                if count >= config.actionsPerHour:
                    a.state, a.reason = "RETRY_PENDING", "ACTION_QUOTA"
                    journal(session, self.scope(w), "action.quota", "ACTION_QUOTA")
                    return False
                a.reserved = now()
            journal(
                session, self.scope(w, domain_agents.actor(a.domain)), "action.intent", "RECORDED"
            )
            return True

    def execute(self, tenant: str, wid: str) -> dict[str, Any]:
        with unit(self.db, tenant) as session:
            w = self._workflow(session, tenant, wid)
            if not w.decision:
                raise DomainError("PLAN_REQUIRED")
            customer = w.customer
            ids = list(
                session.scalars(
                    select(Action.id)
                    .where(Action.tenant == tenant, Action.workflow == wid)
                    .order_by(Action.id)
                )
            )
        for action_id in ids:
            if not self._reserve(tenant, wid, action_id):
                continue
            with unit(self.db, tenant, customer) as session:
                w = self._workflow(session, tenant, wid)
                a = session.get(Action, (tenant, action_id))
                if not a or a.state in ACTION_FINAL:
                    continue
                config = self.config(session, tenant, w.region)
                # The acting domain agent is the audit actor (ADR-019).
                scope = self.scope(w, domain_agents.actor(a.domain))
                tool = cast(Tool, a.tool)
                payload = self._payload(w, a)
                try:
                    external = self.executor.status(scope, a.id, tool, payload)
                except AmbiguousVendorError:
                    a.state, a.reason = "RECONCILING", "STATUS_UNKNOWN"
                    journal(session, scope, "action.reconcile", "STATUS_UNKNOWN")
                    continue
                except PermanentVendorError:
                    a.state, a.reason = "REJECTED", "CONNECTOR_REJECTED"
                    continue
                if external:
                    a.state, a.external_ref = "ACCEPTED", external
                    journal(session, scope, "action.reconciled", "ACCEPTED")
                    continue
                denied = self._denied(session, w, a, config, self.context(session, w))
                if denied:
                    a.state, a.reason = "SUPPRESSED", denied[0]
                    journal(session, scope, "action.denied", denied[0])
                    continue
                if not config.simulationEnabled:
                    a.state, a.reason = "DRY_RUN", "OBSERVE_ONLY"
                    journal(session, scope, "action.observe", "DRY_RUN")
                    continue
                if a.attempts >= 3:
                    a.state, a.reason = "FAILED_REVIEW", "ATTEMPTS_EXHAUSTED"
                    continue
                validate_parameters(a.tool, payload)
                a.attempts += 1
                try:
                    external = self.executor.execute(scope, a.id, tool, payload)
                except AmbiguousVendorError:
                    a.state, a.reason = "RECONCILING", "ACK_TIMEOUT"
                except RetryableVendorError:
                    a.state = "RETRY_PENDING" if a.attempts < 3 else "FAILED_REVIEW"
                    a.reason = "VENDOR_UNAVAILABLE"
                except PermanentVendorError:
                    a.state, a.reason = "REJECTED", "VENDOR_REJECTED"
                else:
                    a.state, a.external_ref = "ACCEPTED", external
                journal(session, scope, "action.result", a.state)
        with unit(self.db, tenant, customer) as session:
            w = self._workflow(session, tenant, wid)
            self._rollup(session, w)
            return self._view(session, w)

    def approve(
        self, identity: Principal, wid: str, decision: str, plan_hash: str
    ) -> dict[str, Any]:
        if identity.identityType != "human" or identity.role != "admin":
            raise DomainError("HUMAN_ADMIN_REQUIRED", 403)
        with unit(self.db, identity.tenant, exclusive=True) as session:
            w = self._workflow(session, identity.tenant, wid)
            if w.plan_hash != plan_hash:
                raise DomainError("APPROVAL_PLAN_MISMATCH")
            if aware(w.deadline) <= now():
                raise DomainError("WORKFLOW_EXPIRED")
            if w.state != "APPROVAL_PENDING":
                raise DomainError("APPROVAL_NOT_PENDING")
            if identity.subject == (w.decision or {}).get("requestedBy", "enterprise-worker"):
                raise DomainError("SEPARATION_OF_DUTIES", 403)
            for a in session.scalars(
                select(Action).where(Action.tenant == identity.tenant, Action.workflow == wid)
            ):
                if a.state == "AWAITING_APPROVAL":
                    if a.approval_expires and aware(a.approval_expires) <= now():
                        raise DomainError("APPROVAL_EXPIRED")
                    a.state = "PLANNED" if decision == "approved" else "CANCELLED"
                    a.approved_hash = w.plan_hash
                    a.approver = identity.subject
                    a.approval_expires = now() + timedelta(hours=1)
            journal(session, self.scope(w, identity.subject), "approval.decision", decision)
            self._rollup(session, w)
            return self._view(session, w)

    def control(self, identity: Principal, wid: str, operation: str) -> dict[str, Any]:
        with unit(self.db, identity.tenant, exclusive=True) as session:
            w = self._workflow(session, identity.tenant, wid)
            if operation == "cancel":
                if w.state not in FINAL:
                    w.state = "CANCELLED"
            elif operation == "replay":
                if w.state != "FAILED_REVIEW":
                    raise DomainError("NOT_REPLAYABLE")
                for a in session.scalars(
                    select(Action).where(Action.tenant == w.tenant, Action.workflow == wid)
                ):
                    if a.state in {"FAILED_REVIEW", "RECONCILING", "RETRY_PENDING"}:
                        a.state, a.attempts = "PLANNED", 0
                w.state = "PLANNED"
                w.generation += 1
                event = SignalEvent.model_validate(
                    {
                        "eventId": str(uuid4()),
                        "tenantId": w.tenant,
                        "region": w.region,
                        "aggregateId": w.aggregate,
                        "customerRef": w.customer,
                        "signal": w.signal,
                        "occurredAt": now(),
                        "correlationId": w.correlation,
                        "source": w.source,
                    }
                )
                session.add(
                    Outbox(
                        tenant=w.tenant,
                        id=digest([wid, "replay", w.generation]),
                        region=w.region,
                        workflow=wid,
                        event=event.model_dump(mode="json"),
                    )
                )
            else:
                raise DomainError("CONTROL_DENIED", 403)
            journal(session, self.scope(w, identity.subject), f"workflow.{operation}", w.state)
            return self._view(session, w)

    def _view(self, session: Session, w: Workflow) -> dict[str, Any]:
        actions = list(
            session.scalars(
                select(Action).where(Action.tenant == w.tenant, Action.workflow == w.id)
            )
        )
        view: dict[str, Any] = {
            "workflowId": w.id,
            "generation": w.generation,
            "tenantId": w.tenant,
            "region": w.region,
            "customerRef": w.customer,
            "purpose": w.purpose,
            "signal": w.signal,
            "state": w.state,
            "correlationId": w.correlation,
            "policyVersion": w.policy,
            "planHash": w.plan_hash,
            "decision": w.decision,
            "createdAt": aware(w.created).isoformat(),
            "reasonCode": w.reason,
            "actions": [
                {
                    "actionId": a.id,
                    "domain": a.domain,
                    "tool": a.tool,
                    "state": a.state,
                    "reasonCode": a.reason,
                    "attempts": a.attempts,
                    "externalRef": a.external_ref,
                    "parameters": a.parameters,
                    "approvedBy": a.approver,
                }
                for a in actions
            ],
        }
        view["explanation"] = explain(view)
        return view

    def get(self, identity: Principal, wid: str) -> dict[str, Any]:
        with unit(self.db, identity.tenant) as session:
            self.config(session, identity.tenant, identity.region)
            w = self._workflow(session, identity.tenant, wid)
            if w.purpose not in identity.purposes:
                raise DomainError("PURPOSE_DENIED", 403)
            return self._view(session, w)

    def list_workflows(
        self,
        identity: Principal,
        cursor: str | None = None,
        limit: int = 50,
        state: str | None = None,
        customer: str | None = None,
    ) -> dict[str, Any]:
        with unit(self.db, identity.tenant) as session:
            self.config(session, identity.tenant, identity.region)
            query = select(Workflow).where(
                Workflow.tenant == identity.tenant, Workflow.purpose.in_(identity.purposes)
            )
            if state:
                query = query.where(Workflow.state == state)
            if customer:
                query = query.where(Workflow.customer == customer)
            if cursor:
                query = query.where(Workflow.id > cursor)
            rows = list(session.scalars(query.order_by(Workflow.id).limit(limit + 1)))
            return {
                "items": [self._view(session, w) for w in rows[:limit]],
                "nextCursor": rows[limit - 1].id if len(rows) > limit else None,
            }

    def delivery(self, identity: Principal, wid: str) -> dict[str, Any]:
        """Read delivery evidence for accepted contact actions and audit each observation.

        Acceptance (a provider receipt) and delivery are different facts; only adapters with
        an authoritative evidence source report delivered/failed. Others report simulated.
        """
        from growth.connectors.journeys import DeliveryEvidence, simulated_evidence

        self.get(identity, wid)
        with unit(self.db, identity.tenant) as session:
            customer = self._workflow(session, identity.tenant, wid).customer
        results = []
        with unit(self.db, identity.tenant, customer) as session:
            w = self._workflow(session, identity.tenant, wid)
            scope = self.scope(w, identity.subject)
            for a in session.scalars(
                select(Action).where(Action.tenant == w.tenant, Action.workflow == wid)
            ):
                if a.state != "ACCEPTED" or a.tool not in CONTACT_TOOLS:
                    continue
                probe = getattr(self.executor, "evidence", None)
                try:
                    evidence: DeliveryEvidence = (
                        probe(scope, a.id, cast(Tool, a.tool), a.parameters)
                        if probe
                        else simulated_evidence()
                    )
                except (AmbiguousVendorError, RetryableVendorError, PermanentVendorError):
                    evidence = DeliveryEvidence(
                        state="unknown", provider="evidence lookup", observedAt=now().isoformat()
                    )
                journal(session, scope, "action.delivery", evidence.state.upper())
                results.append(
                    {"actionId": a.id, "domain": a.domain, **evidence.model_dump(mode="json")}
                )
        return {"workflowId": wid, "evidence": results}

    def iter_audit(self, identity: Principal) -> Iterator[dict[str, Any]]:
        with unit(self.db, identity.tenant) as session:
            config = self.config(session, identity.tenant, identity.region)
            if not set(config.allowedPurposes).issubset(identity.purposes):
                raise DomainError("AUDIT_SCOPE_REQUIRED", 403)
            high = (
                session.scalar(
                    select(func.max(Journal.sequence)).where(Journal.tenant == identity.tenant)
                )
                or 0
            )
        cursor = 0
        while cursor < high:
            batch = []
            with unit(self.db, identity.tenant) as session:
                self.config(session, identity.tenant, identity.region)
                records = session.scalars(
                    select(Journal)
                    .where(
                        Journal.tenant == identity.tenant,
                        Journal.sequence > cursor,
                        Journal.sequence <= high,
                    )
                    .order_by(Journal.sequence)
                    .limit(500)
                )
                for record in records:
                    fields = {
                        name: getattr(record, name)
                        for name in (
                            "tenant",
                            "sequence",
                            "correlation",
                            "workflow",
                            "actor",
                            "operation",
                            "outcome",
                            "policy",
                            "purpose",
                            "region",
                            "previous_hash",
                            "record_hash",
                        )
                    }
                    fields["created"] = aware(record.created).isoformat()
                    batch.append(fields)
            if not batch:
                break
            yield from batch
            cursor = int(batch[-1]["sequence"])

    def audit_export(self, identity: Principal) -> list[dict[str, Any]]:
        return list(self.iter_audit(identity))
