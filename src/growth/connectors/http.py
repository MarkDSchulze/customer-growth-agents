"""Guarded, bounded HTTP for connectors. Every call is allow-list checked before sending."""

import json
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import SecretStr

from growth.adapters import PermanentVendorError
from growth.connectors.contract import OperationGuard
from growth.enterprise.model_gateway import bounded_json


def guarded_json(
    client: httpx.Client,
    guard: OperationGuard,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    headers: dict[str, str] | None = None,
    max_bytes: int = 65536,
) -> object:
    body = None if json_body is None else json.dumps(json_body, sort_keys=True)
    target = str(httpx.URL(url, params=params)) if params else url
    guard.check(method, target, body)
    send_headers = dict(headers or {})
    kwargs: dict[str, Any] = {"params": params, "headers": send_headers, "max_bytes": max_bytes}
    if body is not None:
        send_headers["Content-Type"] = "application/json"
        kwargs["content"] = body
    return bounded_json(client, method, url, **kwargs)


def new_client(timeout: float = 5.0) -> httpx.Client:
    from growth.observability import instrument_client

    return instrument_client(httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False))


class TokenProvider:
    """Bearer token source; a static secret or a cached client-credentials exchange."""

    def __init__(self, fetch: Callable[[], tuple[str, float]]):
        self._fetch = fetch
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires = 0.0

    @classmethod
    def static(cls, token: SecretStr) -> "TokenProvider":
        return cls(lambda: (token.get_secret_value(), float("inf")))

    def token(self) -> str:
        with self._lock:
            if self._token is None or time.monotonic() > self._expires - 60:
                token, lifetime = self._fetch()
                self._token, self._expires = token, time.monotonic() + lifetime
            return self._token


def entra_client_credentials(
    tenant_id: str,
    client_id: str,
    client_secret: SecretStr,
    scope: str,
    client: httpx.Client | None = None,
) -> TokenProvider:
    """Microsoft Entra ID client-credentials flow (no user tokens, no refresh tokens stored)."""
    import re

    if not re.fullmatch(r"[0-9a-fA-F-]{36}", tenant_id) or not re.fullmatch(
        r"[0-9a-fA-F-]{36}", client_id
    ):
        raise ValueError("ENTRA_IDENTIFIERS_INVALID")
    if not re.fullmatch(r"https://[a-z0-9.-]+/\.default", scope):
        raise ValueError("ENTRA_SCOPE_INVALID")
    http = client or new_client()
    url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"

    def fetch() -> tuple[str, float]:
        try:
            response = http.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret.get_secret_value(),
                    "scope": scope,
                },
            )
            response.raise_for_status()
            value = response.json()
            token, lifetime = value["access_token"], float(value.get("expires_in", 300))
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise PermanentVendorError("ENTRA_TOKEN_UNAVAILABLE") from None
        if not isinstance(token, str) or not token:
            raise PermanentVendorError("ENTRA_TOKEN_UNAVAILABLE")
        return token, lifetime

    return TokenProvider(fetch)
