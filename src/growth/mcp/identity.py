"""Who is calling: the tenant and role come from the bearer token only (ADR-016)."""

from collections.abc import Callable

from jwt import PyJWKClient
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

from growth.auth import InvalidToken, decode_principal
from growth.config import Settings
from growth.contracts import Principal

IdentitySource = Callable[[], Principal]


class GrowthTokenVerifier:
    """OAuth resource-server token check for Streamable HTTP, using the API's verification."""

    def __init__(self, config: Settings, jwks: PyJWKClient | None = None) -> None:
        self.config, self.jwks = config, jwks

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            who = decode_principal(token, self.config, self.jwks, self.config.mcp_audience or None)
        except InvalidToken:
            return None
        if who.region != self.config.region:
            return None
        return AccessToken(
            token=token,
            client_id=who.subject,
            subject=who.subject,
            scopes=[],
            # decode_principal has already checked the audience.
            resource=self.config.mcp_resource_url or None,
            claims={"principal": who.model_dump()},
        )


def from_request() -> Principal:
    """The principal the HTTP bearer middleware verified for this request."""
    token = get_access_token()
    if token is None or not token.claims or "principal" not in token.claims:
        raise InvalidToken("AUTHENTICATION_REQUIRED")
    return Principal.model_validate(token.claims["principal"])


def from_environment(config: Settings, jwks: PyJWKClient | None = None) -> IdentitySource:
    """stdio: the token in GROWTH_MCP_TOKEN, re-verified on every call so expiry applies."""

    def resolve() -> Principal:
        token = config.mcp_token.get_secret_value()
        if not token:
            raise InvalidToken("AUTHENTICATION_REQUIRED")
        who = decode_principal(token, config, jwks, config.mcp_audience or None)
        if who.region != config.region:
            raise InvalidToken("REGION_DENIED", 403)
        return who

    return resolve
