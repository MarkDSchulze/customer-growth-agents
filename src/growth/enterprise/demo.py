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
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import func, select

from growth.contracts import Principal
from growth.db import now
from growth.engine import DomainError
from growth.enterprise.contracts import (
    CustomerContext,
    Offer,
    OutcomeEvent,
    SignalEvent,
    TenantConfig,
)
from growth.enterprise.demo_data import (
    BASE_CONTEXT,
    BRAND,
    COHORT_SEED,
    DEMO_HOLDOUT,
    DEMO_POLICY,
    STORIES,
    cohort,
    order,
    story_ref,
)
from growth.enterprise.models import Journal, Organization, Outcome
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import unit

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
    )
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
                }
            ),
        )
    except DomainError as error:
        if error.code != "OUTCOME_ID_CONFLICT":
            raise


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
            {"customerRef": customer, "region": identity.region, "observedAt": now(), **context}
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
            if execution == "inline" or step.get("after"):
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
        Assignment,
        CustomerFixture,
        IdentityRecord,
        IngestWindow,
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
