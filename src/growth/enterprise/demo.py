"""Deterministic synthetic demonstration for the fictional retailer Summit & Pine.

Every state shown in the console is produced by the real ingest -> assessment -> policy ->
approval -> execution path. The seed only plays the systems of record: it writes synthetic
customer context and synthetic outcomes, then sends canonical signals. Actions go only to the
configured adapters (the synthetic simulation adapter by default).

Determinism: customer references, names, products, cases, campaigns and the experiment cohort
are fixed. Aggregate IDs include a reset epoch (the number of ``simulation.reset`` audit
records), so a reset produces identical scenarios with fresh durable workflow IDs.
"""

import random
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import func, select

from growth.contracts import Principal
from growth.db import now
from growth.engine import DomainError
from growth.enterprise.contracts import (
    DEFAULT_PURPOSES,
    CustomerContext,
    Offer,
    OutcomeEvent,
    SignalEvent,
    TenantConfig,
)
from growth.enterprise.demo_data import (
    AGENT_IDS,
    AGENT_STORIES,
    BASE_CONTEXT,
    BRAND,
    COHORT_SEED,
    DEMO_HOLDOUT,
    DEMO_POLICY,
    PRODUCTS,
    STORIES,
    cohort,
    order,
    story_ref,
)
from growth.enterprise.models import Journal, Organization, Outcome
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import unit
from growth.enterprise.trust import request_person

DEMO_SOURCE = "console-enterprise-demo"
# TenantConfig's default brand, used by earlier synthetic demo provisioning.
SYNTHETIC_DEFAULT_BRAND = "demo-brand"
# Synthetic uplift used only to generate cohort outcomes; reported as synthetic, never as fact.
SYNTHETIC_TREATMENT_UPLIFT = 0.07


# Approved offer for the synthetic tenant (ADR-014): hesitant cart abandoners only, with a 20%
# margin floor, a budget of 60 grants and half of eligible customers held out for measurement.
DEMO_OFFERS = [
    Offer(
        id="TRAIL10",
        name="10% off a saved cart",
        text="Take 10% off your cart with code TRAIL10 at checkout.",
        costRate=Decimal("0.10"),
        minMarginRate=Decimal("0.20"),
        journeys=["cart-recovery-v1"],
        audiences=["hesitant"],
        maxGrants=60,
        maxPerCustomerDays=30,
        holdoutFraction=0.5,
    ),
    # Agent channel (ADR-015): offered to agents whose mandate allows offers, within a 20%
    # margin floor. Customer-initiated purchases are not held out.
    Offer(
        id="RIDE5",
        name="5% off for returning customers",
        text="Returning customers save 5% on this order.",
        costRate=Decimal("0.05"),
        minMarginRate=Decimal("0.20"),
        journeys=["agent-commerce"],
        audiences=["any"],
        maxGrants=50,
        maxPerCustomerDays=30,
        holdoutFraction=0,
    ),
]


def demo_config(tenant: str, region: str) -> TenantConfig:
    return TenantConfig(
        tenantId=tenant,
        region=region,
        brand=BRAND,
        policyVersion=DEMO_POLICY,
        holdoutFraction=DEMO_HOLDOUT,
        simulationEnabled=True,
        offers=DEMO_OFFERS,
        allowedPurposes=[*DEFAULT_PURPOSES, "agent_commerce"],
        agentCommerceEnabled=True,
        agentPlatforms=["ucp", "acp", "a2a", "mcp", "direct"],
        agentIds=AGENT_IDS,
        agentCheckoutApprovalAbove=Decimal("5000"),
        # Simulated, synthetically priced models so the demo shows AI cost (ADR-018).
        reasoningModel="sim-frontier",
        contentModel="sim-efficient",
    )


def epoch(core: EnterpriseService, tenant: str) -> int:
    with unit(core.db, tenant) as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(Journal)
                .where(Journal.tenant == tenant, Journal.operation == "simulation.reset")
            )
            or 0
        )


def _outcome(
    core: EnterpriseService,
    identity: Principal,
    customer: str,
    outcome_id: str,
    spec: tuple[str, str | None, str | None],
    channel: str | None = None,
) -> None:
    from growth.enterprise.measurement import record_outcome

    kind, amount, margin = spec
    with unit(core.db, identity.tenant) as session:
        if session.get(Outcome, (identity.tenant, outcome_id)):
            return  # Re-running the demo is idempotent.
    try:
        record_outcome(
            core,
            identity,
            OutcomeEvent.model_validate(
                {
                    "outcomeId": outcome_id,
                    "tenantId": identity.tenant,
                    "region": identity.region,
                    "customerRef": customer,
                    "outcome": kind,
                    "occurredAt": now(),
                    "source": DEMO_SOURCE,
                    "amount": Decimal(amount) if amount else None,
                    "contributionMargin": Decimal(margin) if margin else None,
                    "currency": "USD" if amount else None,
                    "channel": channel,
                }
            ),
        )
    except DomainError as error:
        if error.code != "OUTCOME_ID_CONFLICT":
            raise


