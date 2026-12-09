"""Deterministic synthetic enterprise for demonstrations: "Summit & Pine" (fictional).

Summit & Pine is an invented outdoor retailer with a direct-to-consumer storefront and a
corporate outfitting (B2B) line. Every person, company, product, campaign and case here is
synthetic. The records play the role of the systems of record (CRM, CDP, commerce, OMS,
service desk and ad platforms); Growth OS reads them through the same context and reporting
contracts that real connectors implement. Nothing here is real customer data or real
business performance.
"""

import random
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

BRAND = "summit-and-pine"
COMPANY = "Summit & Pine (synthetic retailer)"
DEMO_POLICY = "demo-policy-v1"
DEMO_HOLDOUT = 0.3
COHORT_SIZE = 240
COHORT_SEED = 2026


@dataclass(frozen=True)
class ProductRecord:
    sku: str
    name: str
    category: str
    price: Decimal
    stock: int
    margin: Decimal  # contribution margin rate, synthetic

    def view(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "name": self.name,
            "category": self.category,
            "price": str(self.price),
            "stock": self.stock,
            "inStock": self.stock > 0,
            "marginRate": str(self.margin),
        }


CATALOG: list[ProductRecord] = [
    ProductRecord(
        "sku-trail-pack-30", "Trail Pack 30L", "Packs", Decimal("129.00"), 42, Decimal("0.38")
    ),
    ProductRecord(
        "sku-basecamp-tent-4p",
        "Basecamp Tent 4P",
        "Shelter",
        Decimal("549.00"),
        64,
        Decimal("0.31"),
    ),
    ProductRecord(
        "sku-alpine-shell-m",
        "Alpine Shell Jacket (M)",
        "Apparel",
        Decimal("289.00"),
        0,
        Decimal("0.44"),
    ),
    ProductRecord(
        "sku-ridge-runner-9",
        "Ridge Runner Trail Shoe (9)",
        "Footwear",
        Decimal("159.00"),
        23,
        Decimal("0.35"),
    ),
    ProductRecord(
        "sku-down-quilt-20", "Down Quilt 20°F", "Sleep", Decimal("319.00"), 14, Decimal("0.36")
    ),
    ProductRecord(
        "sku-ridgeline-ebike",
        "Ridgeline E-Mountain Bike",
        "Bikes",
        Decimal("3899.00"),
        6,
        Decimal("0.27"),
    ),
    ProductRecord(
        "sku-trek-poles", "Carbon Trek Poles", "Accessories", Decimal("119.00"), 57, Decimal("0.41")
    ),
    ProductRecord(
        "sku-headlamp-400", "Headlamp 400", "Accessories", Decimal("49.00"), 120, Decimal("0.47")
    ),
    ProductRecord(
        "sku-team-softshell",
        "Team Softshell (corporate)",
        "Corporate",
        Decimal("139.00"),
        310,
        Decimal("0.29"),
    ),
]
PRODUCTS = {p.sku: p for p in CATALOG}


@dataclass(frozen=True)
class AccountRecord:
    ref: str
    name: str
    industry: str
    tier: str  # strategic | self_service
    openOpportunity: str | None = None


ACCOUNTS: list[AccountRecord] = [
    AccountRecord(
        "acct-granite-peak",
        "Granite Peak Engineering",
        "Engineering services",
        "strategic",
        "Field team outfitting, 220 seats",
    ),
    AccountRecord(
        "acct-northline",
        "Northline Logistics",
        "Logistics",
        "strategic",
        "Cold-weather uniforms, depot staff",
    ),
    AccountRecord("acct-bluefin", "Bluefin Studio", "Design agency", "self_service"),
]


@dataclass(frozen=True)
class CaseRecord:
    ref: str
    subject: str
    severity: str  # critical | high | normal
    status: str  # open | resolved


@dataclass(frozen=True)
class Story:
    key: str
    title: str
    demonstrates: str
    customer: str
    name: str
    segment: str
    lifecycle: str
    steps: list[dict[str, Any]]
    purposes: tuple[str, ...]
    account: str | None = None
    title_role: str | None = None
    case: CaseRecord | None = None
    cart: tuple[str, ...] = ()
    audience: str | None = None


# Context defaults for a known, consenting, engaged customer; steps override per scenario.
BASE_CONTEXT: dict[str, Any] = {
    "emailConsent": True,
    "advertisingConsent": True,
    "leadFit": 55,
    "engagement": 72,
}


