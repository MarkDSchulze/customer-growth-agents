"""Business explanations for governed decisions.

Explanations are derived deterministically from recorded workflow state, reason codes and
assessment findings. They describe what the policy gateway already decided; they never
grant, change or infer authority, and they contain no customer PII beyond the opaque
customer reference that the caller is already authorized to read.
"""

from typing import Any, TypedDict


class SignalInfo(TypedDict):
    title: str
    stage: str
    origin: str
    opportunity: str
    outcome: str


SIGNALS: dict[str, SignalInfo] = {
    "cart_abandoned": {
        "title": "Abandoned cart",
        "stage": "Purchase and conversion",
        "origin": "Commerce",
        "opportunity": "A known customer left eligible items in a cart without ordering.",
        "outcome": "Cart recovery: order placed within the observation window.",
    },
    "lead_submitted": {
        "title": "Lead submitted",
        "stage": "Consideration and engagement",
        "origin": "Marketing",
        "opportunity": "A prospect asked to be contacted; fit and engagement may justify "
        "seller follow-up and nurture.",
        "outcome": "Lead conversion recorded by the CRM system of record.",
    },
    "audience_requested": {
        "title": "Audience activation request",
        "stage": "Awareness and acquisition",
        "origin": "Marketing",
        "opportunity": "A customer may be added to an approved paid-media audience.",
        "outcome": "Qualified acquisition or conversion from the audience.",
    },
    "product_interest": {
        "title": "Product interest",
        "stage": "Consideration and engagement",
        "origin": "Commerce",
        "opportunity": "Repeated product interest suggests purchase intent and, for strong "
        "fit, a seller conversation.",
        "outcome": "Order placed or qualified opportunity within the observation window.",
    },
    "service_risk": {
        "title": "Service risk",
        "stage": "Service and experience management",
        "origin": "Service",
        "opportunity": "A service issue threatens the relationship; recovery outranks promotion.",
        "outcome": "Case resolved and customer retained.",
    },
    "order_fulfilled": {
        "title": "Order fulfillment update",
        "stage": "Fulfillment and onboarding",
        "origin": "Commerce",
        "opportunity": "A purchased order reached fulfillment; onboarding can begin, or a delay "
        "calls for proactive service instead of promotion.",
        "outcome": "Repeat purchase after a successful first experience.",
    },
    "case_resolved": {
        "title": "Case resolved",
        "stage": "Retention, loyalty and expansion",
        "origin": "Service",
        "opportunity": "A resolved case allows re-evaluation of follow-up and retention "
        "engagement.",
        "outcome": "Retention or repeat purchase after recovery.",
    },
    "human_contact_requested": {
        "title": "Customer asked for a person",
        "stage": "Service and experience management",
        "origin": "Service",
        "opportunity": "The customer asked to reach a person instead of automated contact; "
        "the service team takes over and automated marketing pauses for 72 hours.",
        "outcome": "The customer is contacted by a person.",
    },
    "agent_purchase_request": {
        "title": "Agent purchase request",
        "stage": "Purchase and conversion",
        "origin": "Commerce",
        "opportunity": "The customer's own AI agent asked to buy or quote within a verified "
        "mandate; Growth OS answers with governed facts, a sealed quote and checkout.",
        "outcome": "Agent checkout completed (order placed through the agent channel).",
    },
}

TOOLS: dict[str, str] = {
    "trigger_approved_journey": "Enroll the customer in an approved lifecycle journey",
    "create_seller_task": "Create an internal seller follow-up task",
    "activate_approved_audience": "Add the customer to an approved advertising audience",
    "publish_product_recommendation": "Publish an eligible product recommendation",
    "create_service_recovery_task": "Create an internal service recovery task",
    "issue_agent_quote": "Issue a governed quote to the customer's AI agent",
    "create_agent_checkout": "Create the agent checkout with a delegated payment token",
}

