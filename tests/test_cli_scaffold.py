"""Tests for Step 1: CLI scaffold, help, version, exit codes, and output separation."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from agentic_mesh_cli import __version__
from agentic_mesh_cli.cli import app
from agentic_mesh_cli.core.errors import (
    AuthError,
    EvalThresholdError,
    ExitCode,
    InterruptedError,
    MeshError,
    UsageError,
)
from agentic_mesh_cli.ui.console import OutputContext

runner = CliRunner()


def test_help_flag() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Agentic Mesh" in result.stdout
    assert "config" in result.stdout
    assert "login" in result.stdout
    assert "whoami" in result.stdout
    assert "logout" in result.stdout


def test_no_args_shows_help() -> None:
    result = runner.invoke(app, [])
    # Typer's no_args_is_help prints usage and exits with 0 or 2 depending on Click version.
    assert "Usage:" in result.output
    assert "config" in result.output


def test_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"mesh {__version__}" in result.stdout


def test_exit_code_mapping() -> None:
    assert MeshError("boom").exit_code == ExitCode.OPERATIONAL_ERROR == 1
    assert UsageError("bad arg").exit_code == ExitCode.USAGE_ERROR == 2
    assert EvalThresholdError("missed").exit_code == ExitCode.EVAL_THRESHOLD_FAILED == 3
    assert AuthError("unauth").exit_code == ExitCode.AUTH_ERROR == 4
    assert InterruptedError("stop").exit_code == ExitCode.INTERRUPTED == 130


def test_stdout_stderr_separation(capsys) -> None:
    out = OutputContext(json_output=True)
    out.info("this diagnostic should be suppressed in json mode")
    out.emit_json({"ok": True})
    out.error("something failed", hint="try again")

    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"ok": True}
    assert json.loads(captured.err) == {"error": "something failed", "hint": "try again"}
