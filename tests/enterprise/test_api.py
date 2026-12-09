from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient

from growth.api import create_app
from growth.config import Settings
from growth.enterprise.archive import S3AuditArchive, verify
from tests.enterprise.conftest import identity

SECRET = "enterprise-test-secret-with-more-than-32-characters"


def token(role="admin", purposes=None, region="us-east-1"):
    principal = identity(role=role, purposes=purposes, region=region)
    return jwt.encode(
        {
            "sub": principal.subject,
            "tenant": principal.tenant,
            "role": role,
            "region": region,
            "purposes": principal.purposes,
            "identityType": "human",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(hours=1),
            "iss": "growth-local",
            "aud": "growth-api",
        },
        SECRET,
        algorithm="HS256",
    )


def test_api_full_portfolio_approval_and_export(enterprise):
    from growth.engine import GrowthEngine
    from growth.policy import Policy

    legacy = GrowthEngine(
        enterprise.db, enterprise.vendor_db, Policy.load("workflows/agent-policies.yaml")
    )
    app = create_app(Settings(auth_secret=SECRET), legacy)
    with TestClient(app, headers={"Authorization": "Bearer " + token()}) as client:
        response = client.post("/v2/simulation/demo")
        assert response.status_code == 200, response.text
        page = client.get("/v2/workflows?limit=2").json()
        assert len(page["items"]) == 2 and page["nextCursor"]
        rest = client.get("/v2/workflows?limit=200&cursor=" + page["nextCursor"]).json()["items"]
        assert len(rest) == 15
        all_workflows = client.get("/v2/workflows").json()["items"]
        metrics = client.get("/v2/operations").json()
        assert sum(metrics["workflows"].values()) == 17
        assert metrics["actions"]["ACCEPTED"] > 0
        filtered = client.get("/v2/workflows", params={"state": "APPROVAL_PENDING"}).json()
        assert len(filtered["items"]) == 1
        assert client.get("/v2/workflows?state=UNKNOWN").status_code == 422
        assert client.get("/v2/workflows?customer=absent").json()["items"] == []
        audience = next(w for w in all_workflows if w["signal"] == "audience_requested")
        wid = audience["workflowId"]
        assert client.post(f"/v2/workflows/{wid}/execute").status_code == 400
        assert (
            client.post(
                f"/v2/workflows/{wid}/approval",
                json={"decision": "approved", "planHash": audience["planHash"]},
            ).status_code
            == 200
        )
        assert (
            client.post(f"/v2/workflows/{wid}/execute", headers={"Idempotency-Key": wid}).json()[
                "state"
            ]
            == "COMPLETED"
        )
        denied = {"Authorization": "Bearer " + token(purposes=["service_recovery"])}
        assert client.get(f"/v2/workflows/{wid}", headers=denied).status_code == 403
        assert client.post(f"/v2/workflows/{wid}/cancel", headers=denied).status_code == 403
        scoped = client.get("/v2/workflows", headers=denied).json()["items"]
        scoped_metrics = client.get("/v2/operations", headers=denied).json()
        assert sum(scoped_metrics["workflows"].values()) == len(scoped) == 4
        assert scoped_metrics["outboxPending"] == 4
        assert sum(scoped_metrics["actions"].values()) == sum(len(w["actions"]) for w in scoped)
        exact = client.get("/v2/workflows", params={"customer": audience["customerRef"]}).json()
        assert [w["workflowId"] for w in exact["items"]] == [wid]
        export = client.get("/v2/audit/export")
        assert (
            export.status_code == 200 and "application/x-ndjson" in export.headers["content-type"]
        )
        import json

        verify([json.loads(line) for line in export.text.splitlines()])
        assert client.get("/v2/connectors").json()["liveActionsEnabled"] is False
        # Cross-domain view: one customer, three signals, an outcome and an explanation each.
        story = client.get("/v2/customers/daniel-okafor/journey").json()
        assert [w["signal"] for w in story["workflows"]] == [
            "service_risk",
            "cart_abandoned",
            "case_resolved",
        ]
        assert story["workflows"][1]["explanation"]["actions"][0]["why"][0]["code"] == (
            "OPEN_CRITICAL_CASE"
        )
        assert [o["outcome"] for o in story["outcomes"]] == ["retention_renewed"]
        assert client.get("/v2/customers/bad%20ref/journey").status_code == 422
        scoped_story = client.get("/v2/customers/daniel-okafor/journey", headers=denied)
        assert [w["signal"] for w in scoped_story.json()["workflows"]] == [
            "service_risk",
            "case_resolved",
        ]
        trace = client.get(f"/v2/workflows/{wid}/trace").json()["events"]
        operations = [e["operation"] for e in trace]
        assert operations[0] == "event.accepted" and "approval.decision" in operations
        assert client.get(f"/v2/workflows/{wid}/trace", headers=denied).status_code == 403
        report = client.get("/v2/measurement").json()
        cart = next(e for e in report["experiments"] if e["purpose"] == "cart_recovery")
        assert cart["evidenceLevel"] == "not_randomized"
        assert cart["cohorts"]["treatment"]["attributedRevenueByCurrency"] == {"USD": 129.0}
        assert "not incremental" in report["disclaimer"]
        assert metrics["domains"]["Service"]["actions"]["ACCEPTED"] == 5
        # Paid media audiences are part of Marketing (ADR 0007).
        assert "Advertising" not in metrics["domains"]
        marketing = metrics["domains"]["Marketing"]["suppressions"]
        assert marketing["ADVERTISING_CONSENT_DENIED"] == 1
        assert marketing["OPEN_CRITICAL_CASE"] == 2
        # Re-running the demo is deduplicated at the aggregate: no new workflows or actions.
        assert client.post("/v2/simulation/demo").status_code == 200
        again = client.get("/v2/operations").json()
        assert again["workflows"] == client.get("/v2/operations").json()["workflows"]
        assert sum(again["workflows"].values()) == 17 and again["deduplicatedSignals"] == 16
        # The synthetic source directory names every story customer (development only).
        names = {
            c["customerRef"]: c["name"]
            for c in client.get("/v2/simulation/directory").json()["customers"]
        }
        assert names["daniel-okafor"] == "Daniel Okafor" and len(names) == 14 + 240


