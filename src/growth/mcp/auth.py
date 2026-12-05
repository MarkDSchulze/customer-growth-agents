"""Bearer-token verification for the Streamable HTTP transport (ADR-016).

Tokens are verified exactly as the API verifies them (growth.auth.verify_token). Only agent
platform tokens are accepted: role producer or admin, with the agent_commerce purpose, in this
runtime's region. The API checks again on every call.
"""

from fastapi import HTTPException
from jwt import PyJWKClient
from mcp.server.auth.provider import AccessToken

from growth.auth import verify_token
from growth.config import Settings


class GrowthTokenVerifier:
    def __init__(self, config: Settings) -> None:
        self.config = config
        self.jwks = PyJWKClient(config.oidc_jwks_url) if config.oidc_jwks_url else None

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            principal = verify_token(token, self.config, self.jwks)
        except HTTPException:
            return None
        if (
            principal.region != self.config.region
            or principal.role not in ("producer", "admin")
            or "agent_commerce" not in principal.purposes
        ):
            return None
        return AccessToken(
            token=token,
            client_id=f"{principal.tenant}:{principal.subject}",
            scopes=list(principal.purposes),
            subject=principal.subject,
        )