# code -> (category, plain-language explanation)
REASONS: dict[str, tuple[str, str]] = {
    "ELIGIBLE": ("eligible", "All deterministic eligibility and policy checks passed."),
    "SOURCE_UNAVAILABLE": (
        "data",
        "An authoritative source system was unavailable, so eligibility is unknown and the "
        "action fails closed.",
    ),
    "IDENTITY_UNKNOWN": ("identity", "The customer identity could not be verified."),
    "IDENTITY_CHANGED": (
        "identity",
        "The customer identity changed after the plan was made; the plan is no longer valid.",
    ),
    "PURPOSE_DENIED": (
        "privacy",
        "The customer's data is not authorized for this business purpose.",
    ),
    "CONTEXT_STALE": (
        "data",
        "Customer context is older than five minutes; stale data cannot authorize an action.",
    ),
    "CONSENT_DENIED": ("consent", "The customer has not consented to email contact."),
    "ADVERTISING_CONSENT_DENIED": (
        "consent",
        "The customer has not given dedicated advertising consent.",
    ),
    "HUMAN_CONTACT_REQUESTED": (
        "trust",
        "The customer asked to reach a person in the last 72 hours, so automated marketing "
        "contact is paused while the service team follows up.",
    ),
    "CUSTOMER_REQUESTED_PERSON": (
        "trust",
        "The customer asked to reach a person; a service handoff task routes them to the team.",
    ),
    "MESSAGE_DISCLOSURE_MISSING": (
        "trust",
        "The message did not carry the approved AI-involvement disclosure, so it was not sent.",
    ),
    "OPEN_CRITICAL_CASE": (
        "service",
        "An unresolved critical service case suppresses promotional activity; service "
        "recovery takes priority.",
    ),
    "ORDER_COMPLETED": (
        "commerce",
        "The customer already ordered, so recovery or promotion is unnecessary.",
    ),
    "NO_ELIGIBLE_PRODUCT": (
        "commerce",
        "No product is in stock, entitled and at a current price, so none can be recommended.",
    ),
    "LEAD_UNQUALIFIED": (
        "sales",
        "Lead score is below the qualification threshold of 60; nurture instead of seller time.",
    ),
    "SELLER_TASK_EXISTS": (
        "sales",
        "A seller task already exists; a duplicate would waste seller time.",
    ),
    "RECOVERY_UNVERIFIED": (
        "service",
        "Service recovery is not confirmed by the service system, so retention contact waits.",
    ),
    "SERVICE_CONTEXT_UNVERIFIED": (
        "service",
        "The service system did not confirm a case requiring recovery work.",
    ),
    "FULFILLMENT_DELAYED": (
        "commerce",
        "The order system reports a fulfillment delay; promotion waits and Service reaches out "
        "proactively.",
    ),
    "NO_FULFILLMENT_ISSUE": (
        "service",
        "The order system reports no fulfillment problem, so no recovery task is needed.",
    ),
    "DOMAIN_DENIED": ("governance", "This business domain is not enabled for the tenant."),
    "DOMAIN_OR_PURPOSE_DENIED": (
        "governance",
        "The domain or purpose was disabled by tenant policy before execution.",
    ),
    "TOOL_DENIED": ("governance", "The requested tool is not authorized for this domain."),
    "KILL_SWITCH": ("governance", "A tenant or global kill switch paused execution."),
    "CONTEXT_SOURCE_STALE": (
        "governance",
        "A source this domain depends on is older than its freshness window, so it fails closed.",
    ),
    "CONTEXT_FIELD_MISSING": (
        "governance",
        "A source this domain depends on is missing from the customer context, so it fails closed.",
    ),
    "AGENT_DISABLED": ("governance", "This domain agent is switched off for the tenant."),
    "AGENT_TOOL_OUT_OF_SCOPE": (
        "governance",
        "The tool is outside this agent's registered scope, so the agent may not call it.",
    ),
    "AGENT_PURPOSE_OUT_OF_SCOPE": (
        "governance",
        "This agent is not registered to act for this purpose.",
    ),
    "AGENT_REGION_DENIED": ("governance", "This agent is not allowed to run in this region."),
    "AGENT_APPROVAL_LIMIT": (
        "approval",
        "The order value is above this agent's approval limit, so a person must approve it.",
    ),
    "POLICY_CHANGED": (
        "governance",
        "The tenant policy version changed after planning; the old plan cannot execute.",
    ),
    "WORKFLOW_NOT_EXECUTABLE": (
        "governance",
        "The workflow was cancelled, expired or suppressed before execution.",
    ),
    "CANDIDATE_CHANGED": (
        "governance",
        "Re-evaluation with current context no longer produces this action.",
    ),
    "APPROVAL_REQUIRED": (
        "approval",
        "Human approval is required for this domain and was missing or expired.",
    ),
    "APPROVAL_EXPIRED": ("approval", "The approval window elapsed before a decision."),
    "FREQUENCY_CAP": (
        "consent",
        "The customer was already contacted within the tenant's contact-frequency window.",
    ),
    "ACTION_QUOTA": ("governance", "The tenant hourly action quota was reached; retry later."),
    "OBSERVE_ONLY": (
        "execution",
        "Simulation is disabled for this tenant, so the action was recorded but not executed.",
    ),
    "ATTEMPTS_EXHAUSTED": ("execution", "Bounded retries were exhausted; operator review."),
    "VENDOR_UNAVAILABLE": ("execution", "The execution adapter was temporarily unavailable."),
    "VENDOR_REJECTED": ("execution", "The execution adapter permanently rejected the action."),
    "CONNECTOR_REJECTED": ("execution", "The connector rejected the status request."),
    "ACK_TIMEOUT": (
        "execution",
        "The adapter did not acknowledge in time; the outcome is reconciled against the "
        "authoritative receipt before any retry.",
    ),
    "AGENT_COMMERCE_DISABLED": ("agent", "Agent commerce is not enabled for this tenant."),
    "AGENT_PLATFORM_NOT_ALLOWED": (
        "agent",
        "The agent's platform is not on this tenant's allow-list.",
    ),
    "AGENT_UNKNOWN": ("agent", "The agent is not in this tenant's agent registry."),
    "AGENT_UNVERIFIED": ("agent", "The agent could not prove who it is or who it acts for."),
    "MANDATE_REVOKED": ("agent", "The customer revoked the agent's mandate."),
    "MANDATE_EXPIRED": ("agent", "The agent's mandate has expired."),
    "MANDATE_SCOPE_INSUFFICIENT": (
        "agent",
        "The mandate does not allow this step (for example, quote-only cannot buy).",
    ),
    "MANDATE_AMOUNT_EXCEEDED": ("agent", "The order is above the mandate's spending limit."),
    "MANDATE_PRINCIPAL_MISMATCH": (
        "agent",
        "The person the agent claims to act for does not match a verified customer.",
    ),
    "MANDATE_MERCHANT_NOT_ALLOWED": ("agent", "The mandate does not allow buying from us."),
    "AGENT_REQUEST_MISSING": ("agent", "The agent's request record could not be found."),
    "PRODUCT_UNKNOWN": ("commerce", "A requested product is not in the catalog."),
    "OUT_OF_STOCK": ("commerce", "Not enough stock to fulfil the requested quantity."),
    "NOT_ENTITLED": ("commerce", "The customer is not entitled to buy this product."),
    "DELIVERY_INFEASIBLE": (
        "commerce",
        "The delivery promise from the order system cannot meet the requested date.",
    ),
    "QUOTE_MISSING": ("commerce", "No valid quote exists for this checkout."),
    "QUOTE_EXPIRED": ("commerce", "The quote expired before checkout; a new quote is needed."),
    "QUOTE_PRICE_CHANGED": (
        "commerce",
        "A price changed after the quote was issued; the quote no longer holds.",
    ),
    "QUOTE_ALTERED": ("commerce", "The stored quote no longer matches its seal."),
    "AGENT_PURCHASE_HELD_FOR_SERVICE": (
        "service",
        "Tenant policy holds agent purchases while a critical service case is open.",
    ),
    "STATUS_UNKNOWN": (
        "execution",
        "The adapter could not confirm status; nothing is resent until reconciled.",
    ),
}

