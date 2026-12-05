"""Run the Growth OS MCP server (ADR-016).

    stdio:            GROWTH_API_TOKEN=... python -m growth.mcp
    Streamable HTTP:  python -m growth.mcp --transport streamable-http --port 8100

GROWTH_API_URL is the Growth OS API (default http://127.0.0.1:8000). Over stdio, the server
acts with GROWTH_API_TOKEN, the agent platform's own token. Over HTTP, each call uses the
token the MCP client presents; GROWTH_MCP_ISSUER_URL names the authorization server that
issues it and GROWTH_MCP_PUBLIC_URL this server's public URL.
"""

import argparse
import logging
import os
import sys

import httpx
from mcp.server.auth.settings import AuthSettings

from growth.config import Settings
from growth.mcp.auth import GrowthTokenVerifier
from growth.mcp.server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m growth.mcp")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--calls-per-minute", type=int, default=60)
    args = parser.parse_args()
    # Logs go to stderr: over stdio, stdout carries the protocol.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    api = httpx.AsyncClient(
        base_url=os.environ.get("GROWTH_API_URL", "http://127.0.0.1:8000"), timeout=15
    )
    if args.transport == "stdio":
        token = os.environ.get("GROWTH_API_TOKEN")
        if not token:
            sys.exit("GROWTH_API_TOKEN is required for the stdio transport")
        build_server(api, token=token, calls_per_minute=args.calls_per_minute).run("stdio")
        return
    config = Settings()
    public = os.environ.get("GROWTH_MCP_PUBLIC_URL", f"http://{args.host}:{args.port}/mcp")
    issuer = os.environ.get("GROWTH_MCP_ISSUER_URL", config.oidc_issuer)
    if not issuer:
        sys.exit("GROWTH_MCP_ISSUER_URL (or GROWTH_OIDC_ISSUER) is required for HTTP")
    server = build_server(
        api,
        token_verifier=GrowthTokenVerifier(config),
        auth=AuthSettings(
            issuer_url=issuer,
            resource_server_url=public,
            required_scopes=["agent_commerce"],
            # The verifier checks the token's issuer and audience itself.
            validate_token_resource=False,
        ),
        calls_per_minute=args.calls_per_minute,
    )
    server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
