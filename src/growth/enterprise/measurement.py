"""Outcome capture and experiment measurement for regional workflows.

Operational records (workflows, actions, receipts) and analytical outcomes are kept in separate
tables. Outcomes come from authoritative systems of record and are associated with
experiment assignments only at report time, inside a fixed observation window.
"""

import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import func, select

from growth.contracts import Principal
from growth.db import now
from growth.engine import DomainError
from growth.enterprise.contracts import (
    PURPOSE_OUTCOMES,
    TRUST_OUTCOMES,
    OutcomeEvent,
    Purpose,
    Scope,
)
from growth.enterprise.models import Action, Assignment, Journal, OrderEvidence, Outcome, Workflow
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import aware, digest, journal, unit

OBSERVATION_HOURS = 72
# Below this many customers per arm, results are labelled insufficient for a causal reading.
MIN_ARM_SIZE = 100
CONTACT_TOOLS = {"trigger_approved_journey", "activate_approved_audience"}


def _minor(value: Any) -> int | None:
    return None if value is None else int(round(value * 100))


def _purposes_for(kind: str, purposes: list[str]) -> list[str]:
    if kind in TRUST_OUTCOMES:
        # Trust outcomes (ADR-021) are measured against every purpose, never as conversions.
        return sorted(purposes, key=lambda p: p != "service_recovery")
    return [p for p in purposes if kind in PURPOSE_OUTCOMES.get(p, set())]


def record_outcome(core: EnterpriseService, identity: Principal, event: OutcomeEvent) -> bool:
    if event.tenantId != identity.tenant or event.region != identity.region:
        raise DomainError("TENANT_OR_REGION_MISMATCH", 403)
    scoped = _purposes_for(event.outcome, list(identity.purposes))
    if not scoped:
        raise DomainError("PURPOSE_DENIED", 403)
    if event.occurredAt > now() + timedelta(minutes=5):
        raise DomainError("EVENT_TIME_IN_FUTURE", 422)
    # Outcomes recorded before the channel field existed keep the same fingerprint.
    fingerprint = digest(
        event.model_dump(mode="json", exclude={"channel"} if event.channel is None else set())
    )
    with unit(core.db, identity.tenant, event.customerRef) as session:
        config = core.config(session, identity.tenant, identity.region)
        existing = session.get(Outcome, (identity.tenant, event.outcomeId))
        if existing:
            if existing.digest != fingerprint:
                raise DomainError("OUTCOME_ID_CONFLICT")
            return False
        session.add(
            Outcome(
                tenant=identity.tenant,
                id=event.outcomeId,
                region=event.region,
                customer=event.customerRef,
                kind=event.outcome,
                amount_minor=_minor(event.amount),
                margin_minor=_minor(event.contributionMargin),
                currency=event.currency,
                occurred=event.occurredAt,
                source=event.source,
                digest=fingerprint,
                channel=event.channel,
            )
        )
        if event.outcome == "order_placed":
            # An authoritative order also suppresses later recovery for the same customer.
            order = session.get(OrderEvidence, (identity.tenant, event.outcomeId))
            if order and order.customer != event.customerRef:
                raise DomainError("ORDER_IDENTITY_CONFLICT")
            if not order:
                session.add(
                    OrderEvidence(
                        tenant=identity.tenant,
                        order_ref=event.outcomeId,
                        customer=event.customerRef,
                        occurred=event.occurredAt,
                    )
                )
        scope = Scope(
            tenantId=identity.tenant,
            region=identity.region,
            customerRef=event.customerRef,
            purpose=cast(Purpose, scoped[0]),
            correlationId=str(uuid4()),
            workflowId=digest([identity.tenant, "outcome", event.outcomeId]),
            policyVersion=config.policyVersion,
            actor=identity.subject,
        )
        journal(session, scope, "outcome.observed", event.outcome.upper())
    return True


def wilson(k: int, n: int) -> tuple[float, float]:
    """Wilson score interval; informative for small samples and zero conversions."""
    p, z = k / n, 1.96
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, center - half), min(1.0, center + half)


