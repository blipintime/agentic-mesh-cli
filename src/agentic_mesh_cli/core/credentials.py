"""OS keyring credential storage scoped by profile and gateway URL."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from agentic_mesh_cli.core.config import EnvSettings, ResolvedTarget, validate_and_normalize_url
from agentic_mesh_cli.core.errors import AuthError, MeshError

KEYRING_SERVICE = "agentic-mesh-cli"
RENEW_TOKEN_HINT = (
    "Run `mesh login` to renew your token, or update AGENTIC_MESH_ACCESS_TOKEN if set."
)


@dataclass(frozen=True)
class StoredCredential:
    """Credential retrieved from the OS keyring."""

    access_token: str
    token_type: str = "bearer"
    expires_at: float | None = None

    def is_expired(self, *, now: float | None = None) -> bool:
        if self.expires_at is None:
            return False
        current = time.time() if now is None else now
        return current >= self.expires_at


def credential_account(profile: str, url: str) -> str:
    """Build a keyring account identifier scoped to both profile and normalized URL."""
    normalized = validate_and_normalize_url(url)
    return f"profile:{profile}|url:{normalized}"


def store_credential(
    profile: str,
    url: str,
    access_token: str,
    *,
    token_type: str = "bearer",
    expires_in: int | None = None,
    now: float | None = None,
) -> float | None:
    """Store a bearer token and expiry timestamp in the OS keyring (never passwords)."""
    expires_at: float | None = None
    if expires_in is not None:
        current = time.time() if now is None else now
        expires_at = current + int(expires_in)

    payload = json.dumps(
        {
            "access_token": access_token,
            "token_type": token_type,
            "expires_at": expires_at,
        }
    )
    account = credential_account(profile, url)
    try:
        keyring.set_password(KEYRING_SERVICE, account, payload)
    except KeyringError as exc:
        raise MeshError(
            f"Failed to store credentials in OS keyring: {exc}",
            hint="Ensure a keyring backend is available, or set AGENTIC_MESH_ACCESS_TOKEN for CI.",
        ) from None
    return expires_at


def load_credential(profile: str, url: str) -> StoredCredential | None:
    """Load a stored credential for the exact profile and URL."""
    account = credential_account(profile, url)
    try:
        raw = keyring.get_password(KEYRING_SERVICE, account)
    except KeyringError:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            return None
        expires_at_raw = data.get("expires_at")
        expires_at = float(expires_at_raw) if isinstance(expires_at_raw, (int, float)) else None
        token_type = str(data.get("token_type") or "bearer")
        return StoredCredential(
            access_token=token,
            token_type=token_type,
            expires_at=expires_at,
        )
    except ValueError:
        return None


def require_access_token(target: ResolvedTarget, env: EnvSettings) -> str:
    """Get a bearer token for a gateway request, honoring the environment override."""
    if env.access_token:
        return env.access_token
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
    return credential.access_token


def delete_credential(profile: str, url: str) -> bool:
    """Remove stored credentials for the exact profile and URL. Return True if removed."""
    account = credential_account(profile, url)
    try:
        existing = keyring.get_password(KEYRING_SERVICE, account)
        if existing is None:
            return False
        keyring.delete_password(KEYRING_SERVICE, account)
        return True
    except PasswordDeleteError:
        return False
    except KeyringError as exc:
        raise MeshError(f"Failed to remove credentials from OS keyring: {exc}") from None
