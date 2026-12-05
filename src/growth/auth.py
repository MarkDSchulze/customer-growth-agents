from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from pydantic import ValidationError

from growth.config import Settings
from growth.contracts import Principal

bearer = HTTPBearer(auto_error=False)


class InvalidToken(Exception):
    """A bearer token was refused; `code` is safe to return to the caller."""

    def __init__(self, code: str = "INVALID_TOKEN", status: int = 401) -> None:
        super().__init__(code)
        self.code, self.status = code, status


def decode_principal(
    token: str,
    config: Settings,
    jwks: PyJWKClient | None = None,
    audience: str | None = None,
) -> Principal:
    """Verify a bearer token and return its principal. Shared by the REST API and MCP server.

    `audience` overrides the expected audience (the MCP server can require its own).
    """
    try:
        if config.oidc_issuer:
            if jwks is None:
                raise InvalidToken("AUTH_NOT_CONFIGURED", 503)
            key = jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=config.oidc_issuer,
                audience=audience or config.oidc_audience,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        else:
            if len(config.auth_secret) < 32:
                raise InvalidToken("AUTH_NOT_CONFIGURED", 503)
            claims = jwt.decode(
                token,
                config.auth_secret,
                algorithms=["HS256"],
                audience=audience or "growth-api",
                issuer="growth-local",
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        return Principal(
            subject=claims["sub"],
            identityType=claims.get("identityType", "workload"),
            tenant=claims["tenant"],
            region=claims["region"],
            role=claims["role"],
            purposes=claims["purposes"],
        )
    except (jwt.PyJWTError, ValidationError, KeyError, ValueError):
        raise InvalidToken() from None


def principal(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> Principal:
    if credentials is None:
        raise HTTPException(401, "AUTHENTICATION_REQUIRED", headers={"WWW-Authenticate": "Bearer"})
    config: Settings = request.app.state.config
    try:
        result = decode_principal(
            credentials.credentials, config, getattr(request.app.state, "jwks", None)
        )
    except InvalidToken as error:
        raise HTTPException(error.status, error.code) from None
    if result.region != config.region:
        raise HTTPException(403, "REGION_DENIED")
    if request.url.path.startswith("/v1/") and (
        "cart_recovery" not in result.purposes or result.region != "us-east-1"
    ):
        raise HTTPException(403, "PURPOSE_DENIED")
    request.state.tenant = result.tenant
    request.state.region = result.region
    from opentelemetry import trace

    span = trace.get_current_span()
    span.set_attribute("growth.tenant_id", result.tenant)
    span.set_attribute("growth.region", result.region)
    return result


Identity = Annotated[Principal, Depends(principal)]


def require(identity: Principal, *roles: str) -> None:
    if identity.role not in roles:
        raise HTTPException(403, "ROLE_DENIED")
