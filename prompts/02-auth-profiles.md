# Step 2: Profiles and Authentication

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Verify `POST /api/fe_login` and auth/session handling in `agentic-mesh-api`, the MCP adapter, and `agentic-mesh-fe` before implementing. Report any discrepancies.

## Goal

Implement profile management and authentication commands (`config`, `use`, `login`, `whoami`, `logout`), configuration precedence, and secure OS keyring token storage.

## Proposed Interface

```bash
mesh config add local --url http://127.0.0.1:8000
mesh config add staging --url https://staging.example.com
mesh config add production --url https://api.example.com
mesh config list
mesh use local
mesh login
mesh whoami
mesh logout
```

(Also ensure a global or shared `--profile` option can be reused by commands like `mesh ask "Hello" --profile staging`.)

## Requirements

- **Configuration precedence:** Explicit CLI options > environment variables > saved profile settings > defaults.
- **Environment variables:** Reuse the MCP adapter's `AGENTIC_MESH_API_URL` and `AGENTIC_MESH_ACCESS_TOKEN`.
- **URL handling:**
  - Preserve URL prefixes such as `/mypythonapp`.
  - Require HTTPS outside loopback (`127.0.0.1`, `localhost`, `::1`).
- **Login (`mesh login`):**
  - Prompt for username and hidden password.
  - Send `fe_username` and `fe_password` to `POST /api/fe_login`.
  - Read the returned bearer token and `expires_in`.
  - Store tokens in the OS keyring scoped by **profile and URL**.
  - Never save passwords or print credentials.
- **Security & isolation:**
  - Avoid sending a token to a different host when switching profiles or following redirects.
  - For CI, accept a token from the environment without prompting.
- **Whoami (`mesh whoami`):**
  - Show profile, URL, credential source, and known expiry.
  - Only display identity information verified by the server.
- **Logout (`mesh logout`):**
  - Remove local credentials from the keyring.
  - Explain any remaining environment variable override (`AGENTIC_MESH_ACCESS_TOKEN`).
- **Errors:** On HTTP `401`, exit with code `4` and explain how to renew access.

## Tests (Offline)

- Config CRUD (`add`, `list`, `use`), URL prefix preservation, and HTTPS enforcement for non-loopback URLs.
- Precedence resolution (CLI > env > profile > default).
- Login flow with mocked `POST /api/fe_login` and mocked keyring (no passwords saved, no token leaked to output).
- Profile isolation and redirect safety (token never sent to a different host).
- `whoami` with keyring token, env token, and expired token.
- `logout` removes local credentials and warns when env override remains.
- `401` handling returns exit code `4`.

## Done When

- All profile and auth commands work with `--help` and `--json`.
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents profiles, env vars, login/CI usage, and known limitations.
