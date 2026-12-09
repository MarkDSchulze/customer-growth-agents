"""AI unit economics (ADR-018): what decisions cost, and what that cost bought.

Cost comes from metered model calls (`enterprise_model_usage`) priced by the model profile.
Value comes only from the randomized holdout (`measurement.report`):

- cost per decision, per executed action and per approved action are operational ratios;
- cost per *attributed* conversion is shown and labelled attributed, not causal;
- cost per *incremental* conversion and ROI are computed only where the experiment is an
  `experimental_estimate`, and always as a range from the lift interval. Attributed revenue is
  never used for ROI.

A configurable manual-handling cost per domain action gives a comparison baseline.
"""

from collections import defaultdict
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import func, select

from growth.contracts import Principal
from growth.enterprise.contracts import Domain
from growth.enterprise.measurement import report
from growth.enterprise.metering import ESTIMATED
from growth.enterprise.model_registry import SYNTHETIC_PRICE
from growth.enterprise.models import Action, ModelUsage, Workflow
from growth.enterprise.service import EnterpriseService
from growth.enterprise.storage import unit

ATTRIBUTED = "Attributed, not causal: conversions by treated customers, with or without AI."


def _money(micros: int | float | None) -> float | None:
    return None if micros is None else round(micros / 1_000_000, 6)


def _ratio(cost: float, count: int) -> float | None:
    return round(cost / count, 6) if count else None


def incremental(
    experiment: dict[str, Any], cost_per_decision: float | None, currency: str
) -> dict[str, Any]:
    """Cost per incremental conversion and ROI as ranges, only from a randomized estimate."""
    base = {
        "experimentId": experiment["experimentId"],
        "purpose": experiment["purpose"],
        "evidenceLevel": experiment["evidenceLevel"],
    }
    if experiment["evidenceLevel"] != "experimental_estimate":
        return {**base, "estimable": False, "reason": experiment["interpretation"]}
    if cost_per_decision is None:
        return {
            **base,
            "estimable": False,
            "reason": "No metered model decisions for this purpose, so its AI cost is unknown.",
        }
    treatment = experiment["cohorts"]["treatment"]
    n = treatment["n"]
    low, high = experiment["conservative95Interval"]
    conversions = (max(0.0, low) * n, max(0.0, high) * n)
    ai_cost = cost_per_decision * n
    margin = treatment["contributionMarginByCurrency"].get(currency, 0.0)
    per_conversion = margin / treatment["conversions"] if treatment["conversions"] else 0.0
    gained = (conversions[0] * per_conversion, conversions[1] * per_conversion)
    return {
        **base,
        "estimable": True,
        "treatedCustomers": n,
        "absoluteLift": experiment["absoluteLift"],
        "liftInterval95": [low, high],
        "incrementalConversions": [round(c, 1) for c in conversions],
        "aiCostOfTreatment": round(ai_cost, 6),
        "aiCostBasis": "Treated customers x mean metered AI cost per decision for this purpose.",
        # Best case divides by the most conversions; if the interval includes zero, the worst
        # case is unbounded.
        "costPerIncrementalConversion": [
            round(ai_cost / conversions[1], 6) if conversions[1] else None,
            round(ai_cost / conversions[0], 6) if conversions[0] else None,
        ],
        "marginPerConversion": round(per_conversion, 2),
        "incrementalMargin": [round(g, 2) for g in gained],
        "roi": [
            round((gained[0] - ai_cost) / ai_cost, 2) if ai_cost else None,
            round((gained[1] - ai_cost) / ai_cost, 2) if ai_cost else None,
        ],
        "liftDistinguishableFromZero": low > 0,
    }