# Order-system delivery promise (days) by category, for agent quotes (ADR-015).
DELIVERY_DAYS = {"Bikes": 4, "Shelter": 3, "Corporate": 10}


def products(*skus: str) -> list[dict[str, Any]]:
    return [
        {
            "productRef": s,
            "name": PRODUCTS[s].name,
            "marginRate": str(PRODUCTS[s].margin),
            "price": str(PRODUCTS[s].price),
            "stockQuantity": PRODUCTS[s].stock,
            "deliveryDays": DELIVERY_DAYS.get(PRODUCTS[s].category, 2),
            "inStock": PRODUCTS[s].stock > 0,
            "entitled": True,
            "priceCurrent": True,
            "currency": "USD",
        }
        for s in skus
    ]


def order(sku: str, qty: int = 1) -> tuple[str, str, str]:
    p = PRODUCTS[sku]
    value = p.price * qty
    return ("order_placed", str(value), str((value * p.margin).quantize(Decimal("0.01"))))


STORIES: list[Story] = [
    Story(
        "A",
        "Service-aware abandoned-cart recovery",
        "Commerce detects an abandoned cart; Service confirms no open case; Commerce confirms "
        "stock and price; Marketing's recovery journey and a product recommendation execute; "
        "the later order is measured.",
        "maya-chen",
        "Maya Chen",
        "Loyal",
        "Purchase and conversion",
        [
            {
                "signal": "cart_abandoned",
                "context": {"products": products("sku-trail-pack-30", "sku-headlamp-400")},
                "after": order("sku-trail-pack-30"),
            }
        ],
        ("cart_recovery",),
        cart=("sku-trail-pack-30", "sku-headlamp-400"),
    ),
    Story(
        "E",
        "Service recovery before promotion, then retention",
        "A critical case creates a recovery task and suppresses a cart promotion for the same "
        "customer. After the service desk confirms resolution, retention is re-evaluated and "
        "approved; a renewal follows.",
        "daniel-okafor",
        "Daniel Okafor",
        "Loyal",
        "Service and experience management",
        [
            {"signal": "service_risk", "context": {"severeCase": True}},
            {
                "signal": "cart_abandoned",
                "context": {"severeCase": True, "products": products("sku-ridgeline-ebike")},
            },
            {
                "signal": "case_resolved",
                "context": {
                    "severeCase": False,
                    "serviceRecovered": True,
                    "products": products("sku-ridgeline-ebike"),
                },
                "after": ("retention_renewed", "3899.00", "1052.73"),
            },
        ],
        ("service_recovery", "cart_recovery"),
        case=CaseRecord("case-20418", "Tent delivered with a broken pole", "critical", "resolved"),
        cart=("sku-ridgeline-ebike",),
    ),
    Story(
        "F",
        "Opted-out customer asks for a person",
        "No email consent: Marketing does not contact the customer, while the on-site product "
        "recommendation remains eligible. She then asks to reach a person: the service team "
        "gets a handoff task and automated marketing pauses for 72 hours.",
        "priya-raman",
        "Priya Raman",
        "Engaged",
        "Purchase and conversion",
        [
            {
                "signal": "cart_abandoned",
                "context": {"emailConsent": False, "products": products("sku-ridge-runner-9")},
                # Decided and executed before she asks for a person, in every execution mode.
                "settle": True,
            },
            {
                "signal": "human_contact_requested",
                "context": {"emailConsent": False, "products": products("sku-ridge-runner-9")},
            },
        ],
        ("cart_recovery",),
        cart=("sku-ridge-runner-9",),
    ),
    Story(
        "G",
        "Completed purchase suppresses recovery",
        "The order system already recorded the purchase, so recovery would only add noise.",
        "lucas-martin",
        "Lucas Martin",
        "New",
        "Purchase and conversion",
        [
            {
                "signal": "cart_abandoned",
                "context": {"products": products("sku-trek-poles")},
                "before": order("sku-trek-poles"),
            }
        ],
        ("cart_recovery",),
        cart=("sku-trek-poles",),
    ),
    Story(
        "H",
        "Interest in an unavailable product",
        "The jacket is out of stock and the visitor is a low-fit lead: Commerce declines to "
        "recommend it and Sales protects seller time.",
        "sofia-rossi",
        "Sofia Rossi",
        "Prospect",
        "Consideration and engagement",
        [
            {
                "signal": "product_interest",
                "context": {
                    "products": products("sku-alpine-shell-m"),
                    "leadFit": 30,
                    "engagement": 40,
                },
            }
        ],
        ("commerce_personalization",),
    ),
    Story(
        "B",
        "High-quality B2B lead to sales conversion",
        "A strategic account's operations lead scores Priority A: a seller task routes to the "
        "strategic account team with context, nurture continues, and the CRM later reports "
        "conversion.",
        "elena-garcia",
        "Elena Garcia",
        "B2B lead",
        "Consideration and engagement",
        [
            {
                "signal": "lead_submitted",
                "context": {
                    "accountTier": "strategic",
                    "leadFit": 92,
                    "engagement": 84,
                    "openOpportunity": True,
                },
                "after": ("lead_converted", None, None),
            }
        ],
        ("lead_qualification",),
        account="acct-granite-peak",
        title_role="Head of Operations",
    ),
    Story(
        "I",
        "Unqualified lead goes to nurture",
        "Score below the qualification threshold: no seller task, nurture journey only.",
        "tom-becker",
        "Tom Becker",
        "B2B lead",
        "Consideration and engagement",
        [{"signal": "lead_submitted", "context": {"leadFit": 35, "engagement": 50}}],
        ("lead_qualification",),
        account="acct-bluefin",
        title_role="Studio Coordinator",
    ),
    Story(
        "D",
        "Product interest to purchase (strategic account)",
        "Repeated interest in the 4-person tent from a strategic account buyer: Commerce "
        "recommends the in-stock tent and Sales gets a qualified task; an order follows.",
        "aisha-khan",
        "Aisha Khan",
        "B2B buyer",
        "Consideration and engagement",
        [
            {
                "signal": "product_interest",
                "context": {
                    "accountTier": "strategic",
                    "leadFit": 81,
                    "engagement": 77,
                    "products": products("sku-basecamp-tent-4p"),
                },
                "after": order("sku-basecamp-tent-4p"),
            }
        ],
        ("commerce_personalization",),
        account="acct-northline",
        title_role="Facilities Buyer",
    ),
    Story(
        "C1",
        "Audience build: eligible member needs approval",
        "Spring Prospecting audience: an eligible member waits for human approval. No spend "
        "authority exists.",
        "noah-williams",
        "Noah Williams",
        "Lapsed",
        "Awareness and acquisition",
        [{"signal": "audience_requested", "context": {}}],
        ("audience_activation",),
        audience="Spring Prospecting",
    ),
    Story(
        "C2",
        "Audience build: member without advertising consent",
        "The same audience request is suppressed for a member without dedicated advertising "
        "consent.",
        "chloe-dubois",
        "Chloe Dubois",
        "Lapsed",
        "Awareness and acquisition",
        [{"signal": "audience_requested", "context": {"advertisingConsent": False}}],
        ("audience_activation",),
        audience="Spring Prospecting",
    ),
    Story(
        "C3",
        "Audience build: member with an open critical case",
        "Paid media activation is suppressed for a member whose critical service case is "
        "still open.",
        "ben-carter",
        "Ben Carter",
        "Loyal",
        "Awareness and acquisition",
        [{"signal": "audience_requested", "context": {"severeCase": True}}],
        ("audience_activation",),
        audience="Spring Prospecting",
        case=CaseRecord("case-20433", "Refund not received after return", "critical", "open"),
    ),
    Story(
        "J1",
        "Fulfillment delayed: proactive service, no promotion",
        "The order system reports a delayed shipment: Service reaches out proactively and the "
        "onboarding promotion waits.",
        "grace-liu",
        "Grace Liu",
        "New",
        "Fulfillment and onboarding",
        [{"signal": "order_fulfilled", "context": {"ordered": True, "fulfillmentDelayed": True}}],
        ("commerce_personalization",),
    ),
    Story(
        "J2",
        "Fulfillment on time: onboarding journey",
        "The order arrived on time: an approved onboarding journey starts.",
        "omar-haddad",
        "Omar Haddad",
        "New",
        "Fulfillment and onboarding",
        [{"signal": "order_fulfilled", "context": {"ordered": True}}],
        ("commerce_personalization",),
    ),
    Story(
        "K",
        "Retention risk after a resolved issue",
        "Engagement dropped after a resolved case: Service flags retention risk and the "
        "retention journey is approved.",
        "hannah-schmidt",
        "Hannah Schmidt",
        "At risk",
        "Retention, loyalty and expansion",
        [{"signal": "case_resolved", "context": {"serviceRecovered": True, "engagement": 28}}],
        ("service_recovery",),
        case=CaseRecord("case-20391", "Sizing exchange took three weeks", "high", "resolved"),
    ),
]


