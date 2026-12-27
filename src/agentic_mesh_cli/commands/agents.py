"""Discover, validate, and contact A2A agents."""

from __future__ import annotations

from typing import Annotated, Any

import httpx
import typer
from rich.markup import escape

from agentic_mesh_cli.client.a2a import (
    Exchange,
    card_location,
    inspect_card,
    normalize_agent_url,
    request_json,
    same_origin,
    send_message,
)
from agentic_mesh_cli.client.gateway import DEFAULT_TIMEOUT_SECONDS
from agentic_mesh_cli.core.config import (
    EnvSettings,
    MeshConfig,
    ResolvedTarget,
    load_config,
    load_env_settings,
    resolve_target,
    validate_profile_name,
)
from agentic_mesh_cli.core.credentials import RENEW_TOKEN_HINT, load_credential
from agentic_mesh_cli.core.errors import (
    AuthError,
    InterruptedError,
    MeshError,
    UsageError,
    raise_as_exit,
)
from agentic_mesh_cli.ui.console import OutputContext

agents_app = typer.Typer(help="Discover and contact A2A agents.", no_args_is_help=True)
Agent = Annotated[str, typer.Argument(help="Agent base URL, card JSON URL, or saved profile name.")]
JsonOutput = Annotated[bool, typer.Option("--json", help="Emit one JSON document.")]


@agents_app.callback()
def agents_options(
    ctx: typer.Context,
    profile: Annotated[
        str | None, typer.Option("--profile", "-p", help="Select a profile.")
    ] = None,
    json_output: JsonOutput = False,
) -> None:
    out: OutputContext = ctx.obj
    if profile is not None:
        out.profile = profile
    out.json_output |= json_output


def _agent_target(
    agent: str, out: OutputContext, config: MeshConfig, env: EnvSettings
) -> ResolvedTarget:
    if "://" in agent:
        return resolve_target(
            profile=out.profile, url=normalize_agent_url(agent), config=config, env=env
        )

    name = validate_profile_name(agent)
    if name not in config.profiles:
        raise UsageError(
            f"No saved agent profile named {name!r}.",
            hint=f"Pass an agent URL or run `mesh config add {name} --url <agent-url>`.",
        )
    return ResolvedTarget(name, normalize_agent_url(config.profiles[name].url), f"profile:{name}")


def _destination_token(
    profile: str, base_url: str, config: MeshConfig, env: EnvSettings
) -> str | None:
    # Bind the environment token independently of the command's explicit destination.
    if env.access_token and base_url == resolve_target(config=config, env=env).url:
        return env.access_token
    credential = load_credential(profile, base_url)
    if credential is None:
        return None
    if credential.is_expired():
        raise AuthError(f"Stored token for profile {profile!r} has expired.", hint=RENEW_TOKEN_HINT)
    return credential.access_token


def _client() -> httpx.Client:
    return httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS, trust_env=False, follow_redirects=False)


def _show_exchange(
    out: OutputContext, result: Exchange, *, details: dict[str, Any] | None = None
) -> None:
    if out.json_output:
        out.emit_json(result.report() | (details or {}))
    else:
        connected = "yes" if result.http_status is not None else "no response"
        out.stdout.print(f"Connected: {connected}")
        if result.http_status is not None:
            out.stdout.print(f"HTTP status: {result.http_status}")
        latency = "unavailable" if result.latency_ms is None else f"{result.latency_ms:g} ms"
        out.stdout.print(f"Latency: {latency}")
        protocol = "error" if result.protocol_error else "no error reported"
        if result.transport_error or (result.error and not result.protocol_error):
            protocol = "unverified"
        out.stdout.print(f"Protocol: {protocol}")


