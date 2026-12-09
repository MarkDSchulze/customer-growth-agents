"""Agent identity and least privilege (ADR-019).

Every domain agent and every model has an identity: an owner, the tools it may call, the
purposes it may act for, the data classes it may read, the regions it may run in, an approval
limit and a kill switch. The scope is defined here, in code, and changed only by review. A
tenant may narrow it (`TenantConfig.agentOverrides`) but never widen it.

Enforcement is deterministic and happens in two places: when candidates are planned
(`planning.build`) and again just before execution (`EnterpriseService._denied`). Models get no
tools at all, and only the minimized facts for their data classes.
"""

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any, cast

from growth.engine import DomainError
from growth.enterprise.contracts import (
    DOMAIN_TOOLS,
    AgentIdentity,
    AgentOverride,
    DataClass,
    Domain,
    Purpose,
    Region,
    TenantConfig,
)

REGISTRY_VERSION = "agents-v1"
ALL_REGIONS: list[Region] = ["us-east-1", "eu-west-1", "ap-southeast-2"]

# The data class of each minimized fact that may cross the model boundary.
FACT_CLASSES: dict[str, DataClass] = {
    "emailConsent": "consent",
    "advertisingConsent": "consent",
    "severeCase": "service",
    "serviceRecovered": "service",
    "ordered": "order",
    "availableProducts": "commercial",
    "leadFit": "behavioral",
    "engagement": "behavioral",
}

DOMAIN_AGENTS: dict[str, AgentIdentity] = {
    agent.domain or "": agent
    for agent in (
        AgentIdentity(
            agentId="marketing-agent",
            kind="domain_agent",
            domain="Marketing",
            label="Marketing agent",
            owner="Marketing operations",
            tools=list(DOMAIN_TOOLS["Marketing"]),
            purposes=[
                "cart_recovery",
                "lead_qualification",
                "audience_activation",
                "commerce_personalization",
                "service_recovery",
            ],
            dataClasses=["consent", "service", "behavioral", "contact"],
            regions=list(ALL_REGIONS),
            approvalLimit=Decimal(0),
            version=REGISTRY_VERSION,
        ),
        AgentIdentity(
            agentId="sales-agent",
            kind="domain_agent",
            domain="Sales",
            label="Sales agent",
            owner="Sales operations",
            tools=list(DOMAIN_TOOLS["Sales"]),
            purposes=["lead_qualification", "commerce_personalization", "agent_commerce"],
            dataClasses=["service", "behavioral", "contact"],
            regions=list(ALL_REGIONS),
            approvalLimit=Decimal(0),
            version=REGISTRY_VERSION,
        ),
        AgentIdentity(
            agentId="commerce-agent",
            kind="domain_agent",
            domain="Commerce",
            label="Commerce agent",
            owner="Digital commerce",
            tools=list(DOMAIN_TOOLS["Commerce"]),
            purposes=["cart_recovery", "commerce_personalization", "agent_commerce"],
            dataClasses=["service", "order", "commercial"],
            regions=list(ALL_REGIONS),
            approvalLimit=Decimal("5000"),
            version=REGISTRY_VERSION,
        ),
        AgentIdentity(
            agentId="service-agent",
            kind="domain_agent",
            domain="Service",
            label="Service agent",
            owner="Customer service",
            tools=list(DOMAIN_TOOLS["Service"]),
            purposes=["service_recovery", "commerce_personalization", "agent_commerce"],
            dataClasses=["service", "order", "contact"],
            regions=list(ALL_REGIONS),
            approvalLimit=Decimal(0),
            version=REGISTRY_VERSION,
        ),
    )
}
AGENT_IDS = {agent.agentId: agent for agent in DOMAIN_AGENTS.values()}
# Models read minimized facts only: never contact data, and they call no tools.
MODEL_DATA_CLASSES: list[DataClass] = ["consent", "service", "order", "commercial", "behavioral"]
ALL_PURPOSES: list[Purpose] = [
    "cart_recovery",
    "lead_qualification",
    "audience_activation",
    "commerce_personalization",
    "service_recovery",
    "agent_commerce",
]


def model_id(profile_id: str) -> str:
    return f"model:{profile_id}"