def provenance(at: Any) -> dict[str, dict[str, Any]]:
    """Synthetic per-source provenance (ADR-020): each system last confirmed its data recently."""
    from datetime import timedelta

    stamps = {
        "identity": ("identity-graph", "contract", timedelta(hours=3)),
        "consent": ("consent-platform", "consent", timedelta(hours=2)),
        "crm": ("crm", "legitimate_interest", timedelta(hours=6)),
        "service": ("service-desk", "contract", timedelta(minutes=2)),
        "order": ("order-management", "contract", timedelta(minutes=5)),
        "catalog": ("commerce-catalog", "not_applicable", timedelta(minutes=1)),
    }
    return {
        source: {"system": system, "consentBasis": basis, "observedAt": at - age}
        for source, (system, basis, age) in stamps.items()
    }


def _signal(
    core: EnterpriseService,
    identity: Principal,
    customer: str,
    context: dict[str, Any],
    signal: str,
    aggregate: str,
    correlation: str,
) -> dict[str, Any]:
    core.fixture(
        identity,
        CustomerContext.model_validate(
            {
                "customerRef": customer,
                "region": identity.region,
                "observedAt": now(),
                "provenance": provenance(now()),
                **context,
            }
        ),
    )
    event = SignalEvent.model_validate(
        {
            "eventId": str(uuid4()),
            "tenantId": identity.tenant,
            "region": identity.region,
            "aggregateId": aggregate,
            "customerRef": customer,
            "signal": signal,
            "occurredAt": now(),
            "correlationId": correlation,
            "source": DEMO_SOURCE,
        }
    )
    return core.ingest(identity, event)


def seed(
    core: EnterpriseService, identity: Principal, execution: str, population: int = 0
) -> list[dict[str, Any]]:
    with unit(core.db, identity.tenant) as session:
        record = session.get(Organization, identity.tenant)
        config = (
            TenantConfig.model_validate(record.config)
            if record
            else demo_config(identity.tenant, identity.region)
        )
    core.provision(config.model_copy(update={"simulationEnabled": True}), identity.subject)
    run = epoch(core, identity.tenant)
    results = []
    for story in STORIES:
        customer = story_ref(story, identity.tenant, config.policyVersion, config.holdoutFraction)
        correlation = str(uuid5(NAMESPACE_URL, f"growth-os:{identity.tenant}:{run}:{story.key}"))
        for position, step in enumerate(story.steps):
            context = {**BASE_CONTEXT, **step.get("context", {})}
            if step.get("before"):
                _outcome(
                    core,
                    identity,
                    customer,
                    f"synthetic-{story.key}-{position}-before",
                    step["before"],
                )
            if step["signal"] == "human_contact_requested":
                # The customer used the person link in a message (ADR-021).
                core.fixture(identity, CustomerContext.model_validate(
                    {"customerRef": customer, "region": identity.region, "observedAt": now(),
                     "provenance": provenance(now()), **context}))  # fmt: skip
                result = request_person(
                    core, identity, customer, f"demo-e{run}-{story.key}-{position}"
                )
            else:
                result = _signal(
                    core,
                    identity,
                    customer,
                    context,
                    step["signal"],
                    f"demo-e{run}-{story.key}-{position}",
                    correlation,
                )
            # Planning is idempotent; planning now keeps each story causal in durable mode too.
            core.plan(identity.tenant, result["workflowId"])
            # An order recorded before execution would (correctly) suppress recovery at the
            # execution-time recheck, so execute first. Execution is idempotent and safe to run
            # concurrently with the durable worker.
            if execution == "inline" or step.get("after") or step.get("settle"):
                core.execute(identity.tenant, result["workflowId"])
            if step.get("after"):
                _outcome(
                    core,
                    identity,
                    customer,
                    f"synthetic-{story.key}-{position}-after",
                    step["after"],
                )
            results.append(
                {
                    **result,
                    "story": story.key,
                    "storyTitle": story.title,
                    "demonstrates": story.demonstrates,
                    "customerRef": customer,
                    "customerName": story.name,
                    "signal": step["signal"],
                }
            )
    for index, member in enumerate(cohort(population)):
        correlation = str(uuid5(NAMESPACE_URL, f"growth-os:{identity.tenant}:{run}:{member.ref}"))
        result = _signal(
            core,
            identity,
            member.ref,
            {**BASE_CONTEXT, **member.context},
            "cart_abandoned",
            f"demo-e{run}-cohort-{index:04d}",
            correlation,
        )
        core.plan(identity.tenant, result["workflowId"])
        view = core.execute(identity.tenant, result["workflowId"])
        treated = any(
            a["domain"] == "Marketing" and a["state"] == "ACCEPTED" for a in view["actions"]
        )
        # Synthetic outcome model, seeded per member so results never depend on ordering.
        rng = random.Random(f"{COHORT_SEED}-{index}")  # nosec B311 - synthetic outcomes
        probability = member.propensity + (SYNTHETIC_TREATMENT_UPLIFT if treated else 0)
        if rng.random() < probability:
            sku = member.cart[0]
            _outcome(core, identity, member.ref, f"synthetic-cohort-{index:04d}", order(sku))
    results += seed_agents(core, identity, execution, run, config)
    return results


