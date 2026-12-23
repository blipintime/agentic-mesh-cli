"""Tests for profile management, URL validation, and configuration precedence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentic_mesh_cli.cli import app
from agentic_mesh_cli.core.config import (
    DEFAULT_API_URL,
    EnvSettings,
    MeshConfig,
    ProfileConfig,
    resolve_target,
    validate_and_normalize_url,
)
from agentic_mesh_cli.core.errors import ExitCode, UsageError

runner = CliRunner()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("http://localhost:8000/", "http://localhost:8000"),
        ("http://[::1]:8000/mypythonapp/", "http://[::1]:8000/mypythonapp"),
        ("https://api.example.com", "https://api.example.com"),
        ("https://api.example.com/mypythonapp/", "https://api.example.com/mypythonapp"),
    ],
)
def test_validate_and_normalize_url_accepts_valid(raw: str, expected: str) -> None:
    assert validate_and_normalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "http://api.example.com",
        "ftp://api.example.com",
        "https://user:pass@api.example.com",
        "https://api.example.com?foo=bar",
        "https://api.example.com#section",
        "not-a-url",
    ],
)
def test_validate_and_normalize_url_rejects_invalid(raw: str) -> None:
    with pytest.raises(UsageError):
        validate_and_normalize_url(raw)


def test_precedence_cli_over_env_over_profile_over_default() -> None:
    cfg = MeshConfig(
        active_profile="staging",
        profiles={"staging": ProfileConfig(url="https://staging.example.com")},
    )
    env = EnvSettings(api_url="https://env.example.com")

    assert resolve_target(url="https://cli.example.com", config=cfg, env=env).url == (
        "https://cli.example.com"
    )
    assert resolve_target(config=cfg, env=env).url == "https://env.example.com"
    assert resolve_target(config=cfg, env=EnvSettings()).url == "https://staging.example.com"
    assert resolve_target(config=MeshConfig(), env=EnvSettings()).url == DEFAULT_API_URL


def test_config_crud_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_file = tmp_path / "config.json"
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(config_file))

    r1 = runner.invoke(app, ["config", "add", "local", "--url", "http://127.0.0.1:8000/", "--json"])
    assert r1.exit_code == 0
    assert json.loads(r1.stdout)["url"] == "http://127.0.0.1:8000"
    assert json.loads(r1.stdout)["active"] is True

    r2 = runner.invoke(
        app,
        ["config", "add", "staging", "--url", "https://staging.example.com/mypythonapp/", "--json"],
    )
    assert r2.exit_code == 0
    assert json.loads(r2.stdout)["url"] == "https://staging.example.com/mypythonapp"

    r_list = runner.invoke(app, ["config", "list", "--json"])
    assert r_list.exit_code == 0
    listing = json.loads(r_list.stdout)
    assert listing["active_profile"] == "local"
    assert len(listing["profiles"]) == 2

    r_use = runner.invoke(app, ["use", "staging", "--json"])
    assert r_use.exit_code == 0
    assert json.loads(r_use.stdout)["active_profile"] == "staging"


def test_config_add_rejects_non_loopback_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(tmp_path / "config.json"))
    result = runner.invoke(app, ["config", "add", "prod", "--url", "http://api.example.com"])
    assert result.exit_code == ExitCode.USAGE_ERROR


def test_use_missing_profile_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(tmp_path / "config.json"))
    result = runner.invoke(app, ["use", "nonexistent"])
    assert result.exit_code == ExitCode.USAGE_ERROR