FIRST = [
    "Alex",
    "Jordan",
    "Sam",
    "Taylor",
    "Riley",
    "Morgan",
    "Casey",
    "Jamie",
    "Avery",
    "Quinn",
    "Rowan",
    "Skyler",
    "Reese",
    "Emerson",
    "Finley",
    "Harper",
    "Kai",
    "Logan",
    "Parker",
    "Sage",
]
LAST = [
    "Anders",
    "Bauer",
    "Castillo",
    "Dalton",
    "Ellis",
    "Fischer",
    "Grant",
    "Hughes",
    "Ibarra",
    "Jensen",
    "Keller",
    "Lindqvist",
    "Moreau",
    "Novak",
    "Ortega",
    "Patel",
]
SEGMENTS = ["Loyal", "Engaged", "New", "Lapsed"]


@dataclass
class CohortMember:
    ref: str
    name: str
    segment: str
    context: dict[str, Any]
    cart: list[str]
    propensity: float = field(default=0.0)


def cohort(size: int = COHORT_SIZE) -> list[CohortMember]:
    """Deterministic cart-abandonment cohort for the recovery experiment."""
    rng = random.Random(COHORT_SEED)  # nosec B311 - seeded synthetic data, not security
    members = []
    eligible = [p.sku for p in CATALOG if p.stock > 0 and p.category != "Corporate"]
    for i in range(size):
        segment = SEGMENTS[i % len(SEGMENTS)]
        cart = sorted(rng.sample(eligible, k=2 if rng.random() < 0.35 else 1))
        members.append(
            CohortMember(
                ref=f"cohort-{i:04d}",
                name=f"{FIRST[i % len(FIRST)]} {LAST[(i * 7) % len(LAST)]}",
                segment=segment,
                context={
                    "emailConsent": rng.random() > 0.12,
                    "advertisingConsent": rng.random() > 0.3,
                    "severeCase": rng.random() < 0.04,
                    "engagement": rng.randint(20, 95),
                    "leadFit": rng.randint(20, 70),
                    "products": products(*cart),
                },
                cart=cart,
                propensity={"Loyal": 0.18, "Engaged": 0.15, "New": 0.12, "Lapsed": 0.07}[segment],
            )
        )
    return members