FINDINGS: dict[str, str] = {
    "CRITICAL_CASE_OPEN": "Critical service case open",
    "NO_CRITICAL_CASE": "No critical service case",
    "RECOVERY_CONFIRMED": "Service recovery confirmed",
    "ORDER_COMPLETED": "Recent order completed",
    "NO_RECENT_ORDER": "No recent order",
    "ELIGIBLE_PRODUCT_AVAILABLE": "Eligible product in stock at current price",
    "NO_ELIGIBLE_PRODUCT": "No eligible product",
    "PRICE_NOT_CURRENT": "Some prices are not current",
    "PRIORITY_A": "Priority A lead (score 80+)",
    "PRIORITY_B": "Priority B lead (score 60-79)",
    "PRIORITY_C": "Priority C lead (score below 60)",
    "STRATEGIC_ACCOUNT": "Strategic account",
    "SELF_SERVICE_ACCOUNT": "Self-service account",
    "SELLER_TASK_EXISTS": "Seller task already exists",
    "EMAIL_CONSENT_GRANTED": "Email consent granted",
    "CONSENT_DENIED": "No email consent",
    "ENGAGEMENT_HIGH": "High engagement",
    "ENGAGEMENT_LOW": "Low engagement",
    "PROMOTION_SUPPRESSED_BY_SERVICE": "Promotion suppressed by Service",
    "ADVERTISING_CONSENT_GRANTED": "Advertising consent granted",
    "ADVERTISING_CONSENT_DENIED": "No advertising consent",
    "APPROVED_JOURNEY_TEMPLATE": "Approved journey template",
    "IN_STOCK_ENTITLED_CURRENT_PRICE": "In stock, entitled, current price",
    "APPROVED_AUDIENCE_DEFINITION": "Approved audience definition",
    "NO_SPEND_AUTHORITY": "No media spend authority",
    "ROUTE_STRATEGIC_ACCOUNT_TEAM": "Route to strategic account team",
    "ROUTE_INSIDE_SALES": "Route to inside sales",
    "OPEN_OPPORTUNITY": "Open opportunity in CRM (read-only)",
    "RETENTION_RISK": "Retention risk: low engagement after a service issue",
    "ORDER_DELIVERED_ON_TIME": "Order delivered on time",
    "PROACTIVE_RECOVERY": "Proactive recovery before the customer complains",
    "FULFILLMENT_DELAYED": "Order fulfillment delayed (ERP/OMS)",
    "MANDATE_VERIFIED": "Agent mandate verified",
    "PRICE_CURRENT": "Price current",
    "IN_STOCK": "In stock for the requested quantity",
    "DELIVERY_FEASIBLE": "Delivery promise meets the requested date",
    "APPROVED_OFFER_INCLUDED": "Approved offer included (mandate allows offers)",
    "HUMAN_APPROVAL_REQUIRED": "Above the agent checkout threshold: a person approves",
    "LARGE_AGENT_ORDER": "Large agent order for account review",
    "AGENT_PURCHASE_DURING_CASE": "Customer-initiated purchase during an open case; no offer",
}

