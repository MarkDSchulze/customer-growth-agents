"""Synthetic cross-domain demo stories.

Every outcome shown in the console is produced by the real ingest -> plan -> policy -> execute
path. The demo only plays the role of the systems of record: it writes synthetic customer
context fixtures and synthetic outcomes, then sends canonical signals. Nothing leaves the
simulation adapter.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import uuid4

from growth.contracts import Principal
from growth.db import now
from growth.enterprise.contracts import (
    CustomerContext,
    OutcomeEvent,
    Product,
    SignalEvent,
    TenantConfig,
)
from growth.enterprise.models import Organization
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import unit

DEMO_SOURCE = "console-enterprise-demo"


@dataclass(frozen=True)
class Step:
    signal: str
    context: dict[str, Any] = field(default_factory=dict)
    # Synthetic authoritative outcome to record (kind, amount, margin) before or after the step.
    outcome_before: tuple[str, str | None, str | None] | None = None
    outcome_after: tuple[str, str | None, str | None] | None = None


@dataclass(frozen=True)
class Story:
    key: str
    title: str
    demonstrates: str
    steps: list[Step]


BASE: dict[str, Any] = {
    "emailConsent": True,
    "advertisingConsent": True,
    "leadFit": 90,
    "engagement": 85,
    "products": [{"productRef": "sku-enterprise-001", "inStock": True}],
}

STORIES: list[Story] = [
    Story(
        "A",
        "Service-aware abandoned-cart recovery",
        "Commerce signal informs Marketing; eligible recovery journey and product "
        "recommendation execute; a later order closes the observation.",
        [Step("cart_abandoned", outcome_after=("order_placed", "120.00", "36.00"))],
    ),
    Story(
        "B",
        "Lead to sales conversion",
        "Strategic Priority A lead routes a seller task to the account team and enrolls an "
        "approved nurture journey; the CRM later reports conversion.",
        [
            Step(
                "lead_submitted",
                {"accountTier": "strategic"},
                outcome_after=("lead_converted", None, None),
            )
        ],
    ),
    Story(
        "C",
        "Audience and acquisition opportunity",
        "Advertising proposes approved audience membership; a human administrator must "
        "approve. No spend authority exists.",
        [Step("audience_requested")],
    ),
    Story(
        "D",
        "Product interest to purchase",
        "Commerce checks inventory and price; Sales engages a strategic account.",
        [Step("product_interest", {"accountTier": "strategic"})],
    ),
    Story(
        "E",
        "Service recovery to retention",
        "A critical case creates a recovery task and suppresses a cart promotion for the "
        "same customer. After the service system confirms resolution, retention is "
        "re-evaluated and approved.",
        [
            Step("service_risk", {"severeCase": True}),
            Step("cart_abandoned", {"severeCase": True}),
            Step(
                "case_resolved",
                {"severeCase": False, "serviceRecovered": True},
                outcome_after=("retention_renewed", "240.00", "60.00"),
            ),
        ],
    ),
    Story(
        "F",
        "Opted-out customer",
        "Email consent is absent: Marketing is suppressed while the non-contact Commerce "
        "recommendation remains eligible.",
        [Step("cart_abandoned", {"emailConsent": False})],
    ),
    Story(
        "G",
        "Completed order suppresses recovery",
        "The order system already recorded a purchase, so recovery is unnecessary.",
        [Step("cart_abandoned", outcome_before=("order_placed", "89.00", "22.00"))],
    ),
    Story(
        "H",
        "Out-of-stock interest",
        "No eligible product and a low-fit lead: Commerce and Sales both decline.",
        [
            Step(
                "product_interest",
                {
                    "products": [{"productRef": "sku-enterprise-002", "inStock": False}],
                    "leadFit": 30,
                    "engagement": 40,
                },
            )
        ],
    ),
    Story(
        "I",
        "Unqualified lead to nurture",
        "Lead score is below threshold, so seller time is protected and Marketing nurtures.",
        [Step("lead_submitted", {"leadFit": 35, "engagement": 50})],
    ),
]


def _outcome(
    core: EnterpriseService,
    identity: Principal,
    customer: str,
    position: int,
    spec: tuple[str, str | None, str | None],
) -> None:
    from growth.engine import DomainError
    from growth.enterprise.measurement import record_outcome
    from growth.enterprise.models import Outcome

    kind, amount, margin = spec
    outcome_id = f"synthetic-{kind}-{customer}-{position}"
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


def seed(core: EnterpriseService, identity: Principal, execution: str) -> list[dict[str, Any]]:
    with unit(core.db, identity.tenant) as session:
        record = session.get(Organization, identity.tenant)
        config = (
            TenantConfig.model_validate(record.config)
            if record
            else TenantConfig(tenantId=identity.tenant, region=identity.region, holdoutFraction=0)
        )
    core.provision(config.model_copy(update={"simulationEnabled": True}), identity.subject)
    results = []
    for index, story in enumerate(STORIES):
        customer = f"cust-enterprise-{index:03}"
        for position, step in enumerate(story.steps):
            core.fixture(
                identity,
                CustomerContext.model_validate(
                    {
                        "customerRef": customer,
                        "region": identity.region,
                        "observedAt": now(),
                        **BASE,
                        "products": [Product.model_validate(p) for p in BASE["products"]],
                        **step.context,
                    }
                ),
            )
            if step.outcome_before:
                _outcome(core, identity, customer, position, step.outcome_before)
            event = SignalEvent.model_validate(
                {
                    "eventId": str(uuid4()),
                    "tenantId": identity.tenant,
                    "region": identity.region,
                    "aggregateId": f"enterprise-demo-{index:03}-{position}",
                    "customerRef": customer,
                    "signal": step.signal,
                    "occurredAt": now(),
                    "correlationId": str(uuid4()),
                    "source": DEMO_SOURCE,
                }
            )
            result = core.ingest(identity, event)
            # Planning is idempotent, so planning here (before the next step changes the
            # synthetic source context) keeps each story causal in durable mode too.
            core.plan(identity.tenant, result["workflowId"])
            # An order recorded before execution would (correctly) suppress recovery at the
            # execution-time recheck, so execute first. Execution is idempotent and safe to
            # run concurrently with the durable worker.
            if execution == "inline" or step.outcome_after:
                core.execute(identity.tenant, result["workflowId"])
            if step.outcome_after:
                _outcome(core, identity, customer, position, step.outcome_after)
            results.append(
                {
                    **result,
                    "story": story.key,
                    "storyTitle": story.title,
                    "demonstrates": story.demonstrates,
                    "customerRef": customer,
                    "signal": step.signal,
                }
            )
    return results
