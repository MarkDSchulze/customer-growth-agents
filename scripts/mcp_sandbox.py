"""Seed a throwaway SQLite sandbox for trying the MCP server locally (ADR-016).

    mkdir -p work/mcp-sandbox
    uv run python scripts/mcp_sandbox.py work/mcp-sandbox > work/mcp-sandbox/env
    set -a; . work/mcp-sandbox/env; set +a
    make local                                   # the API, on the sandbox databases
    make mcp                                     # stdio, e.g. under MCP Inspector

Synthetic data only: one tenant, one synthetic customer and two synthetic products, in their
own databases, so the demo tenant is untouched. Prints the environment for the API and the MCP
server, including a short-lived local producer token for an MCP agent platform.
"""

import argparse
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))

from growth.contracts import Principal  # noqa: E402
from growth.db import Base, VendorBase, engine  # noqa: E402
from growth.enterprise.contracts import CustomerContext, Product  # noqa: E402
from growth.enterprise.demo import demo_config  # noqa: E402
from growth.enterprise.demo_data import BRAND  # noqa: E402
from growth.enterprise.service import EnterpriseService  # noqa: E402

TENANT, REGION, CUSTOMER = "tenant-sandbox", "us-east-1", "cust-sandbox-1"
PRODUCTS = [
    Product(
        productRef="sku-sandbox-bike",
        name="Sandbox Trail Bike",
        inStock=True,
        marginRate="0.27",
        price="3899.00",
        stockQuantity=6,
        deliveryDays=4,
    ),
    Product(
        productRef="sku-sandbox-tent",
        name="Sandbox Tent 4P",
        inStock=True,
        marginRate="0.31",
        price="549.00",
        stockQuantity=64,
        deliveryDays=3,
    ),
]

parser = argparse.ArgumentParser()
parser.add_argument("directory", type=Path)
args = parser.parse_args()
args.directory.mkdir(parents=True, exist_ok=True)
database = f"sqlite:///{args.directory.resolve()}/growth.db"
vendor = f"sqlite:///{args.directory.resolve()}/vendor.db"
db, vendor_db = engine(database), engine(vendor)
Base.metadata.create_all(db)
VendorBase.metadata.create_all(vendor_db)
core = EnterpriseService(db, vendor_db, REGION)
admin = Principal(
    subject="sandbox-admin",
    identityType="human",
    tenant=TENANT,
    region=REGION,
    role="admin",
    purposes=["agent_commerce"],
)
core.provision(demo_config(TENANT, REGION), admin.subject)
core.fixture(
    admin,
    CustomerContext(
        customerRef=CUSTOMER,
        region=REGION,
        observedAt=datetime.now(UTC),
        emailConsent=True,
        advertisingConsent=True,
        leadFit=80,
        engagement=70,
        severeCase=False,
        serviceRecovered=True,
        products=PRODUCTS,
    ),
)
secret = secrets.token_urlsafe(48)
at = datetime.now(UTC)
token = jwt.encode(
    {
        "sub": "sandbox-mcp-agent-platform",
        "tenant": TENANT,
        "region": REGION,
        "role": "producer",
        "purposes": ["agent_commerce"],
        "iss": "growth-local",
        "aud": "growth-api",
        "iat": at,
        "exp": at + timedelta(hours=2),
    },
    secret,
    algorithm="HS256",
)
print(f"GROWTH_DATABASE_URL={database}")
print(f"GROWTH_VENDOR_DATABASE_URL={vendor}")
print(f"GROWTH_AUTH_SECRET={secret}")
print(f"GROWTH_API_TOKEN={token}")
print("GROWTH_EXECUTION=inline")
print(f"# mandates: agentPlatform mcp, merchant {BRAND}, principal {CUSTOMER}")