def _cohort(
    people: list[Assignment], outcomes: dict[str, list[Outcome]], kinds: set[str], at: datetime
) -> dict[str, Any]:
    converted: set[str] = set()
    revenue: dict[str, float] = defaultdict(float)
    margin: dict[str, float] = defaultdict(float)
    matured = 0
    for person in people:
        start = aware(person.created)
        end = start + timedelta(hours=OBSERVATION_HOURS)
        matured += end <= at
        for outcome in outcomes.get(person.customer, []):
            if outcome.kind in kinds and start <= aware(outcome.occurred) <= end:
                converted.add(person.customer)
                if outcome.currency and outcome.amount_minor is not None:
                    revenue[outcome.currency] += outcome.amount_minor / 100
                if outcome.currency and outcome.margin_minor is not None:
                    margin[outcome.currency] += outcome.margin_minor / 100
    n = len(people)
    return {
        "n": n,
        "observationComplete": matured,
        "conversions": len(converted),
        "conversionRate": len(converted) / n if n else None,
        "interval95": list(wilson(len(converted), n)) if n else None,
        "attributedRevenueByCurrency": dict(revenue),
        "contributionMarginByCurrency": dict(margin),
    }


def trust_measures(
    people: list[Assignment], outcomes: dict[str, list[Outcome]], at: datetime
) -> dict[str, Any]:
    """Escalations, complaints and opt-outs within the window, by arm (ADR-021).

    A harm signal is raised when the treatment rate's lower bound exceeds the control rate's
    upper bound: contact made things measurably worse, whatever it did for conversion.
    """
    arms = {arm: [p for p in people if p.arm == arm] for arm in ("treatment", "control")}
    kinds: dict[str, Any] = {}
    for kind in TRUST_OUTCOMES:
        rates = {}
        for arm, members in arms.items():
            cohort = _cohort(members, outcomes, {kind}, at)
            rates[arm] = {
                "n": cohort["n"],
                "customers": cohort["conversions"],
                "rate": cohort["conversionRate"],
                "interval95": cohort["interval95"],
            }
        t, c = rates["treatment"], rates["control"]
        harm = bool(t["n"] and c["n"] and t["interval95"][0] > c["interval95"][1])
        kinds[kind] = {**rates, "harmSignal": harm}
    return {
        "observationHours": OBSERVATION_HOURS,
        "kinds": kinds,
        "harmSignal": any(k["harmSignal"] for k in kinds.values()),
    }


