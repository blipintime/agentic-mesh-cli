"""Authentication commands: `mesh login`, `mesh whoami`, and `mesh logout`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

import typer

from agentic_mesh_cli.client.gateway import GatewayClient
from agentic_mesh_cli.core.config import load_env_settings, resolve_target
from agentic_mesh_cli.core.credentials import (
    delete_credential,
    load_credential,
    store_credential,
)
from agentic_mesh_cli.core.errors import AuthError, MeshError, raise_as_exit
from agentic_mesh_cli.ui.console import OutputContext


def _get_ctx(ctx: typer.Context) -> OutputContext:
    if isinstance(ctx.obj, OutputContext):
        return ctx.obj
    return OutputContext()


def _format_expiry(expires_at: float | None) -> str | None:
    if expires_at is None:
        return None
    return datetime.fromtimestamp(expires_at, tz=UTC).isoformat()


def login_command(
    ctx: typer.Context,
    profile: Annotated[
        str | None,
        typer.Option("--profile", "-p", help="Profile to authenticate."),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option("--url", help="Explicit gateway URL override."),
    ] = None,
    username: Annotated[
        str | None,
        typer.Option("--username", "-u", help="Username (prompted if omitted)."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Authenticate against a gateway and store the bearer token in the OS keyring."""
    out = _get_ctx(ctx)
    if json_output:
        out.json_output = True

    selected_profile = profile if profile is not None else out.profile
    try:
        target = resolve_target(profile=selected_profile, url=url)

        resolved_username = username if username is not None else typer.prompt("Username")
        password = typer.prompt("Password", hide_input=True)

        with GatewayClient(target.url) as client:
            login_res = client.login(resolved_username, password)

        expires_at = store_credential(
            target.profile,
            target.url,
            login_res.access_token,
            token_type=login_res.token_type,
            expires_in=login_res.expires_in,
        )
    except MeshError as exc:
        raise_as_exit(exc, out)
        return

    result = {
        "authenticated": True,
        "profile": target.profile,
        "url": target.url,
        "url_source": target.url_source,
        "credential_store": "keyring",
        "expires_at": _format_expiry(expires_at),
    }
    if out.json_output:
        out.emit_json(result)
    else:
        expiry_note = f" (expires {result['expires_at']})" if result["expires_at"] else ""
        out.stdout.print(
            f"Logged in to profile [bold]{target.profile}[/bold] ({target.url}){expiry_note}."
        )


def whoami_command(
    ctx: typer.Context,
    profile: Annotated[
        str | None,
        typer.Option("--profile", "-p", help="Profile to inspect."),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option("--url", help="Explicit gateway URL override."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Show active profile, URL, credential source, expiry, and server verification status."""
    out = _get_ctx(ctx)
    if json_output:
        out.json_output = True

    selected_profile = profile if profile is not None else out.profile
    env = load_env_settings()
    try:
        target = resolve_target(profile=selected_profile, url=url, env=env)
    except MeshError as exc:
        raise_as_exit(exc, out)
        return

    credential_source: str | None = None
    token: str | None = None
    expires_at: float | None = None
    expired = False

    if env.access_token:
        credential_source = "env:AGENTIC_MESH_ACCESS_TOKEN"
        token = env.access_token
    else:
        stored = load_credential(target.profile, target.url)
        if stored is not None:
            credential_source = "keyring"
            token = stored.access_token
            expires_at = stored.expires_at
            expired = stored.is_expired()

    if token is None:
        result = {
            "profile": target.profile,
            "url": target.url,
            "url_source": target.url_source,
            "credential_source": None,
            "expires_at": None,
            "verified": False,
        }
        if out.json_output:
            out.emit_json(result)
            raise typer.Exit(4)
        raise_as_exit(
            AuthError(
                f"No credentials configured for profile {target.profile!r} ({target.url}).",
                hint="Run `mesh login` or set AGENTIC_MESH_ACCESS_TOKEN.",
            ),
            out,
        )
        return

    if expired:
        result = {
            "profile": target.profile,
            "url": target.url,
            "url_source": target.url_source,
            "credential_source": credential_source,
            "expires_at": _format_expiry(expires_at),
            "expired": True,
            "verified": False,
        }
        if out.json_output:
            out.emit_json(result)
            raise typer.Exit(4)
        raise_as_exit(
            AuthError(
                f"Stored token for profile {target.profile!r} expired at {result['expires_at']}.",
                hint="Run `mesh login` to renew your token.",
            ),
            out,
        )
        return

    try:
        with GatewayClient(target.url) as client:
            status = client.check_session(token)
    except MeshError as exc:
        raise_as_exit(exc, out)
        return

    result = {
        "profile": target.profile,
        "url": target.url,
        "url_source": target.url_source,
        "credential_source": credential_source,
        "expires_at": _format_expiry(expires_at),
        "verified": status.logged_in,
    }
    if out.json_output:
        out.emit_json(result)
        return

    out.stdout.print(f"Profile: {target.profile}")
    out.stdout.print(f"URL: {target.url} ({target.url_source})")
    out.stdout.print(f"Credential source: {credential_source}")
    out.stdout.print(f"Expires at: {result['expires_at'] or 'unknown'}")
    out.stdout.print(f"Verified by server: {'yes' if status.logged_in else 'no'}")


def logout_command(
    ctx: typer.Context,
    profile: Annotated[
        str | None,
        typer.Option("--profile", "-p", help="Profile to log out."),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option("--url", help="Explicit gateway URL override."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Remove locally stored credentials for a profile and warn about env overrides."""
    out = _get_ctx(ctx)
    if json_output:
        out.json_output = True

    selected_profile = profile if profile is not None else out.profile
    env = load_env_settings()
    try:
        target = resolve_target(profile=selected_profile, url=url, env=env)
        removed = delete_credential(target.profile, target.url)
    except MeshError as exc:
        raise_as_exit(exc, out)
        return
    env_override = bool(env.access_token)

    result = {
        "profile": target.profile,
        "url": target.url,
        "removed": removed,
        "env_override": env_override,
    }
    if out.json_output:
        out.emit_json(result)
        if env_override:
            out.warn(
                "AGENTIC_MESH_ACCESS_TOKEN is still set in your environment "
                "and will override keyring credentials until unset."
            )
        return

    if removed:
        out.stdout.print(f"Removed stored credentials for profile [bold]{target.profile}[/bold].")
    else:
        out.stdout.print(f"No stored credentials found for profile [bold]{target.profile}[/bold].")

    if env_override:
        out.warn(
            "AGENTIC_MESH_ACCESS_TOKEN is still set in your environment "
            "and will continue to be used until unset."
        )