def value(core: EnterpriseService, identity: Principal) -> dict[str, Any]:
    with unit(core.db, identity.tenant) as session:
        config = core.config(session, identity.tenant, identity.region)
        purposes = set(identity.purposes)
        usage = [
            u
            for u in session.scalars(
                select(ModelUsage).where(ModelUsage.tenant == identity.tenant).limit(500000)
            )
            if u.purpose in purposes
        ]
        decisions = dict(
            session.execute(
                select(Workflow.purpose, func.count())
                .where(Workflow.tenant == identity.tenant, Workflow.decision.is_not(None))
                .group_by(Workflow.purpose)
            ).all()
        )
        executed = dict(
            session.execute(
                select(Action.domain, func.count())
                .join(
                    Workflow, (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow)
                )
                .where(Action.tenant == identity.tenant, Action.state == "ACCEPTED")
                .where(Workflow.purpose.in_(purposes))
                .group_by(Action.domain)
            ).all()
        )
        approved = (
            session.scalar(
                select(func.count())
                .select_from(Action)
                .join(
                    Workflow, (Workflow.tenant == Action.tenant) & (Workflow.id == Action.workflow)
                )
                .where(
                    Action.tenant == identity.tenant,
                    Action.state == "ACCEPTED",
                    Action.approver.is_not(None),
                    Workflow.purpose.in_(purposes),
                )
            )
            or 0
        )
        session.expunge_all()
    currency = config.humanHandlingCurrency
    decided = sum(n for p, n in decisions.items() if p in purposes)
    priced = [u for u in usage if u.currency == currency]
    ai_micros = sum(u.cost_micros or 0 for u in priced)
    ai_cost = ai_micros / 1_000_000
    by_profile: dict[str, list[ModelUsage]] = defaultdict(list)
    for u in usage:
        by_profile[u.profile].append(u)
    models = []
    for profile_id, rows in sorted(by_profile.items()):
        profile = core.models.profiles.get(profile_id)
        cost = sum(r.cost_micros or 0 for r in rows)
        models.append(
            {
                "profileId": profile_id,
                "label": profile.label if profile else profile_id,
                "simulated": bool(profile and profile.provider == "simulated"),
                "calls": len(rows),
                "uses": sorted({r.use for r in rows}),
                "inputTokens": sum(r.input_tokens for r in rows),
                "outputTokens": sum(r.output_tokens for r in rows),
                "estimatedTokenShare": round(
                    sum(r.token_source == ESTIMATED for r in rows) / len(rows), 3
                ),
                "meanLatencyMs": round(sum(r.latency_ms for r in rows) / len(rows), 1),
                "fallbacks": sum(r.fallback for r in rows),
                "unpricedCalls": sum(r.cost_micros is None for r in rows),
                "cost": _money(cost),
                "currency": rows[0].currency,
            }
        )
    # Mean AI cost per metered decision, per purpose, for the incremental estimates.
    per_purpose: dict[str, list[ModelUsage]] = defaultdict(list)
    for u in priced:
        per_purpose[u.purpose].append(u)
    cost_per_decision = {
        purpose: (sum(r.cost_micros or 0 for r in rows) / 1_000_000)
        / len({r.workflow for r in rows})
        for purpose, rows in per_purpose.items()
    }
    measured = report(core, identity)
    journeys = [
        e
        for e in measured["experiments"]
        if e["experimentType"] == "journey" and e["purpose"] != "service_recovery"
    ]
    attributed = sum(e["cohorts"]["treatment"]["conversions"] for e in journeys)
    actions = sum(executed.values())
    manual = {
        domain: {
            "actions": count,
            "unitCost": float(config.humanHandlingCost.get(cast(Domain, domain), Decimal(0))),
            "cost": float(config.humanHandlingCost.get(cast(Domain, domain), Decimal(0)) * count),
        }
        for domain, count in sorted(executed.items())
    }
    simulated = any(m["simulated"] for m in models)
    return {
        "currency": currency,
        "pricing": {
            "simulated": simulated,
            "note": SYNTHETIC_PRICE
            if simulated
            else "Prices are the operator-declared list prices of each model profile.",
            "tokenNote": "Estimated tokens are characters / 4 where the provider reports none.",
        },
        "totals": {
            "decisions": decided,
            "meteredModelCalls": len(usage),
            "executedActions": actions,
            "approvedActions": approved,
            "attributedConversions": attributed,
            "aiCost": round(ai_cost, 6),
        },
        "unitCosts": {
            "perDecision": _ratio(ai_cost, decided),
            "perExecutedAction": _ratio(ai_cost, actions),
            "perApprovedAction": _ratio(ai_cost, approved),
            "perAttributedConversion": _ratio(ai_cost, attributed),
            "attributedNote": ATTRIBUTED,
        },
        "models": models,
        "incremental": [
            incremental(e, cost_per_decision.get(e["purpose"]), currency) for e in journeys
        ],
        "humanBaseline": {
            "byDomain": manual,
            "manualCost": round(sum(m["cost"] for m in manual.values()), 2),
            "aiCost": round(ai_cost, 6),
            "note": "Manual handling cost per action is a tenant-set assumption (synthetic in "
            "the demo). It compares handling cost only: people still approve, own and review "
            "this work, and outcomes are not assumed to be equal.",
        },
        "trust": {
            "experiments": [
                {
                    "experimentId": e["experimentId"],
                    "purpose": e["purpose"],
                    "evidenceLevel": e["evidenceLevel"],
                    **e["trust"],
                }
                for e in journeys
            ],
            "harmSignals": sum(e["trust"]["harmSignal"] for e in journeys),
            "note": "Escalation requests, complaints and opt-outs within 72 hours of assignment, "
            "by arm. A harm signal means treatment is worse than control beyond the interval; "
            "efficiency never offsets it.",
        },
        "dataClassification": measured["dataClassification"],
        "disclaimer": "Costs are metered from model calls. Value is shown only from randomized "
        "holdouts and only as a range. Synthetic data is not realized business performance.",
    }