# Synthetic campaign reporting (used by the synthetic reporting connector in development).
CAMPAIGNS: list[dict[str, Any]] = [
    {
        "ref": "cmp-search-brand",
        "name": "Search · Brand",
        "channel": "paid_search",
        "dailySpend": 180,
        "ctr": 0.071,
        "cvr": 0.082,
        "aov": 164,
    },
    {
        "ref": "cmp-search-footwear",
        "name": "Search · Trail footwear",
        "channel": "paid_search",
        "dailySpend": 240,
        "ctr": 0.038,
        "cvr": 0.041,
        "aov": 159,
    },
    {
        "ref": "cmp-social-spring",
        "name": "Social · Spring prospecting",
        "channel": "paid_social",
        "dailySpend": 210,
        "ctr": 0.012,
        "cvr": 0.019,
        "aov": 141,
    },
    {
        "ref": "cmp-display-retarget",
        "name": "Display · Broad retargeting",
        "channel": "display",
        "dailySpend": 160,
        "ctr": 0.004,
        "cvr": 0.006,
        "aov": 118,
    },
]


def _profile(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "emailConsent": bool(context.get("emailConsent")),
        "advertisingConsent": bool(context.get("advertisingConsent")),
        "engagement": int(context.get("engagement", 0)),
        "leadFit": int(context.get("leadFit", 0)),
    }


def assigned_control(tenant: str, customer: str, purpose: str, policy: str, holdout: float) -> bool:
    """Mirror of the service's stable assignment (sha256 over tenant, customer, experiment)."""
    from growth.enterprise.storage import digest

    if purpose in ("service_recovery", "agent_commerce"):
        return False
    experiment = f"{purpose}:{policy}"
    return int(digest([tenant, customer, experiment])[:16], 16) / 2**64 < holdout


def story_ref(story: Story, tenant: str, policy: str, holdout: float) -> str:
    """Deterministic customer reference whose assignment is treatment for the story's purposes,
    so named scenarios always show policy decisions rather than holdout."""
    for attempt in range(200):
        ref = story.customer if attempt == 0 else f"{story.customer}-{attempt}"
        if not any(assigned_control(tenant, ref, p, policy, holdout) for p in story.purposes):
            return ref
    raise RuntimeError("NO_TREATMENT_REFERENCE")


