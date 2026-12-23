"""Profile configuration commands: `mesh config` and `mesh use`."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.table import Table

from agentic_mesh_cli.core.config import (
    ProfileConfig,
    load_config,
    save_config,
    validate_and_normalize_url,
    validate_profile_name,
)
from agentic_mesh_cli.core.errors import UsageError, raise_as_exit
from agentic_mesh_cli.ui.console import OutputContext

config_app = typer.Typer(
    name="config",
    help="Manage named gateway profiles.",
    no_args_is_help=True,
)


def _get_ctx(ctx: typer.Context) -> OutputContext:
    if isinstance(ctx.obj, OutputContext):
        return ctx.obj
    return OutputContext()


@config_app.command("add")
def config_add(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name (e.g., local, staging, production).")],
    url: Annotated[
        str,
        typer.Option("--url", help="Gateway base URL (HTTPS required outside loopback)."),
    ],
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Add or update a gateway profile."""
    out = _get_ctx(ctx)
    if json_output:
        out.json_output = True

    try:
        profile_name = validate_profile_name(name)
        normalized_url = validate_and_normalize_url(url)
    except UsageError as exc:
        raise_as_exit(exc, out)
        return

    cfg = load_config()
    cfg.profiles[profile_name] = ProfileConfig(url=normalized_url)
    if cfg.active_profile is None:
        cfg.active_profile = profile_name
    path = save_config(cfg)

    result = {
        "profile": profile_name,
        "url": normalized_url,
        "active": cfg.active_profile == profile_name,
        "config_file": str(path),
    }
    if out.json_output:
        out.emit_json(result)
    else:
        active_note = " (active)" if result["active"] else ""
        out.stdout.print(
            f"Saved profile [bold]{profile_name}[/bold]{active_note}: {normalized_url}"
        )


@config_app.command("list")
def config_list(
    ctx: typer.Context,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """List saved gateway profiles."""
    out = _get_ctx(ctx)
    if json_output:
        out.json_output = True

    cfg = load_config()
    profiles = [
        {
            "name": name,
            "url": entry.url,
            "active": name == cfg.active_profile,
        }
        for name, entry in sorted(cfg.profiles.items())
    ]

    if out.json_output:
        out.emit_json({"active_profile": cfg.active_profile, "profiles": profiles})
        return

    if not profiles:
        out.stdout.print("No profiles configured. Run `mesh config add local --url ...`.")
        return

    table = Table(title="Profiles")
    table.add_column("Active", justify="center")
    table.add_column("Name", style="bold")
    table.add_column("URL")
    for item in profiles:
        marker = "*" if item["active"] else ""
        table.add_row(marker, item["name"], item["url"])
    out.stdout.print(table)


def use_profile(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Profile name to activate.")],
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Set the active default profile."""
    out = _get_ctx(ctx)
    if json_output:
        out.json_output = True

    try:
        profile_name = validate_profile_name(name)
        cfg = load_config()
        if profile_name not in cfg.profiles:
            raise UsageError(
                f"Profile {profile_name!r} does not exist.",
                hint=f"Run `mesh config add {profile_name} --url <url>` first.",
            )
    except UsageError as exc:
        raise_as_exit(exc, out)
        return

    cfg.active_profile = profile_name
    save_config(cfg)

    result = {
        "active_profile": profile_name,
        "url": cfg.profiles[profile_name].url,
    }
    if out.json_output:
        out.emit_json(result)
    else:
        out.stdout.print(f"Active profile set to [bold]{profile_name}[/bold] ({result['url']}).")
