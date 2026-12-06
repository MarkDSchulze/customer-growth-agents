"""Reset the synthetic demo tenant to a known state and reseed it through the real API.

Usage (API running via `make dev` or `make local`):
    uv run python scripts/demo_reset.py                 # reset + seed 9 stories + 240 cohort
    uv run python scripts/demo_reset.py --population 0  # stories only
    uv run python scripts/demo_reset.py --reset-only
    uv run python scripts/demo_reset.py --mature-cohort  # + a closed synthetic holdout, so
                                                         #   incremental cost and ROI show

Deletes only the synthetic demo tenant's operational, analytical and simulated vendor rows using
database-owner credentials from the private .env; the immutable audit chain is kept.
"""

import argparse
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from dotenv import dotenv_values

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))

from sqlalchemy.exc import OperationalError  # noqa: E402

from growth.config import Settings  # noqa: E402
from growth.db import engine  # noqa: E402
from growth.enterprise.demo import reset, seed_mature_cohort  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--tenant", default="tenant-demo")
parser.add_argument("--population", type=int, default=240)
parser.add_argument("--api", default=os.environ.get("GROWTH_DEMO_API", "http://127.0.0.1:8000"))
parser.add_argument("--reset-only", action="store_true")
parser.add_argument(
    "--mature-cohort",
    action="store_true",
    help="also seed a larger, backdated synthetic holdout with closed windows (ADR-018)",
)
parser.add_argument(
    "--target",
    choices=["auto", "compose", "local"],
    default="auto",
    help="compose: Docker PostgreSQL; local: GROWTH_DATABASE_URL (SQLite runner); auto: detect",
)
args = parser.parse_args()

local = {k: v for k, v in dotenv_values(root / ".env").items() if v is not None}
os.environ.update({k: v for k, v in local.items() if k not in os.environ})
config = Settings(runtime_mode="development", model_provider="deterministic")


def compose_postgres() -> bool:
    if not local.get("GROWTH_DB_PASSWORD"):
        return False
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", 5432)) == 0


if args.target == "compose" or (args.target == "auto" and compose_postgres()):
    owner = local["GROWTH_DB_PASSWORD"]
    database = f"postgresql+psycopg://growth_owner:{owner}@127.0.0.1:5432/growth"
    vendor = f"postgresql+psycopg://growth_owner:{owner}@127.0.0.1:5432/vendor"
    target = "compose PostgreSQL"
else:
    database = os.environ.get("GROWTH_MIGRATION_URL", config.database_url)
    vendor = config.vendor_database_url
    target = database.split("://", 1)[0]

try:
    counts = reset(engine(database), engine(vendor), args.tenant, config.region, "demo-reset-cli")
except OperationalError:
    raise SystemExit(
        f"Database at {target} is not initialized. Start the stack first (make dev or make local)."
    ) from None
print(f"Reset {args.tenant} on {target}: " + ", ".join(f"{k}={v}" for k, v in counts.items() if v))
if args.reset_only:
    sys.exit(0)

issued = datetime.now(UTC)
token = jwt.encode(
    {
        "sub": "demo-reset-cli",
        "identityType": "human",
        "tenant": args.tenant,
        "region": config.region,
        "role": "admin",
        "purposes": [
            "cart_recovery",
            "lead_qualification",
            "audience_activation",
            "commerce_personalization",
            "service_recovery",
            "agent_commerce",
        ],
        "iat": issued,
        "exp": issued + timedelta(minutes=15),
        "iss": "growth-local",
        "aud": "growth-api",
    },
    config.auth_secret,
    algorithm="HS256",
)
request = urllib.request.Request(  # noqa: S310 - local operator API only
    f"{args.api.rstrip('/')}/v2/simulation/demo?population={args.population}",
    method="POST",
    headers={"Authorization": f"Bearer {token}"},
)
try:
    with urllib.request.urlopen(request, timeout=600) as response:  # nosec B310
        body = json.loads(response.read())
except urllib.error.URLError as error:
    raise SystemExit(
        f"Reset done, but seeding failed: API not reachable at {args.api} ({error})"
    ) from None
stories = sorted({w["story"] for w in body["workflows"]})
print(
    f"Seeded {sum(1 for w in body['workflows'] if w.get('workflowId'))} story workflows "
    f"({len(stories)} stories, incl. refused agent requests) and "
    f"{body['cohort']} cohort customers; demo epoch {body['epoch']}."
)
if args.mature_cohort:
    seeded = seed_mature_cohort(engine(database), args.tenant, config.region)
    print(f"Seeded a mature synthetic holdout: {seeded} customers with closed windows.")
