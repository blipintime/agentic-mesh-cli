"""Error hierarchy and exit code definitions for the Agentic Mesh CLI."""

from enum import IntEnum


class ExitCode(IntEnum):
    """Documented CLI exit codes."""

    SUCCESS = 0
    OPERATIONAL_ERROR = 1
    USAGE_ERROR = 2
    EVAL_THRESHOLD_FAILED = 3
    AUTH_ERROR = 4
    INTERRUPTED = 130


class MeshError(Exception):
    """Base error mapped to a CLI exit code."""

    exit_code: ExitCode = ExitCode.OPERATIONAL_ERROR

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class UsageError(MeshError):
    """Invalid CLI arguments, configuration values, or input payloads."""

    exit_code = ExitCode.USAGE_ERROR


class AuthError(MeshError):
    """Authentication or authorization failure (e.g., missing/expired token, HTTP 401)."""

    exit_code = ExitCode.AUTH_ERROR


class EvalThresholdError(MeshError):
    """Evaluation run failed configured CI thresholds."""

    exit_code = ExitCode.EVAL_THRESHOLD_FAILED


class InterruptedError(MeshError):
    """Execution interrupted by the user (SIGINT / Ctrl+C)."""

    exit_code = ExitCode.INTERRUPTED


def raise_as_exit(exc: MeshError, out: object | None = None) -> None:
    """Emit a MeshError to stderr and raise typer.Exit with its mapped exit code."""
    import typer

    from agentic_mesh_cli.ui.console import OutputContext

    console = out if isinstance(out, OutputContext) else OutputContext()
    console.error(exc.message, hint=exc.hint)
    raise typer.Exit(int(exc.exit_code))
