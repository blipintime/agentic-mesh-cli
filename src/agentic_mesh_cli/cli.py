"""Root Typer application entry point for `mesh`."""

from __future__ import annotations

import sys
from typing import Annotated

import typer

from agentic_mesh_cli import __version__
from agentic_mesh_cli.commands.agents import agents_app
from agentic_mesh_cli.commands.ask import ask_command
from agentic_mesh_cli.commands.auth import login_command, logout_command, whoami_command
from agentic_mesh_cli.commands.config import config_app, use_profile
from agentic_mesh_cli.commands.eval import eval_app
from agentic_mesh_cli.commands.invoke import invoke_command
from agentic_mesh_cli.core.errors import ExitCode, MeshError
from agentic_mesh_cli.ui.console import OutputContext

app = typer.Typer(
    name="mesh",
    help="Command-line client for Agentic Mesh API and Frontend services.",
    no_args_is_help=True,
    add_completion=True,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"mesh {__version__}")
        raise typer.Exit(ExitCode.SUCCESS)


@app.callback()
def main_callback(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
    profile: Annotated[
        str | None,
        typer.Option("--profile", "-p", help="Profile name to use."),
    ] = None,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", "-q", help="Suppress non-essential diagnostic output."),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable verbose diagnostic output on stderr."),
    ] = False,
    no_color: Annotated[
        bool,
        typer.Option("--no-color", help="Disable ANSI color output."),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit a single parseable JSON document to stdout."),
    ] = False,
) -> None:
    """Agentic Mesh CLI."""
    _ = version
    ctx.obj = OutputContext(
        quiet=quiet,
        verbose=verbose,
        no_color=no_color,
        json_output=json_output,
        profile=profile,
    )


app.add_typer(config_app, name="config")
app.add_typer(agents_app, name="agents")
app.add_typer(eval_app, name="eval")
app.command("use", help="Set the active default profile.")(use_profile)
app.command("login", help="Authenticate and store a bearer token in the OS keyring.")(login_command)
app.command("whoami", help="Show active profile, URL, credential source, and verification status.")(
    whoami_command
)
app.command("logout", help="Remove locally stored credentials for a profile.")(logout_command)
app.command("invoke", epilog="Example: mesh invoke monthly.report --json")(invoke_command)
app.command("ask", epilog='Example: mesh ask "How does retrieval work?" --stream')(ask_command)


def run() -> None:
    """Execute the CLI with structured error and interrupt handling."""
    out = OutputContext()
    try:
        app(standalone_mode=False)
    except typer.Exit as exc:
        raise SystemExit(exc.exit_code) from None
    except KeyboardInterrupt:
        out.error("Interrupted.")
        raise SystemExit(ExitCode.INTERRUPTED) from None
    except MeshError as exc:
        out.error(exc.message, hint=exc.hint)
        raise SystemExit(int(exc.exit_code)) from None


if __name__ == "__main__":
    sys.exit(run())