def directory(tenant: str, policy: str, holdout: float, size: int = COHORT_SIZE) -> dict[str, Any]:
    """Synthetic source records for display in the console (development runtime only)."""
    customers = [
        {
            "customerRef": story_ref(s, tenant, policy, holdout),
            "name": s.name,
            "segment": s.segment,
            "lifecycle": s.lifecycle,
            "account": s.account,
            "role": s.title_role,
            "story": s.key,
            "storyTitle": s.title,
            "demonstrates": s.demonstrates,
            "cart": list(s.cart),
            "audience": s.audience,
            "case": s.case.__dict__ if s.case else None,
            **_profile({**BASE_CONTEXT, **s.steps[0].get("context", {})}),
        }
        for s in STORIES
    ] + [
        {
            "customerRef": m.ref,
            "name": m.name,
            "segment": m.segment,
            "lifecycle": "Purchase and conversion",
            "account": None,
            "role": None,
            "story": "cohort",
            "storyTitle": "Cart recovery experiment cohort",
            "demonstrates": "Randomized treatment/control measurement",
            "cart": m.cart,
            "audience": None,
            "case": None,
            **_profile({**BASE_CONTEXT, **m.context}),
        }
        for m in cohort(size)
    ]
    return {
        "company": COMPANY,
        "classification": "synthetic",
        "customers": customers,
        "products": [p.view() for p in CATALOG],
        "accounts": [a.__dict__ for a in ACCOUNTS],
        "cases": [
            {
                "customerRef": story_ref(s, tenant, policy, holdout),
                "name": s.name,
                **s.case.__dict__,
            }
            for s in STORIES
            if s.case
        ],
        "campaigns": CAMPAIGNS,
    }


@dataclass(frozen=True)
class AgentStory:
    """A customer's (or account buyer's) AI agent buying through the agent channel (ADR-015)."""

    key: str
    title: str
    demonstrates: str
    principal_story: str  # the Story whose customer the agent acts for
    agent_id: str
    platform: str
    max_amount: str
    offers_allowed: bool
    verification: str
    sku: str
    quantity: int
    context: dict[str, Any]
    deliver_by_saturday: bool = False


AGENT_IDS = ["agent-everyday-assistant", "agent-personal-shopper", "agent-northline-procurement"]
AGENT_STORIES: list[AgentStory] = [
    AgentStory(
        "AG1",
        "Maya's shopping assistant buys trail shoes for Saturday",
        "Verified mandate, stock and delivery promise check out; checkout executes with a receipt.",
        "A",
        "agent-everyday-assistant",
        "acp",
        "400.00",
        False,
        "verified",
        "sku-ridge-runner-9",
        1,
        {"products": products("sku-ridge-runner-9")},
        deliver_by_saturday=True,
    ),
    AgentStory(
        "AG2",
        "Daniel's agent comes back to buy the e-bike",
        "After his case is resolved, his agent buys; the approved offer applies within the margin "
        "floor because the mandate allows offers.",
        "E",
        "agent-personal-shopper",
        "ucp",
        "5000.00",
        True,
        "verified",
        "sku-ridgeline-ebike",
        1,
        {
            "severeCase": False,
            "serviceRecovered": True,
            "products": products("sku-ridgeline-ebike"),
        },
    ),
    AgentStory(
        "AG3",
        "Northline's procurement agent orders 40 tents",
        "Above the approval threshold: a seller task goes to the account team and checkout waits "
        "for a person; after approval the gateway rechecks and executes.",
        "D",
        "agent-northline-procurement",
        "a2a",
        "30000.00",
        False,
        "verified",
        "sku-basecamp-tent-4p",
        40,
        {
            "accountTier": "strategic",
            "leadFit": 81,
            "engagement": 77,
            "products": products("sku-basecamp-tent-4p"),
        },
    ),
    AgentStory(
        "AG4",
        "An unverified agent is refused",
        "The agent cannot prove who it acts for; the request is refused with a reason code and "
        "nothing executes.",
        "F",
        "agent-everyday-assistant",
        "mcp",
        "400.00",
        False,
        "unverified",
        "sku-ridge-runner-9",
        1,
        {"emailConsent": False, "products": products("sku-ridge-runner-9")},
    ),
]
