"""Context engineering (ADR-020): typed, minimized context bundles with provenance.

Each domain decides with a bundle: only the facts its agent and the reasoning model may read
(ADR-019), each tied to a glossary term, its source system, its age and its consent basis.
A source a domain depends on that is stale or missing fails closed.
"""

from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any, cast

import yaml

from growth.db import now
from growth.enterprise import agents_registry as registry
from growth.enterprise.contracts import (
    AgentIdentity,
    ContextBundle,
    ContextField,
    ContextSource,
    CustomerContext,
    Domain,
    SourceStamp,
)
from growth.enterprise.storage import aware, digest

GLOSSARY_PATH = Path(__file__).resolve().parents[3] / "contracts" / "glossary.yaml"

# Sources each domain depends on to act. Missing or stale, its actions are suppressed.
REQUIRED: dict[str, tuple[ContextSource, ...]] = {
    "Marketing": ("consent", "service"),
    "Sales": ("crm", "service"),
    "Commerce": ("service", "order", "catalog"),
    "Service": ("service",),
}


@cache
def glossary() -> dict[str, Any]:
    with GLOSSARY_PATH.open() as handle:
        return cast(dict[str, Any], yaml.safe_load(handle))


def field_terms() -> dict[str, tuple[str, dict[str, Any]]]:
    return {
        term["field"]: (key, term) for key, term in glossary()["terms"].items() if "field" in term
    }


def provenance(context: CustomerContext) -> dict[ContextSource, SourceStamp]:
    """Per-source stamps. Contexts without provenance count as one source at observedAt."""
    if context.provenance is not None:
        return dict(context.provenance)
    sources = glossary()["sources"]
    return {
        cast(ContextSource, name): SourceStamp(
            system="context-resolver",
            observedAt=context.observedAt,
            consentBasis=source["consentBasis"],
        )
        for name, source in sources.items()
    }


def refusals(context: CustomerContext, domain: str, at: datetime | None = None) -> list[str]:
    """Fail closed when a source this domain depends on is missing or past its freshness."""
    at = at or now()
    stamps = provenance(context)
    sources = glossary()["sources"]
    denied: list[str] = []
    for source in REQUIRED.get(domain, ()):
        stamp = stamps.get(source)
        if stamp is None:
            denied.append("CONTEXT_FIELD_MISSING")
        elif (at - aware(stamp.observedAt)).total_seconds() > sources[source]["freshnessSeconds"]:
            denied.append("CONTEXT_SOURCE_STALE")
    return list(dict.fromkeys(denied))


def bundle(
    context: CustomerContext,
    domain: Domain,
    facts: dict[str, bool | int],
    *identities: AgentIdentity,
    at: datetime | None = None,
) -> ContextBundle:
    """The minimized, typed facts one domain may decide with, with provenance and a hash."""
    at = at or now()
    terms = field_terms()
    stamps = provenance(context)
    sources = glossary()["sources"]
    fields = []
    for name, value in registry.minimize(facts, *identities).items():
        key, term = terms[name]
        source = cast(ContextSource, term["source"])
        stamp = stamps.get(source)
        if stamp is None:
            continue
        fields.append(
            ContextField(
                name=name,
                value=value,
                term=key,
                dataClass=term["dataClass"],
                source=source,
                system=stamp.system,
                ageSeconds=max(0, int((at - aware(stamp.observedAt)).total_seconds())),
                freshnessSeconds=sources[source]["freshnessSeconds"],
                consentBasis=stamp.consentBasis,
            )
        )
    used = sorted({f.source for f in fields})
    denied = refusals(context, domain, at)
    body = {
        "domain": domain,
        "glossaryVersion": glossary()["version"],
        "fields": [f.model_dump(mode="json", exclude={"ageSeconds"}) for f in fields],
        "refusals": denied,
    }
    return ContextBundle(
        domain=domain,
        glossaryVersion=glossary()["version"],
        fields=fields,
        sources=used,
        refusals=denied,
        hash=digest(body),
    )
