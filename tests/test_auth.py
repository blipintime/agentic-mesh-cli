"""Offline tests for login, whoami, logout, keyring isolation, redirects, and 401 handling."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from agentic_mesh_cli.cli import app
from agentic_mesh_cli.client.gateway import GatewayClient
from agentic_mesh_cli.core import credentials
from agentic_mesh_cli.core.errors import ExitCode, MeshError

runner = CliRunner()


class MemoryKeyring:
    """Simple in-memory keyring double for offline tests."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        self.store.pop((service, username), None)


@pytest.fixture()
def env_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryKeyring:
    config_file = tmp_path / "config.json"
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(config_file))
    monkeypatch.delenv("AGENTIC_MESH_API_URL", raising=False)
    monkeypatch.delenv("AGENTIC_MESH_ACCESS_TOKEN", raising=False)

    mem = MemoryKeyring()
    monkeypatch.setattr(credentials.keyring, "set_password", mem.set_password)
    monkeypatch.setattr(credentials.keyring, "get_password", mem.get_password)
    monkeypatch.setattr(credentials.keyring, "delete_password", mem.delete_password)
    return mem


@respx.mock
def test_login_stores_token_never_password_or_prints_token(env_setup: MemoryKeyring) -> None:
    runner.invoke(app, ["config", "add", "local", "--url", "http://127.0.0.1:8000"])
    secret_token = "9999999999.abcdef1234567890.deadbeef"
    route = respx.post("http://127.0.0.1:8000/api/fe_login").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": secret_token, "token_type": "bearer", "expires_in": 3600},
        )
    )

    result = runner.invoke(
        app,
        ["login", "--json"],
        input="alice\nsuper-secret-password\n",
    )
    assert result.exit_code == 0
    assert route.called
    sent_body = json.loads(route.calls[0].request.content)
    assert sent_body == {"fe_username": "alice", "fe_password": "super-secret-password"}

    # Token and password must never appear in CLI output.
    assert secret_token not in result.stdout
    assert "super-secret-password" not in result.stdout

    # Password must never be stored in keyring.
    stored_values = list(env_setup.store.values())
    assert len(stored_values) == 1
    assert "super-secret-password" not in stored_values[0]
    assert secret_token in stored_values[0]


@respx.mock
def test_profile_and_url_isolation(env_setup: MemoryKeyring) -> None:
    runner.invoke(app, ["config", "add", "local", "--url", "http://127.0.0.1:8000"])
    runner.invoke(app, ["config", "add", "staging", "--url", "https://staging.example.com"])

    credentials.store_credential("local", "http://127.0.0.1:8000", "local-token", expires_in=3600)
    respx.get("https://staging.example.com/api/fe_session").mock(
        return_value=httpx.Response(200, json={"logged_in": True})
    )

    # Switching to staging must NOT send local's token.
    result = runner.invoke(app, ["--profile", "staging", "whoami", "--json"])
    assert result.exit_code == ExitCode.AUTH_ERROR
    assert json.loads(result.stdout)["credential_source"] is None


@respx.mock
def test_redirect_refused_to_protect_token() -> None:
    route = respx.get("https://api.example.com/api/fe_session").mock(
        return_value=httpx.Response(302, headers={"Location": "https://other.example.com/steal"})
    )
    with (
        GatewayClient("https://api.example.com") as client,
        pytest.raises(MeshError, match="redirect"),
    ):
        client.check_session("my-token")
    assert route.called


@respx.mock
def test_whoami_with_keyring_env_and_expired(
    env_setup: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner.invoke(
        app, ["config", "add", "staging", "--url", "https://staging.example.com/mypythonapp"]
    )
    session_route = respx.get("https://staging.example.com/mypythonapp/api/fe_session").mock(
        return_value=httpx.Response(200, json={"logged_in": True})
    )

    # Keyring token
    credentials.store_credential(
        "staging",
        "https://staging.example.com/mypythonapp",
        "keyring-token",
        expires_in=3600,
    )
    res_keyring = runner.invoke(app, ["whoami", "--json"])
    assert res_keyring.exit_code == 0
    payload = json.loads(res_keyring.stdout)
    assert payload["credential_source"] == "keyring"
    assert payload["verified"] is True
    assert session_route.calls[-1].request.headers["Authorization"] == "Bearer keyring-token"

    # Expired keyring token
    credentials.store_credential(
        "staging",
        "https://staging.example.com/mypythonapp",
        "expired-token",
        expires_in=-10,
        now=time.time(),
    )
    res_expired = runner.invoke(app, ["whoami", "--json"])
    assert res_expired.exit_code == ExitCode.AUTH_ERROR
    assert json.loads(res_expired.stdout)["expired"] is True

    # Environment variable override (CI mode, no prompting)
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "ci-env-token")
    res_env = runner.invoke(app, ["whoami", "--json"])
    assert res_env.exit_code == 0
    env_payload = json.loads(res_env.stdout)
    assert env_payload["credential_source"] == "env:AGENTIC_MESH_ACCESS_TOKEN"
    assert session_route.calls[-1].request.headers["Authorization"] == "Bearer ci-env-token"


@respx.mock
def test_whoami_401_exits_with_code_4(
    env_setup: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner.invoke(app, ["config", "add", "local", "--url", "http://127.0.0.1:8000"])
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "bad-token")
    respx.get("http://127.0.0.1:8000/api/fe_session").mock(return_value=httpx.Response(401))

    result = runner.invoke(app, ["whoami"])
    assert result.exit_code == ExitCode.AUTH_ERROR


def test_logout_removes_keyring_and_warns_env_override(
    env_setup: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner.invoke(app, ["config", "add", "local", "--url", "http://127.0.0.1:8000"])
    credentials.store_credential("local", "http://127.0.0.1:8000", "tok", expires_in=3600)
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "env-tok")

    result = runner.invoke(app, ["logout", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["removed"] is True
    assert data["env_override"] is True
    assert credentials.load_credential("local", "http://127.0.0.1:8000") is None
