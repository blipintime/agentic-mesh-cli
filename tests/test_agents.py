"""Offline tests for A2A discovery, metadata validation, and message exchange."""

import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest
import respx
from typer.testing import CliRunner

from agentic_mesh_cli.cli import app
from agentic_mesh_cli.core import credentials
from agentic_mesh_cli.core.errors import ExitCode

runner = CliRunner()
GATEWAY = "https://gateway.example/mesh"
PEER = "https://peer.example"
CARD_PATH = "/.well-known/agent-card.json"


def agent_card(base: str) -> dict:
    return {
        "name": "Sample agent",
        "version": "0.9.0",
        "capabilities": {"streaming": False},
        "supportedInterfaces": [
            {"protocolBinding": "JSONRPC", "protocolVersion": "1.0", "url": f"{base}/rpc"},
            {"protocolBinding": "HTTP+JSON", "protocolVersion": "1.0", "url": f"{base}/a2a"},
        ],
    }


def reply(part: dict) -> dict:
    return {"message": {"messageId": "reply", "role": "ROLE_AGENT", "parts": [part]}}


@pytest.fixture(autouse=True)
def isolate_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(tmp_path / "mesh.json"))
    monkeypatch.setenv("AGENTIC_MESH_API_URL", GATEWAY)
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "gateway-token")
    monkeypatch.setattr(credentials.keyring, "get_password", lambda *_: None)


@respx.mock
def test_inspect_and_validate_only_fetch_card() -> None:
    card = agent_card(GATEWAY)
    route = respx.get(f"{GATEWAY}{CARD_PATH}").respond(json=card)
    added = runner.invoke(app, ["config", "add", "reference-agent", "--url", GATEWAY])
    assert added.exit_code == ExitCode.SUCCESS, added.output

    inspect = runner.invoke(app, ["--json", "agents", "inspect", f"{GATEWAY}{CARD_PATH}"])
    validate = runner.invoke(app, ["agents", "validate", "reference-agent", "--json"])

    assert inspect.exit_code == validate.exit_code == ExitCode.SUCCESS
    assert json.loads(inspect.stdout)["card"] == card
    validation = json.loads(validate.stdout)
    assert validation["valid"] is True
    assert validation["interface_url"] == f"{GATEWAY}/a2a"
    assert len(respx.calls) == route.call_count == 2
    assert all("Authorization" not in call.request.headers for call in route.calls)


@respx.mock
def test_send_text_and_data_with_unique_message_ids() -> None:
    respx.get(f"{GATEWAY}{CARD_PATH}").respond(json=agent_card(GATEWAY))
    report = reply({"data": {"total_revenue": 13_888}})
    route = respx.post(f"{GATEWAY}/a2a/message:send").mock(
        side_effect=[
            httpx.Response(200, json=reply({"text": "otter"})),
            httpx.Response(200, json=report),
        ]
    )

    text = runner.invoke(app, ["agents", "send", GATEWAY, "Pick an animal"])
    data = runner.invoke(app, ["agents", "send", GATEWAY, "monthly.report", "--json"])

    assert text.exit_code == data.exit_code == ExitCode.SUCCESS
    assert text.stdout == "otter\n"
    assert json.loads(data.stdout)["response"] == report
    ids = set()
    for call, expected in zip(route.calls, ["Pick an animal", "monthly.report"], strict=True):
        assert call.request.headers["Authorization"] == "Bearer gateway-token"
        assert call.request.headers["A2A-Version"] == "1.0"
        assert call.request.headers["Content-Type"] == "application/a2a+json"
        message = json.loads(call.request.content)["message"]
        assert message["role"] == "ROLE_USER"
        assert message["parts"] == [{"text": expected}]
        ids.add(UUID(message["messageId"]))
    assert len(ids) == 2


@pytest.mark.parametrize("with_peer_token", [True, False])
@respx.mock
def test_send_uses_only_destination_credentials(monkeypatch, with_peer_token: bool) -> None:
    account = credentials.credential_account("default", PEER)
    monkeypatch.setattr(
        credentials.keyring,
        "get_password",
        lambda service, name: (
            '{"access_token":"peer-token"}' if with_peer_token and name == account else None
        ),
    )
    card = respx.get(f"{PEER}{CARD_PATH}").respond(json=agent_card(PEER))
    post = respx.post(f"{PEER}/a2a/message:send").respond(json=reply({"data": {"ok": True}}))

    result = runner.invoke(app, ["agents", "send", PEER, "Hello"])

    assert result.exit_code == ExitCode.SUCCESS, result.output
    assert json.loads(result.stdout) == {"ok": True}
    assert "Authorization" not in card.calls.last.request.headers
    expected = "Bearer peer-token" if with_peer_token else None
    assert post.calls.last.request.headers.get("Authorization") == expected


@pytest.mark.parametrize("remote", [PEER, "https://gateway.example:8443/mesh"])
@respx.mock
def test_send_rejects_card_advertising_another_origin(remote: str) -> None:
    respx.get(f"{GATEWAY}{CARD_PATH}").respond(json=agent_card(remote))

    result = runner.invoke(app, ["agents", "send", GATEWAY, "Hello", "--json"])

    assert result.exit_code == ExitCode.OPERATIONAL_ERROR, result.output
    assert "different origin" in json.loads(result.stdout)["protocol_error"]
    assert len(respx.calls) == 1


