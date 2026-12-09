"""Model metering (ADR-018): tokens, latency and cost of every model call.

`MeteredGateway` wraps the gateway a tenant selected. It records one usage entry per call:
tokens the provider reported, or an estimate (characters / 4) labelled as such; latency; and
cost from the profile's declared price. Prompts, facts and outputs are never recorded.
"""

import json
import threading
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from growth.enterprise import agents_registry as registry
from growth.enterprise.model_registry import ModelProfile

CHARS_PER_TOKEN = 4
# How a usage row's token counts were obtained.
REPORTED, ESTIMATED = "reported", "estimated"

# Per-thread usage the provider reported on the last call (set by gateways that read it).
reported = threading.local()


def report_usage(result: object) -> None:
    """Gateways call this with the provider response; OpenAI-style `usage` is read if present."""
    usage = result.get("usage") if isinstance(result, dict) else None
    reported.value = None
    if isinstance(usage, dict):
        prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if isinstance(prompt, int) and isinstance(completion, int) and min(prompt, completion) >= 0:
            reported.value = (prompt, completion)


def estimate(*texts: str) -> int:
    return max(1, sum(len(t) for t in texts) // CHARS_PER_TOKEN)


def price(profile: ModelProfile, tokens_in: int, tokens_out: int) -> int | None:
    """Cost in millionths of the profile's currency, or None when no price is declared."""
    if profile.inputPricePerMTok is None or profile.outputPricePerMTok is None:
        return None
    # Price per million tokens x tokens / 1e6, expressed in micro-units: exactly price x tokens.
    return int(
        profile.inputPricePerMTok * Decimal(tokens_in)
        + profile.outputPricePerMTok * Decimal(tokens_out)
    )


@dataclass(frozen=True)
class Usage:
    agent: str
    profile: str
    use: str
    input_tokens: int
    output_tokens: int
    token_source: str
    latency_ms: int
    cost_micros: int | None
    currency: str
    fallback: bool


class MeteredGateway:
    """Wraps a selected model gateway and records what each call used."""

    def __init__(self, inner: Any, profile: ModelProfile, use: str):
        self.inner, self.profile, self.use = inner, profile, use
        self.records: list[Usage] = []
        if not hasattr(inner, "personalize"):
            self.__dict__["personalize"] = None

    def _record(self, agent: str, prompt: str, output: str, started: float, version: str) -> None:
        got = getattr(reported, "value", None)
        reported.value = None
        if got is not None:
            tokens_in, tokens_out, source = got[0], got[1], REPORTED
        else:
            tokens_in, tokens_out, source = estimate(prompt), estimate(output), ESTIMATED
        self.records.append(
            Usage(
                agent=agent,
                profile=self.profile.id,
                use=self.use,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                token_source=source,
                latency_ms=max(0, int((time.monotonic() - started) * 1000)),
                cost_micros=price(self.profile, tokens_in, tokens_out),
                currency=self.profile.currency,
                fallback="fallback" in version,
            )
        )

    def advise(self, domain: Any, facts: dict[str, bool | int]) -> Any:
        reported.value = None
        started = time.monotonic()
        advice, version = self.inner.advise(domain, facts)
        prompt = json.dumps({"domain": domain, "facts": facts})
        self._record(
            registry.actor(domain), prompt, advice.model_dump_json(), started, str(version)
        )
        return advice, version

    def personalize(self, template_id: str, brief: dict[str, Any]) -> tuple[dict[str, str], str]:
        reported.value = None
        started = time.monotonic()
        try:
            slots, version = self.inner.personalize(template_id, brief)
        except Exception:
            self._record("marketing-agent", json.dumps(brief, default=str), "", started, "fallback")
            raise
        self._record(
            "marketing-agent",
            json.dumps(brief, default=str),
            json.dumps(slots),
            started,
            str(version),
        )
        return slots, version