def _saturday(at: Any) -> Any:
    """The next Saturday at least three days away (deterministic delivery deadline)."""
    days = (5 - at.weekday()) % 7
    return (at + timedelta(days=days + (7 if days < 3 else 0))).replace(
        hour=23, minute=0, second=0, microsecond=0
    )


def seed_agents(
    core: EnterpriseService, identity: Principal, execution: str, run: int, config: TenantConfig
) -> list[dict[str, Any]]:
    """Agent channel stories (ADR-015): deterministic and reset by demo-reset."""
    from growth.enterprise import agent_channel
    from growth.enterprise.contracts import AgentMandate, AgentPurchaseRequest

    stories = {s.key: s for s in STORIES}
    results = []
    for agent in AGENT_STORIES:
        story = stories[agent.principal_story]
        customer = story_ref(story, identity.tenant, config.policyVersion, config.holdoutFraction)
        at = now()
        core.fixture(
            identity,
            CustomerContext.model_validate(
                {
                    "customerRef": customer,
                    "region": identity.region,
                    "observedAt": at,
                    "provenance": provenance(at),
                    **BASE_CONTEXT,
                    **agent.context,
                }
            ),
        )
        mandate = AgentMandate(
            mandateId=f"mandate-e{run}-{agent.key}",
            agentId=agent.agent_id,
            agentPlatform=agent.platform,
            principal=customer,
            scope="purchase",
            maxAmount=Decimal(agent.max_amount),
            currency="USD",
            allowedMerchants=[config.brand],
            expiresAt=at + timedelta(days=30),
            offersAllowed=agent.offers_allowed,
            verification=agent.verification,
        )
        agent_channel.register_mandate(core, identity, mandate)
        request = AgentPurchaseRequest(
            requestId=f"agent-e{run}-{agent.key}",
            mandateId=mandate.mandateId,
            lines=[{"productRef": agent.sku, "quantity": agent.quantity}],
            deliverBy=_saturday(at) if agent.deliver_by_saturday else None,
        )
        result = agent_channel.submit_request(core, identity, request)
        if result.get("workflowId"):
            core.plan(identity.tenant, result["workflowId"])
            view = core.execute(identity.tenant, result["workflowId"])
            checkout = next(
                (a for a in view["actions"] if a["tool"] == "create_agent_checkout"), None
            )
            if checkout and checkout["state"] == "ACCEPTED":
                quote = next(
                    c["quote"]
                    for c in view["decision"]["candidates"]
                    if c["tool"] == "create_agent_checkout"
                )
                margin = Decimal(str(quote["total"])) - sum(
                    Decimal(str(line["lineTotal"])) * (1 - PRODUCTS[line["productRef"]].margin)
                    for line in quote["lines"]
                )
                _outcome(
                    core,
                    identity,
                    customer,
                    f"synthetic-agent-{agent.key}",
                    ("order_placed", str(quote["total"]), str(margin.quantize(Decimal("0.01")))),
                    channel="agent",
                )
        results.append(
            {
                **result,
                "story": agent.key,
                "storyTitle": agent.title,
                "demonstrates": agent.demonstrates,
                "customerRef": customer,
                "customerName": story.name,
                "signal": "agent_purchase_request",
            }
        )
    return results


