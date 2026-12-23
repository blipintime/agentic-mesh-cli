"""Configuration, profile management, URL validation, and precedence resolution."""

from __future__ import annotations

import contextlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from platformdirs import user_config_dir
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from agentic_mesh_cli.core.errors import UsageError

APP_NAME = "agentic-mesh-cli"
DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_PROFILE_NAME = "default"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def default_config_path() -> Path:
    """Return the platform-appropriate path to the CLI config file."""
    return Path(user_config_dir(APP_NAME)) / "config.json"


def validate_profile_name(name: str) -> str:
    """Validate a profile name."""
    cleaned = name.strip()
    if not PROFILE_NAME_RE.fullmatch(cleaned):
        raise UsageError(
            f"Invalid profile name: {name!r}.",
            hint="Use 1-64 letters, digits, dots, underscores, or hyphens.",
        )
    return cleaned


def validate_and_normalize_url(raw_url: str) -> str:
    """Validate a gateway URL and normalize it while preserving any path prefix."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise UsageError("Gateway URL cannot be empty.")

    parsed = urlsplit(cleaned)
    hostname = parsed.hostname
    if not hostname:
        raise UsageError(
            f"Invalid gateway URL: {raw_url!r}.",
            hint="Provide a full URL such as http://127.0.0.1:8000 or https://api.example.com.",
        )

    scheme = parsed.scheme.lower()
    is_loopback = hostname.lower() in LOOPBACK_HOSTS
    if scheme != "https" and not (scheme == "http" and is_loopback):
        raise UsageError(
            f"Insecure gateway URL: {raw_url!r}.",
            hint=(
                "HTTPS is required for non-loopback hosts. "
                "Use http:// only for 127.0.0.1, localhost, or ::1."
            ),
        )

    if parsed.username is not None or parsed.password is not None:
        raise UsageError(
            "Gateway URL must not contain user info (username/password).",
            hint="Remove credentials from the URL and use `mesh login` instead.",
        )

    if parsed.query or parsed.fragment:
        raise UsageError(
            "Gateway URL must not contain query strings or fragments.",
            hint="Provide only the base URL and optional path prefix (e.g., /mypythonapp).",
        )

    # Preserve path prefix (e.g. /mypythonapp) without trailing slash.
    normalized_path = parsed.path.rstrip("/")
    netloc = parsed.netloc
    return urlunsplit((scheme, netloc, normalized_path, "", ""))


def url_origin(normalized_url: str) -> tuple[str, str, int]:
    """Return canonical (scheme, hostname, port) for host-isolation checks."""
    parsed = urlsplit(normalized_url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return (scheme, host, port)


class ProfileConfig(BaseModel):
    """Saved settings for a single named profile."""

    url: str


class MeshConfig(BaseModel):
    """Persisted CLI configuration containing profiles and active selection."""

    active_profile: str | None = None
    profiles: dict[str, ProfileConfig] = Field(default_factory=dict)


class EnvSettings(BaseSettings):
    """Environment variable overrides shared with the MCP adapter."""

    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    api_url: str | None = Field(default=None, validation_alias="AGENTIC_MESH_API_URL")
    access_token: str | None = Field(default=None, validation_alias="AGENTIC_MESH_ACCESS_TOKEN")


def load_env_settings() -> EnvSettings:
    """Read supported environment variables."""
    return EnvSettings()


def get_config_path() -> Path:
    """Return config file path, honoring optional AGENTIC_MESH_CONFIG_FILE override."""
    override = os.getenv("AGENTIC_MESH_CONFIG_FILE")
    if override:
        return Path(override)
    return default_config_path()


def load_config(path: Path | None = None) -> MeshConfig:
    """Load configuration from disk, returning an empty config if absent."""
    target = path or get_config_path()
    if not target.exists():
        return MeshConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        return MeshConfig.model_validate(raw)
    except (OSError, ValueError) as exc:
        raise UsageError(
            f"Could not read configuration file {target}: {exc}",
            hint="Fix or remove the invalid config file and retry.",
        ) from None


def save_config(config: MeshConfig, path: Path | None = None) -> Path:
    """Persist configuration to disk with user-only permissions."""
    target = path or get_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(config.model_dump_json(indent=2) + "\n", encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)
    return target


@dataclass(frozen=True)
class ResolvedTarget:
    """Resolved profile and gateway URL after applying precedence rules."""

    profile: str
    url: str
    url_source: str


def resolve_target(
    *,
    profile: str | None = None,
    url: str | None = None,
    config: MeshConfig | None = None,
    env: EnvSettings | None = None,
) -> ResolvedTarget:
    """Resolve active profile and URL using: CLI > env > saved profile > default."""
    cfg = config if config is not None else load_config()
    env_cfg = env if env is not None else load_env_settings()

    if profile is not None:
        selected_profile = validate_profile_name(profile)
        if selected_profile not in cfg.profiles and not url and not env_cfg.api_url:
            raise UsageError(
                f"Profile {selected_profile!r} does not exist.",
                hint=f"Create it with `mesh config add {selected_profile} --url <url>`.",
            )
    elif cfg.active_profile:
        selected_profile = cfg.active_profile
    else:
        selected_profile = DEFAULT_PROFILE_NAME

    if url:
        return ResolvedTarget(
            profile=selected_profile,
            url=validate_and_normalize_url(url),
            url_source="cli",
        )

    if env_cfg.api_url:
        return ResolvedTarget(
            profile=selected_profile,
            url=validate_and_normalize_url(env_cfg.api_url),
            url_source="env:AGENTIC_MESH_API_URL",
        )

    profile_entry = cfg.profiles.get(selected_profile)
    if profile_entry:
        return ResolvedTarget(
            profile=selected_profile,
            url=validate_and_normalize_url(profile_entry.url),
            url_source=f"profile:{selected_profile}",
        )

    return ResolvedTarget(
        profile=selected_profile,
        url=DEFAULT_API_URL,
        url_source="default",
    )
