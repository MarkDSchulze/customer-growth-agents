"""Model choice per tenant (ADR-013).

The platform operator registers approved model profiles (provider, endpoint, region, declared
capability tier and price) with credentials kept in the secret store. Each tenant then chooses
which approved profile does its reasoning (domain advice) and which writes message copy inside
approved templates. A model never gains authority from being selected: deterministic policy,
consent, approval and the kill switch decide every action, and every model output is
schema-validated and policy-checked, with the deterministic baseline as the fallback.
"""

import json
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr

from growth.contracts import DTO, Ref
from growth.enterprise.planning import DeterministicGateway

BASELINE = "deterministic"
PLATFORM_DEFAULT = "platform-default"
Use = Literal["reasoning", "content"]
USES: tuple[Use, ...] = ("reasoning", "content")


class ModelProfile(DTO):
    """Operator-registered, non-secret description of an approved model."""

    id: Ref
    label: str = Field(min_length=1, max_length=80)
    # "simulated": development-only stand-ins with synthetic prices (ADR-018). They reproduce
    # the deterministic baseline's output so cost and evaluation can be demonstrated.
    provider: Literal["builtin", "openai_compatible", "azure_foundry", "simulated"]
    model: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9._:/-]*$")
    region: str = Field(default="", max_length=32)
    # Declared by the operator from the provider's published information; not measured here.
    tier: Literal["baseline", "efficient", "balanced", "frontier"] = "balanced"
    inputPricePerMTok: Decimal | None = Field(default=None, ge=0)
    outputPricePerMTok: Decimal | None = Field(default=None, ge=0)
    currency: Literal["USD", "EUR", "GBP", "AUD"] = "USD"
    uses: list[Use] = Field(default_factory=lambda: list(USES), min_length=1)
    description: str = Field(default="", max_length=240)


SYNTHETIC_PRICE = "Synthetic price, not a vendor quote."
SIMULATED: tuple[ModelProfile, ...] = (
    ModelProfile(
        id="sim-efficient",
        label="Simulated efficient model",
        provider="simulated",
        model="simulated-efficient",
        tier="efficient",
        inputPricePerMTok=Decimal("0.40"),
        outputPricePerMTok=Decimal("1.60"),
        description="Development only. Baseline behaviour, estimated tokens. " + SYNTHETIC_PRICE,
    ),
    ModelProfile(
        id="sim-frontier",
        label="Simulated frontier model",
        provider="simulated",
        model="simulated-frontier",
        tier="frontier",
        inputPricePerMTok=Decimal("5.00"),
        outputPricePerMTok=Decimal("25.00"),
        description="Development only. Baseline behaviour, estimated tokens. " + SYNTHETIC_PRICE,
    ),
)


class SimulatedGateway(DeterministicGateway):
    """A stand-in model: the baseline's advice and copy under a model's name and price."""

    def __init__(self, profile: ModelProfile):
        self.profile = profile

    def advise(self, domain: Any, facts: dict[str, bool | int]) -> Any:
        advice, _ = super().advise(domain, facts)
        return advice, self.profile.model

    def personalize(self, template_id: str, brief: dict[str, Any]) -> tuple[dict[str, str], str]:
        from growth.enterprise.messaging import TEMPLATES, baseline, baseline_offer

        if template_id not in TEMPLATES:
            raise ValueError("unknown template")
        return {**baseline(template_id, brief), "offer": baseline_offer(brief)}, self.profile.model


