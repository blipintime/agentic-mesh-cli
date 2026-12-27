"""A2A 1.0 HTTP+JSON discovery and direct message exchange."""

from __future__ import annotations

import json
from dataclasses import dataclass
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from agentic_mesh_cli.core.config import validate_and_normalize_url
from agentic_mesh_cli.core.credentials import RENEW_TOKEN_HINT
from agentic_mesh_cli.core.errors import AuthError, MeshError, UsageError

CARD_PATH = "/.well-known/agent-card.json"
A2A_VERSION = "1.0"
A2A_MEDIA_TYPE = "application/a2a+json"


def normalize_agent_url(url: str) -> str:
    """Apply the shared HTTPS policy and check the URL before passing it to HTTPX."""
    try:
        if any(ord(char) < 32 or char == "\\" for char in url):
            raise ValueError
        normalized = validate_and_normalize_url(url)
        parsed = httpx.URL(normalized)
        if parsed.port == 0:
            raise ValueError
        return normalized
    except (ValueError, httpx.InvalidURL):
        raise UsageError(
            "Invalid agent URL.", hint="Provide a full HTTPS or loopback URL."
        ) from None


def same_origin(first: str, second: str) -> bool:
    # Compare the origins as HTTPX will use them on the wire, including scheme and port.
    a, b = httpx.URL(first), httpx.URL(second)
    return (a.scheme, a.raw_host, a.port) == (b.scheme, b.raw_host, b.port)


def card_location(url: str) -> tuple[str, str]:
    """Return the credential base URL and card URL for a base or direct JSON URL."""
    if url.endswith(CARD_PATH):
        return url.removesuffix(CARD_PATH), url
    if urlsplit(url).path.endswith(".json"):
        return url.rsplit("/", 1)[0], url
    return url, f"{url}{CARD_PATH}"


@dataclass
class Exchange:
    """HTTP observations kept independent of JSON and A2A validity."""

    url: str
    http_status: int | None = None
    latency_ms: float | None = None
    transport_error: str | None = None
    protocol_error: str | None = None
    payload: Any = None
    error: MeshError | None = None

    def invalid_protocol(self, message: str) -> None:
        self.protocol_error = message
        self.error = MeshError(message)

    def report(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "connected": self.http_status is not None,
            "http_status": self.http_status,
            "latency_ms": self.latency_ms,
            "transport_error": self.transport_error,
            "protocol_error": self.protocol_error,
        }


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    token: str | None = None,
    body: dict[str, Any] | None = None,
    registry: bool = False,
) -> Exchange:
    """Measure time to response headers and decode JSON independently."""
    result = Exchange(url)
    headers = {"Accept": f"{A2A_MEDIA_TYPE}, application/json, application/problem+json"}
    if not registry:
        headers["A2A-Version"] = A2A_VERSION
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = A2A_MEDIA_TYPE

    started = perf_counter()
    try:
        with client.stream(method, url, headers=headers, json=body) as response:
            result.http_status = status = response.status_code
            result.latency_ms = round((perf_counter() - started) * 1000, 2)
            media_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            if status in {401, 403}:
                result.error = AuthError(
                    f"Agent request was denied (HTTP {status}).", hint=RENEW_TOKEN_HINT
                )
            elif registry and status in {404, 405, 501}:
                result.error = MeshError(
                    f"Gateway does not expose GET /api/agents (HTTP {status}).",
                    hint="Use an agent URL or saved profile with `mesh agents inspect`.",
                )
            elif 300 <= status < 400:
                result.invalid_protocol(f"Unexpected redirect (HTTP {status}). Use the final URL.")
            elif media_type == "application/problem+json":
                try:
                    response.read()
                    problem = response.json()
                except (ValueError, RecursionError):
                    problem = None
                title = problem.get("title") if isinstance(problem, dict) else None
                detail = f" {title}" if isinstance(title, str) and title else ""
                result.invalid_protocol(f"Agent reported a protocol error (HTTP {status}).{detail}")
            elif not response.is_success:
                result.error = MeshError(f"{method} {url} returned HTTP {status}.")
            elif media_type != "application/json" and not media_type.endswith("+json"):
                result.invalid_protocol("Expected a JSON response from the agent.")
            else:
                try:
                    response.read()
                    result.payload = response.json()
                    json.dumps(result.payload, allow_nan=False)
                except (ValueError, RecursionError):
                    result.payload = None
                    result.invalid_protocol("Agent returned invalid JSON.")
    except httpx.TransportError as exc:
        result.transport_error = (
            "Agent request timed out."
            if isinstance(exc, httpx.TimeoutException)
            else "Could not complete the HTTP exchange with the agent."
        )
        result.error = MeshError(
            result.transport_error, hint="Check the URL and network connection."
        )
    except httpx.DecodingError:
        result.invalid_protocol("Could not decode the agent's HTTP response body.")
    return result


def inspect_card(client: httpx.Client, card_url: str) -> tuple[Exchange, str | None]:
    """Read a public card and select its first usable A2A 1.0 HTTP+JSON interface."""
    result = request_json(client, "GET", card_url)
    if result.error is not None:
        return result, None

    card = result.payload
    if (
        not isinstance(card, dict)
        or not isinstance(card.get("name"), str)
        or not card["name"].strip()
        or not isinstance(card.get("capabilities"), dict)
        or not isinstance(card.get("supportedInterfaces"), list)
    ):
        result.invalid_protocol(
            "Invalid A2A Agent Card. Expected name, capabilities, and supportedInterfaces."
        )
        return result, None

    insecure_interface = False
    for interface in card["supportedInterfaces"]:
        if (
            isinstance(interface, dict)
            and interface.get("protocolBinding") == "HTTP+JSON"
            and interface.get("protocolVersion") == A2A_VERSION
            and isinstance(interface.get("url"), str)
        ):
            try:
                return result, normalize_agent_url(interface["url"])
            except UsageError:
                insecure_interface = True
    if insecure_interface:
        result.invalid_protocol(
            "The A2A 1.0 HTTP+JSON interface must advertise a valid HTTPS or loopback URL."
        )
    else:
        result.invalid_protocol("The card does not advertise an A2A 1.0 HTTP+JSON interface.")
    return result, None


def send_message(
    client: httpx.Client, endpoint: str, text: str, token: str | None
) -> tuple[Exchange, list[dict[str, Any]]]:
    """Send one user text part and validate the direct reply's parts."""
    body = {"message": {"messageId": uuid4().hex, "role": "ROLE_USER", "parts": [{"text": text}]}}
    result = request_json(client, "POST", endpoint, token=token, body=body)
    if result.error is not None:
        return result, []

    payload = result.payload
    message = payload.get("message") if isinstance(payload, dict) else None
    parts = message.get("parts") if isinstance(message, dict) else None
    if not isinstance(parts, list) or not parts or message.get("role") != "ROLE_AGENT":
        result.invalid_protocol("Expected an A2A agent message with reply parts.")
        return result, []

    for part in parts:
        if not isinstance(part, dict) or not (
            isinstance(part.get("text"), str)
            and "data" not in part
            or "data" in part
            and "text" not in part
        ):
            result.invalid_protocol("Expected a text or data part in the A2A agent reply.")
            return result, []
    return result, parts