# Checks the policy gateway re-evaluates immediately before every consequential action.
GATEWAY_CHECKS: list[str] = [
    "Tenant and region scope",
    "Verified identity and identity version",
    "Purpose authorization",
    "Channel consent",
    "Critical service case",
    "Order status",
    "Inventory, entitlement and price freshness",
    "Contact frequency",
    "Human approval where required",
    "Policy version",
    "Tenant and global kill switches",
    "Tool and parameter allow-list",
    "Agent mandate, quote validity and price (agent commerce)",
]

ACTION_STATUS: dict[str, str] = {
    "PLANNED": "Planned; waiting for execution-time recheck",
    "AWAITING_APPROVAL": "Waiting for human approval",
    "EXECUTING": "Executing",
    "RETRY_PENDING": "Retry scheduled after a safe failure",
    "RECONCILING": "Reconciling an ambiguous adapter response",
    "ACCEPTED": "Executed; adapter receipt recorded",
    "SUPPRESSED": "Suppressed by policy",
    "HOLDOUT": "Withheld; customer is in the control group",
    "REJECTED": "Rejected",
    "DRY_RUN": "Recorded only; execution disabled",
    "CANCELLED": "Cancelled",
    "EXPIRED": "Expired",
    "FAILED_REVIEW": "Needs operator review",
}

NEXT_STEP: dict[str, str] = {
    "RECEIVED": "The signal is queued for domain assessment.",
    "PLANNED": "Eligible actions will be rechecked and executed.",
    "EXECUTING": "Actions are executing or awaiting a safe retry.",
    "APPROVAL_PENDING": "An administrator other than the requester must approve or reject "
    "the bound plan.",
    "COMPLETED": "The outcome is observed until an order, conversion or window expiry.",
    "SUPPRESSED": "No customer-facing action. Re-evaluated only when a new signal arrives.",
    "HOLDOUT": "The control group receives no action, which makes incremental lift measurable.",
    "CANCELLED": "No further action.",
    "EXPIRED": "The opportunity window closed without action.",
    "FAILED_REVIEW": "Inspect the trace, confirm the adapter receipt, then replay. Replay "
    "cannot duplicate an accepted action.",
    "DRY_RUN": "Enable simulated execution for the tenant to execute future plans.",
}


def reason(code: str | None) -> dict[str, str]:
    category, text = REASONS.get(code or "", ("other", (code or "").replace("_", " ").lower()))
    return {"code": code or "", "category": category, "explanation": text}


