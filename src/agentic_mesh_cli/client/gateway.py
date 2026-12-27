"""HTTP client for Agentic Mesh gateway authentication and service invocation."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Any, Never
from urllib.parse import urlsplit

import httpx
from httpx_sse import EventSource, ServerSentEvent, SSEError
from pydantic import BaseModel, Field

from agentic_mesh_cli.core.config import url_origin, validate_and_normalize_url
from agentic_mesh_cli.core.credentials import RENEW_TOKEN_HINT
from agentic_mesh_cli.core.errors import AuthError, MeshError

DEFAULT_TIMEOUT_SECONDS = 35.0
QA_STREAMING_SERVICE = "qa.answer.streaming"


def _invocation_error_detail(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    detail = payload.get("detail")
    if isinstance(detail, str):
        return detail
    if not isinstance(detail, list):
        return ""

    messages = []
    for error in detail:
        if isinstance(error, dict) and isinstance(error.get("msg"), str):
            location = error.get("loc")
            field = ".".join(map(str, location)) if isinstance(location, list) else ""
            messages.append(f"{field}: {error['msg']}" if field else error["msg"])
    return "; ".join(messages)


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

    @contextmanager
    def _stream_request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Iterator[httpx.Response]:
        url = build_endpoint_url(self.base_url, path)
        self._assert_same_origin(url)

        req_headers = dict(headers or {})
        if token is not None:
            req_headers["Authorization"] = f"Bearer {token}"

        with self._client.stream(method, url, json=json_body, headers=req_headers) as response:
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
            yield response

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
        expect_json: bool = False,
    ) -> httpx.Response:
        try:
            with self._stream_request(
                method, path, token=token, json_body=json_body, headers=headers
            ) as response:
                media_type = response.headers.get("content-type", "").partition(";")[0].strip()
                if (
                    expect_json
                    and response.is_success
                    and media_type.lower() == "text/event-stream"
                ):
                    raise MeshError(
                        "The gateway returned a streaming response. `mesh invoke` expects JSON."
                    )
                response.read()
        except httpx.RequestError as exc:
            raise MeshError(
                f"Could not reach gateway at {self.base_url}: {exc}",
                hint="Verify the URL and ensure the gateway server is running.",
            ) from None

        return response

    def invoke(
        self,
        service: str,
        inputs: dict[str, Any],
        token: str,
        *,
        include_error_detail: bool = True,
    ) -> dict[str, Any]:
        """Send a JSON invocation and return the complete response envelope."""
        response = self.request(
            "POST",
            "/api/invoke",
            token=token,
            json_body={"service": service, "input": inputs},
            headers={"Accept": "application/json"},
            expect_json=True,
        )
        if not response.is_success:
            detail = ""
            if include_error_detail and response.status_code != 401:
                with suppress(ValueError, RecursionError):
                    detail = _invocation_error_detail(response.json())
            self._raise_invocation_error(response.status_code, service, detail)

        try:
            payload = response.json()
            # The standard decoder accepts non-finite numbers, which cannot be emitted as JSON.
            json.dumps(payload, allow_nan=False)
        except (ValueError, RecursionError):
            payload = None
        if (
            not isinstance(payload, dict)
            or payload.get("service") != service
            or "output" not in payload
        ):
            raise MeshError(f"Gateway returned an invalid invocation response for {service!r}.")
        return payload

    @staticmethod
    def _raise_invocation_error(status: int, service: str, detail: str = "") -> Never:
        if status == 401:
            raise AuthError("Token rejected by gateway (HTTP 401).", hint=RENEW_TOKEN_HINT)
        message = {
            404: "Service or invoke endpoint not found",
            422: "Gateway rejected the service ID or input",
            503: "Gateway service unavailable",
        }.get(status, "Invocation failed")
        hint = {
            404: "Check the service ID, gateway URL, and whether the service is enabled.",
            422: "Check the service's required fields and value types.",
            503: "Check the gateway configuration and optional service dependencies.",
        }.get(status)
        suffix = f": {detail}" if detail else "."
        raise MeshError(f"{message} for {service!r} (HTTP {status}){suffix}", hint=hint)

    @contextmanager
    def stream_answer(self, query: str, token: str) -> Iterator[Iterator[ServerSentEvent]]:
        """Open a QA invocation and keep the response alive while its events are consumed."""
        try:
            with self._stream_request(
                "POST",
                "/api/invoke",
                token=token,
                json_body={"service": QA_STREAMING_SERVICE, "input": {"query": query}},
                headers={"Accept": "text/event-stream", "Cache-Control": "no-store"},
            ) as response:
                if not response.is_success:
                    self._raise_invocation_error(response.status_code, QA_STREAMING_SERVICE)
                media_type = response.headers.get("content-type", "").partition(";")[0].strip()
                if media_type.lower() != "text/event-stream":
                    raise MeshError("Gateway did not return a text/event-stream response.")
                # Normalize for the SSE decoder and ignore any charset parameter.
                response.headers["content-type"] = "text/event-stream"
                response.encoding = "utf-8"
                yield EventSource(response).iter_sse()
        except httpx.TimeoutException:
            raise MeshError(
                "Gateway request timed out before the done event.",
                hint="Increase `--timeout SECONDS` if the gateway needs more time.",
            ) from None
        except SSEError:
            raise MeshError("Gateway returned an invalid event stream.") from None
        except httpx.RequestError:
            raise MeshError(
                "Gateway request failed before the done event.",
                hint="Check the gateway URL and connection, then retry.",
            ) from None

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