def report(core: EnterpriseService, identity: Principal) -> dict[str, Any]:
    with unit(core.db, identity.tenant) as session:
        core.config(session, identity.tenant, identity.region)
        assignments = [
            a
            for a in session.scalars(
                select(Assignment).where(Assignment.tenant == identity.tenant).limit(200000)
            )
            if a.experiment.split(":", 1)[0] in identity.purposes
        ]
        customers = {a.customer for a in assignments}
        outcomes: dict[str, list[Outcome]] = defaultdict(list)
        for outcome in session.scalars(
            select(Outcome).where(Outcome.tenant == identity.tenant).limit(500000)
        ):
            if outcome.customer in customers:
                outcomes[outcome.customer].append(outcome)
        exposures = dict(
            session.execute(
                select(Workflow.purpose, func.count())
                .join(Action, (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow))
                .where(
                    Action.tenant == identity.tenant,
                    Action.state == "ACCEPTED",
                    Action.tool.in_(CONTACT_TOOLS),
                )
                .group_by(Workflow.purpose)
            ).all()
        )
        # Detach loaded rows so they stay readable after the read-only unit commits.
        session.expunge_all()
    at = now()
    experiments = []
    grouped: dict[str, list[Assignment]] = defaultdict(list)
    for a in assignments:
        grouped[a.experiment].append(a)
    for experiment, people in sorted(grouped.items()):
        purpose, policy = experiment.split(":", 1)
        kinds = PURPOSE_OUTCOMES.get(purpose, set())
        treatment = _cohort([p for p in people if p.arm == "treatment"], outcomes, kinds, at)
        control = _cohort([p for p in people if p.arm == "control"], outcomes, kinds, at)
        lift, interval, incremental = None, None, None
        if treatment["n"] and control["n"]:
            lift = treatment["conversionRate"] - control["conversionRate"]
            tl, tu = treatment["interval95"]
            cl, cu = control["interval95"]
            interval = [tl - cu, tu - cl]
        if not (treatment["n"] and control["n"]):
            evidence = "not_randomized"
            reading = (
                "Service recovery is never withheld, so there is no control group."
                if purpose == "service_recovery"
                else "No customer in this experiment is in the control group (zero holdout, "
                "or every eligible customer was assigned to treatment); only attributed "
                "outcomes can be shown."
            )
        elif (
            min(treatment["n"], control["n"]) < MIN_ARM_SIZE
            or treatment["observationComplete"] < treatment["n"]
            or control["observationComplete"] < control["n"]
        ):
            evidence = "insufficient_sample"
            reading = (
                f"Fewer than {MIN_ARM_SIZE} customers per arm or open observation windows. "
                "The difference is descriptive and is not evidence of incremental lift."
            )
        else:
            evidence = "experimental_estimate"
            reading = (
                "Randomized treatment/control with complete windows. The interval expresses "
                "uncertainty; it is not a guarantee of future lift."
            )
            incremental = {
                cur: treatment["contributionMarginByCurrency"].get(cur, 0) / treatment["n"]
                - control["contributionMarginByCurrency"].get(cur, 0) / control["n"]
                for cur in set(treatment["contributionMarginByCurrency"])
                | set(control["contributionMarginByCurrency"])
            }
        offer = policy.startswith("offer-")
        if offer:
            # ADR-014: both arms received the same approved message; only the offer differs.
            reading = (
                f"Offer experiment for {policy.removeprefix('offer-')}: treatment received the "
                "approved offer, control the same message without it. " + reading
            )
        experiments.append(
            {
                "experimentId": experiment,
                "experimentType": "offer" if offer else "journey",
                "purpose": purpose,
                "policyVersion": policy,
                "eligiblePopulation": len(people),
                "outcomeKinds": sorted(kinds),
                "observationHours": OBSERVATION_HOURS,
                "exposures": exposures.get(purpose, 0),
                "cohorts": {"treatment": treatment, "control": control},
                "absoluteLift": lift,
                "conservative95Interval": interval,
                "incrementalMarginPerEligibleCustomer": incremental,
                "evidenceLevel": evidence,
                "interpretation": reading,
                "trust": trust_measures(people, outcomes, at),
            }
        )
    return {
        "northStar": "Incremental contribution margin per eligible customer",
        "experiments": experiments,
        "agentChannel": agent_channel(core, identity)
        if "agent_commerce" in identity.purposes
        else None,
        "minimumArmSize": MIN_ARM_SIZE,
        "dataClassification": "synthetic" if core.connector_registry is None else "configured",
        "disclaimer": "Attributed revenue is not incremental revenue. Synthetic data is not "
        "realized business performance.",
    }


def _outcome_view(o: Outcome) -> dict[str, Any]:
    return {
        "outcomeId": o.id,
        "outcome": o.kind,
        "occurredAt": aware(o.occurred).isoformat(),
        "amount": None if o.amount_minor is None else o.amount_minor / 100,
        "contributionMargin": None if o.margin_minor is None else o.margin_minor / 100,
        "currency": o.currency,
        "source": o.source,
    }


def journey(core: EnterpriseService, identity: Principal, customer: str) -> dict[str, Any]:
    kinds = set().union(*(PURPOSE_OUTCOMES.get(p, set()) for p in identity.purposes))
    if "service_recovery" in identity.purposes:
        # A customer asking for a person, complaining or opting out is part of their journey
        # (ADR-021); it is visible to the purpose that handles it.
        kinds |= set(TRUST_OUTCOMES)
    with unit(core.db, identity.tenant) as session:
        core.config(session, identity.tenant, identity.region)
        rows = list(
            session.scalars(
                select(Workflow)
                .where(
                    Workflow.tenant == identity.tenant,
                    Workflow.customer == customer,
                    Workflow.purpose.in_(identity.purposes),
                )
                .order_by(Workflow.created, Workflow.id)
                .limit(200)
            )
        )
        workflows = [core._view(session, w) for w in rows]
        outcomes = [
            _outcome_view(o)
            for o in session.scalars(
                select(Outcome)
                .where(Outcome.tenant == identity.tenant, Outcome.customer == customer)
                .order_by(Outcome.occurred)
                .limit(200)
            )
            if o.kind in kinds
        ]
        assignments = [
            {"experimentId": a.experiment, "arm": a.arm, "assignedAt": aware(a.created).isoformat()}
            for a in session.scalars(
                select(Assignment).where(
                    Assignment.tenant == identity.tenant, Assignment.customer == customer
                )
            )
            if a.experiment.split(":", 1)[0] in identity.purposes
        ]
    timeline = [
        {
            "at": w["createdAt"],
            "kind": "signal",
            "workflowId": w["workflowId"],
            "title": w["explanation"]["title"],
            "state": w["state"],
            "headline": w["explanation"]["headline"],
        }
        for w in workflows
    ] + [
        {
            "at": o["occurredAt"],
            "kind": "outcome",
            "title": o["outcome"],
            "state": "OBSERVED",
            "headline": f"Outcome observed from {o['source']}",
        }
        for o in outcomes
    ]
    timeline.sort(key=lambda item: str(item["at"]))
    return {
        "customerRef": customer,
        "workflows": workflows,
        "outcomes": outcomes,
        "assignments": assignments,
        "timeline": timeline,
        "domainsEngaged": sorted(
            {d for w in workflows for d in w["explanation"]["domainsEngaged"]}
        ),
    }