def _agent_command(
    out: OutputContext,
    agent: str,
    *,
    show_card: bool = False,
    validate: bool = False,
    message: str | None = None,
) -> None:
    result: Exchange | None = None
    details: dict[str, Any] = {}
    try:
        config = load_config()
        env = load_env_settings()
        target = _agent_target(agent, out, config, env)
        base_url, card_url = card_location(target.url)
        if message is not None and not message.strip():
            raise UsageError("Supply a non-empty message.")
        out.debug(escape(f"Fetching agent card at {card_url}."))
        with _client() as client:
            result, interface = inspect_card(client, card_url)
            if message is not None and interface is not None:
                if not same_origin(card_url, interface):
                    result.invalid_protocol(
                        "The card advertises a different origin for messaging. "
                        "Use an agent card published on the messaging origin."
                    )
                else:
                    token = _destination_token(target.profile, base_url, config, env)
                    endpoint = f"{interface}/message:send"
                    out.debug(escape(f"Sending A2A 1.0 message to {endpoint}."))
                    result, parts = send_message(client, endpoint, message, token)
                    if result.error is None:
                        if out.json_output:
                            out.emit_json(result.report() | {"response": result.payload})
                        else:
                            for part in parts:
                                if "text" in part:
                                    typer.echo(part["text"])
                                else:
                                    out.emit_json(part["data"])
                        return

        if show_card and isinstance(result.payload, dict):
            details["card"] = result.payload
        if validate:
            details["valid"] = result.error is None
            details["interface_url"] = interface
        if not out.json_output or result.error is None:
            _show_exchange(out, result, details=details)
        if not out.json_output:
            if "card" in details:
                out.emit_json(details["card"])
            if validate and result.error is None:
                typer.echo(f"Valid A2A 1.0 HTTP+JSON metadata for {interface}.")
        if result.error is not None:
            raise result.error
    except MeshError as exc:
        if out.json_output:
            report = result.report() if result is not None else {}
            out.emit_json(report | details | {"error": exc.message})
        raise_as_exit(exc, out)
    except KeyboardInterrupt:
        raise_as_exit(InterruptedError("Interrupted."), out)


@agents_app.command("list", epilog="Example: mesh agents --profile staging list --json")
def list_agents(ctx: typer.Context, json_output: JsonOutput = False) -> None:
    """List agents through the selected gateway's registry, when exposed."""
    out: OutputContext = ctx.obj
    out.json_output |= json_output
    result: Exchange | None = None
    try:
        config, env = load_config(), load_env_settings()
        target = resolve_target(profile=out.profile, config=config, env=env)
        base_url = normalize_agent_url(target.url)
        token = _destination_token(target.profile, base_url, config, env)
        endpoint = f"{base_url}/api/agents"
        out.debug(escape(f"Checking gateway registry at {endpoint}."))
        with _client() as client:
            result = request_json(client, "GET", endpoint, token=token, registry=True)
        if result.error is None:
            payload = result.payload
            agents = payload.get("agents") if isinstance(payload, dict) else payload
            if isinstance(agents, list):
                out.emit_json(payload)
                return
            result.invalid_protocol("Gateway registry did not return an agents list.")
        raise result.error
    except MeshError as exc:
        if out.json_output:
            report = result.report() if result is not None else {}
            out.emit_json(report | {"error": exc.message})
        raise_as_exit(exc, out)
    except KeyboardInterrupt:
        raise_as_exit(InterruptedError("Interrupted."), out)


@agents_app.command(epilog="Example: mesh agents inspect https://agent.example.com --json")
def inspect(ctx: typer.Context, agent: Agent, json_output: JsonOutput = False) -> None:
    """Show the agent card, including protocol versions, interfaces, and capabilities."""
    out: OutputContext = ctx.obj
    out.json_output |= json_output
    _agent_command(out, agent, show_card=True)


@agents_app.command(epilog="Example: mesh agents ping https://agent.example.com")
def ping(ctx: typer.Context, agent: Agent, json_output: JsonOutput = False) -> None:
    """Measure card endpoint connectivity and latency with an HTTP GET."""
    out: OutputContext = ctx.obj
    out.json_output |= json_output
    _agent_command(out, agent)


@agents_app.command(epilog="Example: mesh agents validate reference-agent")
def validate(ctx: typer.Context, agent: Agent, json_output: JsonOutput = False) -> None:
    """Validate card metadata for a usable A2A 1.0 HTTP+JSON interface."""
    out: OutputContext = ctx.obj
    out.json_output |= json_output
    _agent_command(out, agent, validate=True)


@agents_app.command(epilog='Example: mesh agents send https://agent.example.com "Pick an animal"')
def send(
    ctx: typer.Context,
    agent: Agent,
    message: Annotated[str, typer.Argument(help="Text to send as a user message.")],
    json_output: JsonOutput = False,
) -> None:
    """Send an A2A 1.0 message and print the text or data reply."""
    out: OutputContext = ctx.obj
    out.json_output |= json_output
    _agent_command(out, agent, message=message)