def test_immutable_archive_scope_and_encryption(enterprise):
    from tests.enterprise.test_workflows import run

    run(enterprise)
    requests = []

    class Storage:
        def put_object(self, **kwargs):
            requests.append(kwargs)

    archive = S3AuditArchive(
        "growth-audit", "arn:aws:kms:us-east-1:123456789012:key/example", "123456789012", Storage()
    )
    records = enterprise.audit_export(identity())
    result = archive.write("tenant-demo", "us-east-1", records)
    assert result["uri"].startswith("s3://growth-audit/us-east-1/tenant-demo/")
    assert requests[0]["IfNoneMatch"] == "*"
    assert requests[0]["ObjectLockMode"] == "COMPLIANCE"
    assert requests[0]["ServerSideEncryption"] == "aws:kms"


def test_traces_redact_queries_and_authentication(enterprise):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from growth.engine import GrowthEngine
    from growth.observability import instrument_app
    from growth.policy import Policy

    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    legacy = GrowthEngine(
        enterprise.db, enterprise.vendor_db, Policy.load("workflows/agent-policies.yaml")
    )
    app = create_app(Settings(auth_secret=SECRET), legacy)
    instrument_app(app, provider)
    bearer = token()
    with TestClient(app, headers={"Authorization": "Bearer " + bearer}) as client:
        assert client.get("/v2/tenant?email=do-not-retain@example.invalid").status_code == 200
    spans = exporter.get_finished_spans()
    rendered = str([dict(span.attributes) for span in spans])
    assert "do-not-retain" not in rendered
    assert bearer not in rendered
    assert any(span.attributes.get("growth.tenant_id") == "tenant-demo" for span in spans)


def test_budget_recommendations_cannot_authorize_spend():
    from decimal import Decimal

    from growth.enterprise.budgets import recommend
    from growth.enterprise.contracts import BudgetDraft

    draft = BudgetDraft(
        currency="USD",
        totalBudget=100.01,
        observations=200,
        channels=[
            {"channel": "paid_search", "spend": 10, "conversions": 30, "contribution": 30},
            {"channel": "paid_social", "spend": 10, "conversions": 20, "contribution": 20},
        ],
    )
    result = recommend(draft)
    assert sum(Decimal(a["proposedBudget"]) for a in result["allocations"]) == Decimal("100.01")
    assert result["executionSupported"] is False and result["humanApprovalRequired"] is True


def test_model_catalog_and_selection_api(enterprise):
    from growth.engine import GrowthEngine
    from growth.policy import Policy

    legacy = GrowthEngine(
        enterprise.db, enterprise.vendor_db, Policy.load("workflows/agent-policies.yaml")
    )
    app = create_app(Settings(auth_secret=SECRET), legacy)
    with TestClient(app, headers={"Authorization": "Bearer " + token()}) as client:
        client.post("/v2/simulation/demo")
        models = client.get("/v2/models").json()
        assert models["selection"] == {
            "reasoningModel": "platform-default",
            "contentModel": "platform-default",
        }
        assert {p["id"] for p in models["profiles"]} >= {"deterministic", "platform-default"}
        chosen = {"reasoningModel": "deterministic", "contentModel": "deterministic"}
        assert client.put("/v2/models/selection", json=chosen).json() == chosen
        bad = client.put("/v2/models/selection", json={**chosen, "contentModel": "nope"})
        assert bad.status_code == 422
        viewer = {"Authorization": "Bearer " + token(role="viewer")}
        assert client.put("/v2/models/selection", json=chosen, headers=viewer).status_code == 403