class ModelRegistry:
    def __init__(
        self,
        platform_gateway: object,
        profiles_json: str = "[]",
        region: str = "us-east-1",
        simulated: bool = False,
    ):
        self.region = region
        self.platform = platform_gateway
        self._gateways: dict[str, object] = {BASELINE: DeterministicGateway()}
        self._secrets: dict[str, tuple[str, SecretStr]] = {}
        self.profiles: dict[str, ModelProfile] = {
            BASELINE: ModelProfile(
                id=BASELINE,
                label="Growth OS deterministic baseline",
                provider="builtin",
                model="deterministic-v3",
                tier="baseline",
                inputPricePerMTok=Decimal(0),
                outputPricePerMTok=Decimal(0),
                description="Built in. Rule-based advice and context-aware copy.",
            ),
            PLATFORM_DEFAULT: self._platform_profile(platform_gateway),
        }
        self._gateways[PLATFORM_DEFAULT] = platform_gateway
        if simulated:
            for profile in SIMULATED:
                sim = profile.model_copy(update={"region": region})
                self.profiles[sim.id] = sim
                self._gateways[sim.id] = SimulatedGateway(sim)
        for raw in json.loads(profiles_json or "[]"):
            secret = SecretStr(str(raw.pop("apiKey", "")))
            base_url = str(raw.pop("baseUrl", ""))
            profile = ModelProfile.model_validate(raw)
            if profile.id in self.profiles or profile.provider in ("builtin", "simulated"):
                raise ValueError("MODEL_PROFILE_INVALID")
            self._check_region(profile)
            if not secret.get_secret_value() or not urlparse(base_url).hostname:
                raise ValueError("MODEL_PROFILE_CREDENTIALS_REQUIRED")
            self.profiles[profile.id] = profile
            self._secrets[profile.id] = (base_url, secret)

    def _platform_profile(self, gateway: object) -> ModelProfile:
        kind = type(gateway).__name__
        if kind == "OpenAICompatibleGateway":
            return ModelProfile(
                id=PLATFORM_DEFAULT,
                label=f"Platform default ({getattr(gateway, 'model', 'model')})",
                provider="openai_compatible",
                model=str(getattr(gateway, "model", "")),
                region=self.region,
                description="The model configured for this deployment.",
            )
        if kind == "FoundryGateway":
            return ModelProfile(
                id=PLATFORM_DEFAULT,
                label=f"Platform default (Foundry {getattr(gateway, 'deployment', '')})",
                provider="azure_foundry",
                model=str(getattr(gateway, "deployment", "")),
                region=str(getattr(gateway, "azure_region", "")),
                description="The Microsoft Foundry deployment configured for this deployment.",
            )
        return ModelProfile(
            id=PLATFORM_DEFAULT,
            label="Platform default (deterministic baseline)",
            provider="builtin",
            model="deterministic-v3",
            tier="baseline",
            inputPricePerMTok=Decimal(0),
            outputPricePerMTok=Decimal(0),
            description="No model is configured for this deployment, so the baseline is used.",
        )

    def _check_region(self, profile: ModelProfile) -> None:
        # Customer data stays in-region: a profile must be bound to the runtime region.
        if profile.provider == "azure_foundry":
            from growth.enterprise.foundry import REGION_BINDING

            if profile.region not in REGION_BINDING.get(self.region, set()):
                raise ValueError("MODEL_REGION_NOT_BOUND")
        elif profile.region != self.region:
            raise ValueError("MODEL_REGION_NOT_BOUND")

    def register_simulated(self, profile: ModelProfile, gateway: object) -> None:
        """Add a simulated stand-in (evaluation harness only, ADR-017). Never a real provider,
        and never configurable from deployment settings."""
        if profile.provider != "simulated" or profile.id in self.profiles:
            raise ValueError("MODEL_PROFILE_INVALID")
        self.profiles[profile.id] = profile.model_copy(update={"region": self.region})
        self._gateways[profile.id] = gateway

    def allowed(self, profile_id: str, use: Use) -> bool:
        profile = self.profiles.get(profile_id)
        return bool(profile and use in profile.uses)

    def gateway(self, profile_id: str) -> object:
        """The gateway for a selected profile; the baseline if it is unknown or unavailable."""
        if profile_id in self._gateways:
            return self._gateways[profile_id]
        profile = self.profiles.get(profile_id)
        if not profile or profile_id not in self._secrets:
            return self._gateways[BASELINE]
        base_url, secret = self._secrets[profile_id]
        host = urlparse(base_url).hostname or ""
        gateway: object
        if profile.provider == "openai_compatible":
            from growth.enterprise.model_gateway import OpenAICompatibleGateway

            gateway = OpenAICompatibleGateway(base_url, profile.model, secret, [host])
        else:
            from growth.enterprise.foundry import FoundryGateway

            gateway = FoundryGateway(
                endpoint=base_url,
                deployment=profile.model,
                azure_region=profile.region,
                runtime_region=self.region,
                auth="api_key",
                approved_hosts=[host],
                api_key=secret,
            )
        self._gateways[profile_id] = gateway
        return gateway

    def providers(self) -> set[str]:
        return {
            p.provider for p in self.profiles.values() if p.provider not in ("builtin", "simulated")
        }

    def catalog(self) -> list[dict[str, Any]]:
        """Public profile metadata. Endpoints and credentials are never returned."""
        return [p.model_dump(mode="json") for p in self.profiles.values()]