def trace(core: EnterpriseService, identity: Principal, wid: str) -> dict[str, Any]:
    core.get(identity, wid)
    with unit(core.db, identity.tenant) as session:
        records = session.scalars(
            select(Journal)
            .where(Journal.tenant == identity.tenant, Journal.workflow == wid)
            .order_by(Journal.sequence)
            .limit(500)
        )
        return {
            "workflowId": wid,
            "events": [
                {
                    "sequence": r.sequence,
                    "at": aware(r.created).isoformat(),
                    "actor": r.actor,
                    "operation": r.operation,
                    "outcome": r.outcome,
                    "policyVersion": r.policy,
                    "correlationId": r.correlation,
                    "recordHash": r.record_hash,
                }
                for r in records
            ],
        }


def agent_channel(core: EnterpriseService, identity: Principal) -> dict[str, Any]:
    """Agent channel funnel (ADR-015). Customer-initiated, so there is no holdout: attributed
    outcomes only, never presented as incremental."""
    from collections import Counter

    from growth.enterprise.models import AgentRequestRecord

    with unit(core.db, identity.tenant) as session:
        rows = [
            (r.status, list(r.reasons))
            for r in session.scalars(
                select(AgentRequestRecord).where(AgentRequestRecord.tenant == identity.tenant)
            )
        ]
        states = list(
            session.execute(
                select(Action.tool, Action.state, Action.approver).where(
                    Action.tenant == identity.tenant,
                    Action.tool.in_(["issue_agent_quote", "create_agent_checkout"]),
                )
            ).all()
        )
        outcomes = [
            (o.currency, o.amount_minor)
            for o in session.scalars(
                select(Outcome).where(Outcome.tenant == identity.tenant, Outcome.channel == "agent")
            )
        ]
    verified = sum(status == "VERIFIED" for status, _ in rows)
    refused = Counter(r[0] for status, r in rows if status == "REFUSED" and r)
    checkouts = [s for s in states if s[0] == "create_agent_checkout"]
    completed = sum(s[1] == "ACCEPTED" for s in checkouts)
    revenue: dict[str, float] = defaultdict(float)
    for currency, amount in outcomes:
        if currency and amount is not None:
            revenue[currency] += amount / 100
    return {
        "requests": len(rows),
        "verified": verified,
        "refused": sum(refused.values()),
        "refusedByReason": dict(refused),
        "quotesIssued": sum(s[0] == "issue_agent_quote" and s[1] == "ACCEPTED" for s in states),
        "checkoutsCompleted": completed,
        "checkoutsAwaitingApproval": sum(s[1] == "AWAITING_APPROVAL" for s in checkouts),
        "checkoutsApproved": sum(bool(s[2]) for s in checkouts),
        "checkoutsSuppressed": sum(s[1] == "SUPPRESSED" for s in checkouts),
        "conversionRate": completed / verified if verified else None,
        "agentOutcomes": len(outcomes),
        "attributedRevenueByCurrency": dict(revenue),
        "evidenceLevel": "not_randomized",
        "interpretation": "Agent purchases are customer-initiated and never withheld, so there is "
        "no control group. Revenue through the agent channel is attributed, not incremental.",
    }