def explain_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """The context one domain decided with, in business terms (ADR-020)."""
    from growth.enterprise.context import glossary

    terms = glossary()["terms"]
    sources = glossary()["sources"]
    return {
        "domain": bundle["domain"],
        "hash": bundle["hash"],
        "glossaryVersion": bundle["glossaryVersion"],
        "blocked": [reason(code) for code in bundle.get("refusals", [])],
        "fields": [
            {
                "name": f["name"],
                "label": terms[f["term"]]["label"],
                "definition": terms[f["term"]]["definition"],
                "value": f["value"],
                "source": sources[f["source"]]["label"],
                "system": f["system"],
                "ageSeconds": f["ageSeconds"],
                "fresh": f["ageSeconds"] <= f["freshnessSeconds"],
                "consentBasis": f["consentBasis"],
                "dataClass": f["dataClass"],
            }
            for f in bundle["fields"]
        ],
    }


def explain(view: dict[str, Any]) -> dict[str, Any]:
    signal = SIGNALS.get(view["signal"])
    decision = view.get("decision") or {}
    candidates = decision.get("candidates", [])
    actions = []
    for action in view["actions"]:
        candidate: dict[str, Any] = next(
            (
                c
                for c in candidates
                if c["tool"] == action["tool"]
                and c.get("parameters") == action.get("parameters", c.get("parameters"))
            ),
            next((c for c in candidates if c["tool"] == action["tool"]), {}),
        )
        planned = candidate.get("reasonCodes", [])
        blocked = [] if action["state"] in {"ACCEPTED", "PLANNED"} else [action["reasonCode"]]
        actions.append(
            {
                "domain": action["domain"],
                "action": TOOLS.get(action["tool"], action["tool"]),
                "status": ACTION_STATUS.get(action["state"], action["state"]),
                "decision": "executed"
                if action["state"] == "ACCEPTED"
                else "suppressed"
                if action["state"] == "SUPPRESSED"
                else "withheld"
                if action["state"] in {"HOLDOUT", "DRY_RUN"}
                else "pending"
                if action["state"] in {"PLANNED", "AWAITING_APPROVAL", "EXECUTING", "RETRY_PENDING"}
                else "review",
                "why": [reason(code) for code in dict.fromkeys(blocked + planned) if code],
                # Positive evidence is shown only when policy did not block the action.
                "rationale": []
                if action["state"] in {"SUPPRESSED", "REJECTED"}
                else [FINDINGS.get(code, code) for code in candidate.get("rationale", [])],
                "evidence": action.get("externalRef"),
                "approvedBy": action.get("approvedBy"),
                "message": candidate.get("message"),
                "quote": candidate.get("quote"),
            }
        )
    assessments = [
        {
            "domain": agent["domain"],
            "role": agent.get("role", "growth"),
            "actsOnSignal": agent.get("actsOnSignal", False),
            "priority": (agent.get("advice") or {}).get("priority"),
            "findings": [FINDINGS.get(f, f) for f in agent.get("findings", [])],
        }
        for agent in decision.get("agents", [])
    ]
    context = [explain_bundle(b) for b in decision.get("contextBundles", [])]
    engaged = sorted({a["domain"] for a in view["actions"]})
    executed = [a for a in actions if a["decision"] == "executed"]
    suppressed = [a for a in actions if a["decision"] == "suppressed"]
    if executed:
        headline = f"{len(executed)} governed action(s) executed"
    elif view["state"] == "APPROVAL_PENDING":
        headline = "Waiting for human approval"
    elif view["state"] == "HOLDOUT":
        headline = "Withheld for measurement (control group)"
    elif suppressed and len(suppressed) == len(actions):
        headline = "Suppressed: " + reason(suppressed[0]["why"][0]["code"])["explanation"]
    else:
        headline = NEXT_STEP.get(view["state"], view["state"])
    return {
        "title": signal["title"] if signal else view["signal"],
        "lifecycleStage": signal["stage"] if signal else "Unclassified",
        "originDomain": signal["origin"] if signal else "Unknown",
        "opportunity": signal["opportunity"] if signal else "",
        "measuredOutcome": signal["outcome"] if signal else "",
        "headline": headline,
        "domainsEngaged": engaged,
        "assessments": assessments,
        "context": context,
        "actions": actions,
        "approvalRequired": any(
            a["state"] == "AWAITING_APPROVAL"
            or a.get("approvedBy")
            or a.get("reasonCode") == "APPROVAL_REQUIRED"
            for a in view["actions"]
        ),
        "gatewayChecks": GATEWAY_CHECKS,
        "nextStep": NEXT_STEP.get(view["state"], ""),
        "authority": "Deterministic policy gateway; models advise only.",
    }
