"""Offline tests for the mesh invoke command and gateway contract."""

import json
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from agentic_mesh_cli.cli import app
from agentic_mesh_cli.core import credentials
from agentic_mesh_cli.core.errors import ExitCode

runner = CliRunner()
INVOKE_URL = "http://127.0.0.1:8000/api/invoke"
SERVICE = "new.gateway_service"
ENVELOPE = {"service": SERVICE, "output": {"answer": "Tokyo"}, "metadata": {"trace_id": "t1"}}


@pytest.fixture(autouse=True)
def invoke_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(tmp_path / "mesh.json"))
    monkeypatch.delenv("AGENTIC_MESH_API_URL", raising=False)
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "ci-token")


@pytest.mark.parametrize("mode", [None, "--input", "--file", "--stdin"])
@respx.mock
def test_input_modes(mode: str | None, tmp_path: Path) -> None:
    request = tmp_path / "request.json"
    inputs = {"query": "Explain RAG in 日本語", "options": [True, None, {"level": 2}]}
    raw = json.dumps(inputs, ensure_ascii=False)
    request.write_text(raw, encoding="utf-8")
    args = {
        None: [],
        "--input": ["--input", raw],
        "--file": ["--file", str(request)],
        "--stdin": ["--stdin"],
    }
    route = respx.post(INVOKE_URL).respond(json=ENVELOPE)

    result = runner.invoke(
        app, ["invoke", SERVICE, *args[mode]], input=raw if mode == "--stdin" else None
    )

    assert result.exit_code == ExitCode.SUCCESS, result.output
    assert json.loads(result.stdout) == ENVELOPE["output"]
    assert result.stderr == ""
    assert route.call_count == 1
    sent = route.calls.last.request
    assert sent.headers["authorization"] == "Bearer ci-token"
    assert sent.headers["content-type"] == "application/json"
    assert json.loads(sent.content) == {"service": SERVICE, "input": inputs if mode else {}}


@pytest.mark.parametrize(
    "args",
    [
        ["--input", "", "--stdin"],
        ["--input", "{}", "--file", "does-not-exist.json"],
        ["--file", "does-not-exist.json", "--stdin"],
    ],
)
@respx.mock(assert_all_called=False)
def test_input_modes_are_mutually_exclusive(args: list[str]) -> None:
    result = runner.invoke(app, ["invoke", SERVICE, *args])

    assert result.exit_code == ExitCode.USAGE_ERROR
    assert "at most one" in result.stderr
    assert result.stdout == ""
    assert not respx.calls


@pytest.mark.parametrize("raw", ["", "{", "[]", '"query"', "42", "true", "null", '{"x":NaN}'])
@respx.mock(assert_all_called=False)
def test_invalid_input_rejected_locally(raw: str) -> None:
    result = runner.invoke(app, ["invoke", SERVICE, "--input", raw])

    assert result.exit_code == ExitCode.USAGE_ERROR
    assert "JSON" in result.stderr
    assert result.stdout == ""
    assert not respx.calls


@pytest.mark.parametrize("global_options", [True, False])
@respx.mock
def test_json_and_profile_options(global_options: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    gateway = "https://staging.example.com/mesh"
    config = runner.invoke(app, ["config", "add", "staging", "--url", gateway])
    assert config.exit_code == ExitCode.SUCCESS
    monkeypatch.delenv("AGENTIC_MESH_ACCESS_TOKEN")
    account = credentials.credential_account("staging", gateway)

    def get_password(service: str, username: str) -> str | None:
        assert service == credentials.KEYRING_SERVICE
        return '{"access_token":"staging-token"}' if username == account else None

    monkeypatch.setattr(credentials.keyring, "get_password", get_password)
    route = respx.post(f"{gateway}/api/invoke").respond(json=ENVELOPE)
    options = ["--profile", "staging", "--json"]
    command = ["invoke", SERVICE]
    args = [*options, *command] if global_options else [*command, *options]

    result = runner.invoke(app, ["--verbose", *args])

    assert result.exit_code == ExitCode.SUCCESS, result.output
    assert json.loads(result.stdout) == ENVELOPE
    assert "Invoking" in result.stderr
    assert "staging-token" not in result.output
    assert route.calls.last.request.headers["authorization"] == "Bearer staging-token"


@pytest.mark.parametrize(
    ("status", "body", "code", "message", "hint"),
    [
        (401, {"detail": "Login required"}, ExitCode.AUTH_ERROR, "Token rejected", "mesh login"),
        (
            404,
            {"detail": "Unknown service"},
            ExitCode.OPERATIONAL_ERROR,
            "Unknown service",
            "enabled",
        ),
        (
            422,
            {"detail": [{"loc": ["body", "input", "query"], "msg": "Field required", "input": {}}]},
            ExitCode.OPERATIONAL_ERROR,
            "body.input.query: Field required",
            "required fields",
        ),
        (
            503,
            {"detail": "The LangChain service is unavailable"},
            ExitCode.OPERATIONAL_ERROR,
            "The LangChain service is unavailable",
            "dependencies",
        ),
    ],
)
@respx.mock
def test_gateway_errors(status: int, body: dict, code: ExitCode, message: str, hint: str) -> None:
    respx.post(INVOKE_URL).respond(status, json=body)

    result = runner.invoke(app, ["invoke", SERVICE, "--json"])

    assert result.exit_code == code
    assert result.stdout == ""
    diagnostic = json.loads(result.stderr)
    assert f"HTTP {status}" in diagnostic["error"]
    assert message in diagnostic["error"]
    assert hint in diagnostic["hint"]


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(200, json={"service": SERVICE}), "invalid invocation response"),
        (
            httpx.Response(200, content=f'{{"service":"{SERVICE}","output":NaN}}'),
            "invalid invocation response",
        ),
        (httpx.Response(200, headers={"Content-Type": "text/event-stream"}), "streaming response"),
    ],
)
@respx.mock
def test_unexpected_success_response(response: httpx.Response, message: str) -> None:
    respx.post(INVOKE_URL).mock(return_value=response)

    result = runner.invoke(app, ["invoke", SERVICE])

    assert result.exit_code == ExitCode.OPERATIONAL_ERROR
    assert result.stdout == ""
    assert message in result.stderr
