"""Run the customer-side MCP server (ADR-016).

    GROWTH_MCP_TOKEN=... uv run python -m growth.mcp                  # stdio, local development
    uv run python -m growth.mcp --transport streamable-http          # bearer token per request

Synthetic data only. Live actions stay disabled exactly as in the REST API.
"""

import argparse

from jwt import PyJWKClient
from mcp.server.auth.settings import AuthSettings

from growth.config import Settings, settings
from growth.mcp.identity import GrowthTokenVerifier, from_environment, from_request
from growth.mcp.limits import RateLimiter
from growth.mcp.server import build_server
from growth.telemetry import configure


def _jwks(config: Settings) -> PyJWKClient | None:
    if not config.oidc_issuer:
        return None
    if not config.oidc_jwks_url.startswith("https://"):
        raise SystemExit("OIDC JWKS requires HTTPS")
    return PyJWKClient(config.oidc_jwks_url)


def main() -> None:
    parser = argparse.ArgumentParser(prog="growth.mcp")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    args = parser.parse_args()
    configure()  # JSON logs to stderr; stdout belongs to the stdio transport
    config = settings()
    from sqlalchemy import Engine

    from growth.db import Base, VendorBase
    from growth.enterprise.runtime import create_service

    service = create_service(config)
    for db, base in ((service.db, Base), (service.vendor_db, VendorBase)):
        if isinstance(db, Engine) and db.dialect.name == "sqlite":
            base.metadata.create_all(db)  # local bootstrap only, as in the API
    limiter = RateLimiter(config.mcp_rate_limit_per_minute)
    inline = config.execution == "inline"
    jwks = _jwks(config)
    if args.transport == "stdio":
        build_server(service, from_environment(config, jwks), inline=inline, limiter=limiter).run()
        return
    if not config.mcp_resource_url:
        raise SystemExit("GROWTH_MCP_RESOURCE_URL is required for Streamable HTTP")
    issuer = config.oidc_issuer
    if not issuer:
        if config.runtime_mode != "development":
            raise SystemExit("Streamable HTTP outside development requires OIDC")
        # Local HS256 tokens come from `make token`; there is no authorization server to find.
        issuer = "http://127.0.0.1:8000"
    auth = AuthSettings(
        issuer_url=issuer,
        resource_server_url=config.mcp_resource_url,
        # GrowthTokenVerifier checks the audience itself (GROWTH_MCP_AUDIENCE).
        validate_token_resource=False,
    )
    server = build_server(
        service,
        from_request,
        inline=inline,
        limiter=limiter,
        token_verifier=GrowthTokenVerifier(config, jwks),
        auth=auth,
    )
    server.run("streamable-http", host=config.mcp_host, port=config.mcp_port)


if __name__ == "__main__":
    main()
