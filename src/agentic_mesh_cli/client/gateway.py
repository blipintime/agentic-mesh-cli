"""HTTP client for Agentic Mesh gateway authentication and session verification."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from agentic_mesh_cli.core.config import url_origin, validate_and_normalize_url
from agentic_mesh_cli.core.errors import AuthError, MeshError

DEFAULT_TIMEOUT_SECONDS = 35.0
RENEW_TOKEN_HINT = (
    "Run `mesh login` to renew your token, or update AGENTIC_MESH_ACCESS_TOKEN if set."
)


class LoginResponse(BaseModel):
    """Response model for POST /api/fe_login."""

    access_token: str = Field(min_length=1)
    token_type: str = "bearer"
    expires_in: int | None = None


class SessionStatus(BaseModel):
    """Response model for GET /api/fe_session."""

    logged_in: bool


def build_endpoint_url(base_url: str, path: str) -> str:
    """Join a relative API path onto a normalized base URL without dropping prefixes."""
    normalized = validate_and_normalize_url(base_url)
    relative = path.lstrip("/")
    return f"{normalized}/{relative}"


class GatewayClient:
    """Minimal synchronous HTTP client with strict host-isolation on redirects."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_and_normalize_url(base_url)
        self._origin = url_origin(self.base_url)
        self._client = httpx.Client(
            timeout=timeout,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
        )

    def __enter__(self) -> GatewayClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _assert_same_origin(self, target_url: str) -> None:
        if url_origin(target_url) != self._origin:
            raise MeshError(
                f"Refusing to send request or credentials to a different host: {target_url!r}.",
                hint="Check your configured gateway URL and reverse proxy settings.",
            )

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        url = build_endpoint_url(self.base_url, path)
        self._assert_same_origin(url)

        req_headers = dict(headers or {})
        if token is not None:
            req_headers["Authorization"] = f"Bearer {token}"

        try:
            response = self._client.request(method, url, json=json_body, headers=req_headers)
        except httpx.RequestError as exc:
            raise MeshError(
                f"Could not reach gateway at {self.base_url}: {exc}",
                hint="Verify the URL and ensure the gateway server is running.",
            ) from None

        if 300 <= response.status_code < 400:
            location = response.headers.get("location", "")
            location_host = urlsplit(location).hostname if location else None
            detail = f" to {location_host}" if location_host else ""
            raise MeshError(
                f"Gateway returned unexpected redirect (HTTP {response.status_code}){detail}.",
                hint=(
                    "Automatic redirects are disabled to avoid leaking bearer tokens. "
                    "Configure the final gateway URL directly (including any path prefix)."
                ),
            )

        return response

    def login(self, username: str, password: str) -> LoginResponse:
        """Authenticate against POST /api/fe_login using fe_username and fe_password."""
        response = self.request(
            "POST",
            "/api/fe_login",
            json_body={"fe_username": username, "fe_password": password},
            headers={"Content-Type": "application/json"},
        )

        if response.status_code == 401:
            raise AuthError("Login rejected (HTTP 401).", hint=RENEW_TOKEN_HINT)
        if response.status_code == 403:
            raise AuthError(
                "Invalid username or password (HTTP 403).",
                hint="Check your credentials and try `mesh login` again.",
            )
        if response.status_code == 503:
            raise MeshError(
                "Gateway login is unavailable (HTTP 503).",
                hint="Check that fe_username, fe_password, and FE_SESSION_SECRET are configured.",
            )
        if response.status_code >= 400:
            raise MeshError(f"Login failed with HTTP {response.status_code}.")

        try:
            payload = response.json()
            return LoginResponse.model_validate(payload)
        except ValueError as exc:
            raise MeshError(f"Gateway returned an invalid login response: {exc}") from None

    def check_session(self, token: str) -> SessionStatus:
        """Verify a bearer token against GET /api/fe_session."""
        response = self.request("GET", "/api/fe_session", token=token)

        if response.status_code == 401:
            raise AuthError("Token rejected by gateway (HTTP 401).", hint=RENEW_TOKEN_HINT)
        if response.status_code >= 400:
            raise MeshError(f"Session check failed with HTTP {response.status_code}.")

        try:
            payload = response.json()
            return SessionStatus.model_validate(payload)
        except ValueError as exc:
            raise MeshError(f"Gateway returned an invalid session response: {exc}") from None
