"""Exercise every domain against the running complete Compose stack, including human review."""

import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import jwt

from growth.config import settings
from growth.enterprise.archive import verify

config = settings()
now = datetime.now(UTC)
token = jwt.encode(
    {
        "sub": "synthetic-stack-operator",
        "identityType": "human",
        "tenant": "tenant-demo",
        "role": "admin",
        "region": "us-east-1",
        "purposes": [
            "cart_recovery",
            "lead_qualification",
            "audience_activation",
            "commerce_personalization",
            "service_recovery",
            "agent_commerce",
        ],
        "iat": now,
        "exp": now + timedelta(hours=1),
        "iss": "growth-local",
        "aud": "growth-api",
    },
    config.auth_secret,
    algorithm="HS256",
)
with httpx.Client(
    base_url="http://localhost:8000", headers={"Authorization": "Bearer " + token}, timeout=30
) as client:
    for _ in range(120):
        try:
            response = client.get("/readyz")
            if response.status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(1)
    else:
        raise SystemExit("Full stack API did not become ready")
    client.post("/v2/simulation/demo").raise_for_status()
    for _ in range(240):
        workflows, cursor = [], ""
        while True:  # Page through every workflow; the demo seeds more than one page.
            page = client.get(
                "/v2/workflows", params={"limit": 200, **({"cursor": cursor} if cursor else {})}
            )
            page.raise_for_status()
            workflows.extend(page.json()["items"])
            cursor = page.json()["nextCursor"]
            if not cursor:
                break
        waiting = [w for w in workflows if w["state"] == "APPROVAL_PENDING"]
        for w in waiting:
            client.post(
                f"/v2/workflows/{w['workflowId']}/approval",
                json={"decision": "approved", "planHash": w["planHash"]},
            ).raise_for_status()
        if len(workflows) >= 16 and all(
            w["state"] in {"COMPLETED", "SUPPRESSED", "HOLDOUT"} for w in workflows
        ):
            break
        time.sleep(0.5)
    else:
        raise SystemExit("Domain workflows did not reach governed completion")
    accepted = [a for w in workflows for a in w["actions"] if a["state"] == "ACCEPTED"]
    if {a["domain"] for a in accepted} != {"Marketing", "Sales", "Commerce", "Service"}:
        raise SystemExit("Missing accepted domain actions")
    # Agent channel (ADR-015): verified agents check out (incl. the approved large order).
    if sum(a["tool"] == "create_agent_checkout" for a in accepted) < 3:
        raise SystemExit("Agent checkouts did not complete in the durable stack")
    if len({a["externalRef"] for a in accepted}) != len(accepted):
        raise SystemExit("External receipt collision")
    if not any(a["reasonCode"] == "CONSENT_DENIED" for w in workflows for a in w["actions"]):
        raise SystemExit("Missing opt-out suppression")
    if not any(a["reasonCode"] == "OPEN_CRITICAL_CASE" for w in workflows for a in w["actions"]):
        raise SystemExit("Missing critical-case suppression")
    people = client.get("/v2/simulation/directory").json()["customers"]
    refs = {c["story"]: c["customerRef"] for c in people}
    story = client.get(f"/v2/customers/{refs['E']}/journey").json()
    # Service risk, suppressed cart, retention after recovery, then his agent's purchase (ADR-015).
    if [w["state"] for w in story["workflows"]] != [
        "COMPLETED",
        "SUPPRESSED",
        "COMPLETED",
        "COMPLETED",
    ]:
        raise SystemExit("Service recovery to retention story did not hold")
    recovery = client.get(f"/v2/customers/{refs['A']}/journey").json()["workflows"][-1]
    if recovery["state"] != "COMPLETED":
        raise SystemExit("Flagship cart recovery did not complete before its order")
    measurement = client.get("/v2/measurement")
    measurement.raise_for_status()
    export = client.get("/v2/audit/export")
    export.raise_for_status()
    verify([json.loads(line) for line in export.text.splitlines()])
    print(
        f"Full stack passed: {len(workflows)} workflows across all four domains; "
        "approvals, consent and audit chain verified."
    )