@respx.mock
def test_send_does_not_follow_redirect_or_forward_credentials() -> None:
    respx.get(f"{GATEWAY}{CARD_PATH}").respond(json=agent_card(GATEWAY))
    respx.post(f"{GATEWAY}/a2a/message:send").respond(307, headers={"Location": PEER})

    result = runner.invoke(app, ["agents", "send", GATEWAY, "Hello", "--json"])

    assert result.exit_code == ExitCode.OPERATIONAL_ERROR, result.output
    report = json.loads(result.stdout)
    assert report["http_status"] == 307
    assert "redirect" in report["protocol_error"]
    assert len(respx.calls) == 2


@pytest.mark.parametrize(
    ("response", "connected", "status", "protocol_error"),
    [
        (httpx.Response(200, json=agent_card(GATEWAY)), True, 200, False),
        (httpx.Response(200, json={"capabilities": {}}), True, 200, True),
        (
            httpx.Response(200, headers={"Content-Type": "application/json"}, text="broken"),
            True,
            200,
            True,
        ),
        (
            httpx.Response(200, headers={"Content-Type": "application/json"}, text='{"x":NaN}'),
            True,
            200,
            True,
        ),
        (httpx.Response(503), True, 503, False),
        (httpx.ConnectError("offline"), False, None, False),
    ],
)
@respx.mock
def test_ping_distinguishes_transport_http_and_protocol(
    response: httpx.Response | httpx.ConnectError,
    connected: bool,
    status: int | None,
    protocol_error: bool,
) -> None:
    route = respx.get(f"{GATEWAY}{CARD_PATH}")
    if isinstance(response, httpx.Response):
        route.return_value = response
    else:
        route.side_effect = response

    result = runner.invoke(app, ["agents", "--json", "ping", GATEWAY])

    assert result.exit_code == (ExitCode.SUCCESS if status == 200 and not protocol_error else 1)
    report = json.loads(result.stdout)
    assert report["connected"] is connected
    assert report["http_status"] == status
    assert (report["latency_ms"] is not None) is connected
    assert (report["transport_error"] is not None) is not connected
    assert (report["protocol_error"] is not None) is protocol_error


@respx.mock
def test_validate_rejects_unsupported_version() -> None:
    card = agent_card(PEER)
    card["supportedInterfaces"][1]["protocolVersion"] = "0.3"
    respx.get(f"{PEER}{CARD_PATH}").respond(json=card)

    result = runner.invoke(app, ["agents", "validate", PEER, "--json"])

    assert result.exit_code == ExitCode.OPERATIONAL_ERROR, result.output
    report = json.loads(result.stdout)
    assert report["valid"] is False
    assert "does not advertise" in report["protocol_error"]


@respx.mock
def test_validate_uses_next_interface_when_first_is_insecure() -> None:
    base = "http://127.0.0.1:8000"
    card = agent_card(base)
    card["supportedInterfaces"].insert(
        0, {"protocolBinding": "HTTP+JSON", "protocolVersion": "1.0", "url": "http://peer.example"}
    )
    respx.get(f"{base}{CARD_PATH}").respond(json=card)

    result = runner.invoke(app, ["agents", "validate", base, "--json"])

    assert result.exit_code == ExitCode.SUCCESS, result.output
    assert json.loads(result.stdout)["interface_url"] == f"{base}/a2a"


@respx.mock
def test_send_reports_protocol_problem_from_gateway() -> None:
    respx.get(f"{GATEWAY}{CARD_PATH}").respond(json=agent_card(GATEWAY))
    respx.post(f"{GATEWAY}/a2a/message:send").respond(
        400,
        headers={"Content-Type": "application/problem+json"},
        json={"title": "Protocol Version Not Supported"},
    )

    result = runner.invoke(app, ["agents", "send", GATEWAY, "Hello", "--json"])

    assert result.exit_code == ExitCode.OPERATIONAL_ERROR, result.output
    report = json.loads(result.stdout)
    assert report["connected"] is True
    assert report["http_status"] == 400
    assert "Protocol Version Not Supported" in report["protocol_error"]


@respx.mock
def test_send_auth_failure_has_exit_code_four() -> None:
    respx.get(f"{GATEWAY}{CARD_PATH}").respond(json=agent_card(GATEWAY))
    respx.post(f"{GATEWAY}/a2a/message:send").respond(401)
    result = runner.invoke(app, ["agents", "send", GATEWAY, "Hello", "--json"])
    assert result.exit_code == ExitCode.AUTH_ERROR
    assert json.loads(result.stdout)["http_status"] == 401
    assert "mesh login" in result.stderr


@pytest.mark.parametrize("status", [404, 405, 501])
@respx.mock
def test_list_reports_unavailable_registry(status: int) -> None:
    route = respx.get(f"{GATEWAY}/api/agents").respond(status)

    result = runner.invoke(app, ["agents", "list", "--json"])

    assert result.exit_code == ExitCode.OPERATIONAL_ERROR, result.output
    assert "does not expose GET /api/agents" in json.loads(result.stdout)["error"]
    assert "does not expose GET /api/agents" in result.stderr
    assert route.call_count == 1


@respx.mock
def test_list_returns_gateway_results_when_available() -> None:
    payload = {"agents": [{"id": "peer", "url": PEER}]}
    respx.get(f"{GATEWAY}/api/agents").respond(json=payload)

    result = runner.invoke(app, ["agents", "list", "--json"])

    assert result.exit_code == ExitCode.SUCCESS
    assert json.loads(result.stdout) == payload


@respx.mock
def test_non_loopback_http_is_rejected() -> None:
    result = runner.invoke(app, ["agents", "inspect", "http://peer.example"])
    assert result.exit_code == ExitCode.USAGE_ERROR
    assert "HTTPS is required" in result.stderr
    assert not respx.calls
