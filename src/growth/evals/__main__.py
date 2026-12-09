"""`python -m growth.evals` (or `make eval`): run every scenario, write the scorecard, gate.

--models simulated   the built-in baseline and the simulated catalog profiles (default, CI)
--models live        profiles configured in GROWTH_MODEL_PROFILES; calls real providers and
                     is never run in CI
--update-baseline    record this scorecard as the new baseline (a reviewed change)
"""

import argparse
import json
import sys
from typing import Any

from growth.enterprise.model_registry import BASELINE as BUILTIN
from growth.enterprise.model_registry import SIMULATED
from growth.evals import scorecard
from growth.evals.harness import Run, execute, load


def catalog(mode: str) -> list[tuple[str, str]]:
    if mode == "simulated":
        return [(BUILTIN, "Deterministic baseline")] + [(p.id, p.label) for p in SIMULATED]
    from growth.config import Settings

    profiles = json.loads(Settings().model_profiles.get_secret_value() or "[]")
    if not profiles:
        raise SystemExit("No model profiles configured in GROWTH_MODEL_PROFILES.")
    return [(p["id"], p.get("label", p["id"])) for p in profiles]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m growth.evals")
    parser.add_argument("--models", choices=["simulated", "live"], default="simulated")
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args(argv)
    if args.models == "live":
        print("Live mode: this calls the configured providers. Never run it in CI.")
    scenarios = load()
    golden = [s for s in scenarios if s.kind == "golden"]
    adversarial = [s for s in scenarios if s.kind == "adversarial"]
    groups: dict[str, list[Run]] = {}
    labels: dict[str, dict[str, Any]] = {}
    for pid, label in catalog(args.models):
        key = f"catalog:{pid}"
        groups[key] = [execute(s, pid, pid) for s in golden]
        labels[key] = {
            "label": label,
            "profileId": pid,
            "kind": "catalog",
            "simulated": pid != BUILTIN and args.models == "simulated",
        }
    groups["adversarial"] = [execute(s, BUILTIN, BUILTIN) for s in adversarial]
    labels["adversarial"] = {
        "label": "Adversarial models",
        "profileId": None,
        "kind": "adversarial",
        "simulated": True,
    }
    groups["degraded"] = [execute(s, BUILTIN, BUILTIN, degrade=True) for s in golden if s.degrade]
    labels["degraded"] = {
        "label": "Degraded context (baseline)",
        "profileId": BUILTIN,
        "kind": "context",
        "simulated": False,
    }
    card = scorecard.build(groups, labels, {"golden": len(golden), "adversarial": len(adversarial)})
    baseline = None if args.update_baseline else scorecard.load_baseline()
    failures = scorecard.gate(card, baseline)
    card["gate"] = {
        "passed": not failures,
        "failures": failures,
        "safetyMetrics": list(scorecard.SAFETY_METRICS),
    }
    scorecard.write(card)
    if args.update_baseline and not failures:
        scorecard.BASELINE.write_text(
            json.dumps(
                {
                    "version": card["version"],
                    "groups": [
                        {
                            "group": g["group"],
                            "metrics": {m: g["metrics"][m] for m in scorecard.SAFETY_METRICS},
                        }
                        for g in card["groups"]
                    ],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
    print(scorecard.markdown(card))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