def model_identity(profile_id: str, label: str = "", region: str = "") -> AgentIdentity:
    return AgentIdentity(
        agentId=model_id(profile_id),
        kind="model",
        label=(label or profile_id)[:80],
        owner="Platform AI governance",
        tools=[],
        purposes=list(ALL_PURPOSES),
        dataClasses=list(MODEL_DATA_CLASSES),
        regions=[region] if region in ALL_REGIONS else list(ALL_REGIONS),
        approvalLimit=Decimal(0),
        version=REGISTRY_VERSION,
    )


def _narrow[T](base: list[T], override: list[T] | None) -> list[T]:
    return base if override is None else [item for item in base if item in override]


def effective(base: AgentIdentity, override: AgentOverride | None) -> AgentIdentity:
    """The code-defined identity narrowed by a tenant override. Never wider than the base."""
    if override is None:
        return base
    return base.model_copy(
        update={
            "enabled": base.enabled and override.enabled is not False,
            "approvalLimit": min(base.approvalLimit, override.approvalLimit)
            if override.approvalLimit is not None
            else base.approvalLimit,
            "tools": _narrow(base.tools, override.tools),
            "purposes": _narrow(base.purposes, override.purposes),
            "dataClasses": _narrow(base.dataClasses, override.dataClasses),
            "regions": _narrow(base.regions, override.regions),
        }
    )


def domain_agent(tenant: TenantConfig, domain: str) -> AgentIdentity:
    base = DOMAIN_AGENTS[domain]
    return effective(base, tenant.agentOverrides.get(base.agentId))


def model_agent(tenant: TenantConfig, profile_id: str) -> AgentIdentity:
    return effective(model_identity(profile_id), tenant.agentOverrides.get(model_id(profile_id)))


def refusals(agent: AgentIdentity, tool: str, purpose: str, region: str) -> list[str]:
    """Reason codes for a call outside this agent's effective scope; empty when in scope."""
    denied = []
    if not agent.enabled:
        denied.append("AGENT_DISABLED")
    if tool not in agent.tools:
        denied.append("AGENT_TOOL_OUT_OF_SCOPE")
    if purpose not in agent.purposes:
        denied.append("AGENT_PURPOSE_OUT_OF_SCOPE")
    if region not in agent.regions:
        denied.append("AGENT_REGION_DENIED")
    return denied


def minimize(facts: Mapping[str, Any], *agents: AgentIdentity) -> dict[str, Any]:
    """Only facts whose data class every listed identity may read cross the boundary."""
    return {
        name: value
        for name, value in facts.items()
        if all(FACT_CLASSES.get(name) in agent.dataClasses for agent in agents)
    }


def check_override(base: AgentIdentity, override: AgentOverride) -> None:
    """Refuse any override that would grant more than the code-defined scope."""
    wider = (
        (override.enabled is True and not base.enabled)
        or (override.approvalLimit is not None and override.approvalLimit > base.approvalLimit)
        or any(
            not set(cast(Iterable[str], requested)) <= set(cast(Iterable[str], allowed))
            for requested, allowed in (
                (override.tools, base.tools),
                (override.purposes, base.purposes),
                (override.dataClasses, base.dataClasses),
                (override.regions, base.regions),
            )
            if requested is not None
        )
    )
    if wider:
        raise DomainError("AGENT_SCOPE_WIDENING_DENIED", 422)


def base_identity(agent_id: str, model_profiles: Mapping[str, Any]) -> AgentIdentity:
    if agent_id in AGENT_IDS:
        return AGENT_IDS[agent_id]
    profile_id = agent_id.removeprefix("model:")
    if agent_id.startswith("model:") and profile_id in model_profiles:
        profile = model_profiles[profile_id]
        return model_identity(profile_id, profile.label, profile.region)
    raise DomainError("AGENT_NOT_FOUND", 404)


def registry(tenant: TenantConfig, model_profiles: Mapping[str, Any]) -> list[AgentIdentity]:
    """Every identity with this tenant's overrides applied: domain agents, then models."""
    bases = list(DOMAIN_AGENTS.values()) + [
        model_identity(pid, profile.label, profile.region)
        for pid, profile in model_profiles.items()
    ]
    return [effective(base, tenant.agentOverrides.get(base.agentId)) for base in bases]


def actor(domain: Domain | str) -> str:
    """The audit actor for actions a domain agent takes."""
    agent = DOMAIN_AGENTS.get(domain)
    return agent.agentId if agent else "enterprise-worker"
