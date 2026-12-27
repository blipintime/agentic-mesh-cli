"""Command for invoking a gateway service with a JSON object."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.markup import escape

from agentic_mesh_cli.client.gateway import RENEW_TOKEN_HINT, GatewayClient
from agentic_mesh_cli.core.config import load_env_settings, resolve_target
from agentic_mesh_cli.core.credentials import load_credential
from agentic_mesh_cli.core.errors import (
    AuthError,
    InterruptedError,
    MeshError,
    UsageError,
    raise_as_exit,
)
from agentic_mesh_cli.ui.console import OutputContext


def _load_input(inline: str | None, file: Path | None, read_stdin: bool) -> dict[str, Any]:
    if sum((inline is not None, file is not None, read_stdin)) > 1:
        raise UsageError("Use at most one of --input, --file, and --stdin.")

    try:
        if file is not None:
            raw = file.read_text(encoding="utf-8")
        elif read_stdin:
            raw = typer.get_text_stream("stdin").read()
        else:
            raw = inline if inline is not None else "{}"
    except (OSError, UnicodeError) as exc:
        raise UsageError(f"Could not read JSON input: {exc}") from None

    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise UsageError("Input must be a JSON object.")
        # Match HTTPX's UTF-8 request encoding and reject non-finite numbers locally.
        json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except json.JSONDecodeError as exc:
        raise UsageError(f"Invalid JSON input: {exc}") from None
    except (ValueError, RecursionError):
        raise UsageError("Input contains values that cannot be sent as UTF-8 JSON.") from None
    return payload


def invoke_command(
    ctx: typer.Context,
    service: Annotated[str, typer.Argument(help="Gateway service ID, such as animal.name.")],
    inline: Annotated[str | None, typer.Option("--input", help="Inline JSON object.")] = None,
    file: Annotated[Path | None, typer.Option("--file", help="Read a UTF-8 JSON object.")] = None,
    read_stdin: Annotated[
        bool, typer.Option("--stdin", help="Read a JSON object from stdin.")
    ] = False,
    profile: Annotated[
        str | None, typer.Option("--profile", "-p", help="Profile to use for the invocation.")
    ] = None,
    json_output: Annotated[
        bool, typer.Option("--json", help="Emit the complete JSON response envelope.")
    ] = False,
) -> None:
    """Invoke a gateway service. The input defaults to an empty JSON object."""
    out: OutputContext = ctx.obj
    out.json_output = out.json_output or json_output
    try:
        inputs = _load_input(inline, file, read_stdin)
        env = load_env_settings()
        target = resolve_target(profile=profile if profile is not None else out.profile, env=env)

        token = env.access_token
        if not token:
            credential = load_credential(target.profile, target.url)
            if credential is None:
                raise AuthError(
                    f"No credentials configured for profile {target.profile!r}.",
                    hint="Run `mesh login --profile <profile>` or set AGENTIC_MESH_ACCESS_TOKEN.",
                )
            if credential.is_expired():
                raise AuthError(
                    f"Stored token for profile {target.profile!r} has expired.",
                    hint=RENEW_TOKEN_HINT,
                )
            token = credential.access_token

        out.debug(escape(f"Invoking {service!r} on {target.url} (profile {target.profile!r})."))
        with GatewayClient(target.url) as client:
            result = client.invoke(service, inputs, token)
        out.emit_json(result if out.json_output else result["output"])
    except MeshError as exc:
        raise_as_exit(exc, out)
    except KeyboardInterrupt:
        raise_as_exit(InterruptedError("Interrupted."), out)