def reset(db: Any, vendor_db: Any, tenant: str, region: str, actor: str) -> dict[str, int]:
    """Remove one synthetic tenant's operational, analytical and simulated vendor state.

    Requires database-owner credentials (the application role has no DELETE grant). The
    hash-chained audit log is immutable and is kept; a ``simulation.reset`` record is appended,
    which also advances the demo epoch so reseeded workflows get fresh durable IDs.
    """
    from sqlalchemy import delete
    from sqlalchemy.orm import Session

    from growth.db import Receipt as LegacyReceipt
    from growth.db import Row, Tenant, VendorFault
    from growth.enterprise.contracts import Scope
    from growth.enterprise.models import (
        Action,
        AgentMandateRecord,
        AgentRequestRecord,
        Assignment,
        CustomerFixture,
        IdentityRecord,
        IngestWindow,
        ModelUsage,
        OrderEvidence,
        Outbox,
        Receipt,
        VendorRecord,
        Workflow,
    )
    from growth.enterprise.storage import digest, journal

    counts: dict[str, int] = {}
    with unit(db, tenant, exclusive=True) as session:
        org = session.get(Organization, tenant)
        if org is not None:
            existing = TenantConfig.model_validate(org.config)
            # Only the synthetic demonstration tenant can be reset.
            if existing.brand not in (BRAND, SYNTHETIC_DEFAULT_BRAND):
                raise DomainError("RESET_ONLY_FOR_SYNTHETIC_DEMO_TENANT", 403)
            if existing.region != region:
                raise DomainError("REGION_DENIED", 403)
        for model in (
            ModelUsage,
            AgentRequestRecord,
            AgentMandateRecord,
            Action,
            Outbox,
            Receipt,
            Assignment,
            Outcome,
            OrderEvidence,
            CustomerFixture,
            IdentityRecord,
            IngestWindow,
            Workflow,
            Row,
        ):
            result = session.execute(delete(model).where(model.tenant == tenant))
            counts[model.__tablename__] = int(getattr(result, "rowcount", 0) or 0)
        session.execute(delete(Tenant).where(Tenant.id == tenant))
        session.execute(delete(Organization).where(Organization.id == tenant))
        journal(
            session,
            Scope(
                tenantId=tenant,
                region=region,
                customerRef="system",
                purpose="cart_recovery",
                correlationId=str(uuid4()),
                workflowId=digest([tenant, "simulation.reset"]),
                policyVersion="reset",
                actor=actor,
            ),
            "simulation.reset",
            "SYNTHETIC_STATE_CLEARED",
        )
    with Session(vendor_db) as session, session.begin():
        for vendor_model in (VendorRecord, VendorFault, LegacyReceipt):
            session.execute(delete(vendor_model).where(vendor_model.tenant == tenant))
    return counts


MATURE_EXPERIMENT = f"cart_recovery:{DEMO_POLICY}-mature-sample"


def seed_mature_cohort(db: Any, tenant: str, region: str, per_arm: int = 600) -> int:
    """Seed a larger, backdated synthetic cart-recovery holdout with closed 72-hour windows.

    Development only, behind ``demo_reset --mature-cohort``. It exists so the incremental cost
    and ROI path can be demonstrated; it is synthetic and labelled as such everywhere it shows.
    Treatment converts 15% and control 9%, both on the same synthetic order value.
    """
    from datetime import timedelta

    from growth.enterprise.models import Assignment
    from growth.enterprise.storage import digest

    start = now() - timedelta(days=6)
    rows = 0
    with unit(db, tenant, exclusive=True) as session:
        org = session.get(Organization, tenant)
        if org is None or TenantConfig.model_validate(org.config).brand != BRAND:
            raise DomainError("RESET_ONLY_FOR_SYNTHETIC_DEMO_TENANT", 403)
        for arm, rate in (("treatment", 0.15), ("control", 0.09)):
            for i in range(per_arm):
                customer = f"mature-{arm[0]}-{i:04d}"
                created = start + timedelta(minutes=i)
                if session.get(Assignment, (tenant, MATURE_EXPERIMENT, customer)):
                    continue
                session.add(
                    Assignment(
                        tenant=tenant,
                        experiment=MATURE_EXPERIMENT,
                        customer=customer,
                        arm=arm,
                        created=created,
                    )
                )
                rows += 1
                if i < round(per_arm * rate):
                    session.add(
                        Outcome(
                            tenant=tenant,
                            id=f"mature-order-{customer}",
                            region=region,
                            customer=customer,
                            kind="order_placed",
                            amount_minor=12000,
                            margin_minor=3600,
                            currency="USD",
                            occurred=created + timedelta(hours=20),
                            source=DEMO_SOURCE,
                            digest=digest([tenant, customer, "mature-order"]),
                        )
                    )
    return rows
