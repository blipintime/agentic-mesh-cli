# agentic-mesh-cli (`mesh`)

Command-line client for developers working with [agentic-mesh-api](https://github.com/blipintime/agentic-mesh-api) and [agentic-mesh-fe](https://github.com/blipintime/agentic-mesh-fe).

## Installation

With `uv` (recommended):

```bash
uv sync
uv run mesh --help
uv tool install .
mesh --version
```

With standard Python 3.13 / `pip`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
mesh --help
```

No FastAPI, Gemini, ADK, LangChain, Qdrant, or Neo4j dependencies are required on the client.

## Supported Gateway Versions

- Compatible with `agentic-mesh-api` exposing `POST /api/fe_login` and `GET /api/fe_session` (verified against the local `agentic-mesh-api` checkout).

## Profiles and Authentication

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

### Configuration Precedence

1. Explicit CLI options (`--url`, `--profile`)
2. Environment variables (`AGENTIC_MESH_API_URL`, `AGENTIC_MESH_ACCESS_TOKEN`)
3. Saved profile settings (config file via `platformdirs`, overrideable with `AGENTIC_MESH_CONFIG_FILE`)
4. Defaults (`http://127.0.0.1:8000`)

### Security Notes

- **HTTPS required** outside loopback (`127.0.0.1`, `localhost`, `::1`).
- URL path prefixes such as `/mypythonapp` are preserved; user info, query strings, and fragments are rejected (matching `mesh_mcp.py`).
- Bearer tokens are stored in the OS keyring scoped by **both profile and normalized URL**. Passwords are never saved or printed.
- Automatic HTTP redirects are disabled so bearer tokens are never forwarded to another host.
- For CI/non-interactive usage, set `AGENTIC_MESH_ACCESS_TOKEN` without running `mesh login`.
- `GET /api/fe_session` returns `{"logged_in": true}` without a username, so `mesh whoami` reports server verification status rather than an unverified identity.

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Operational failure |
| `2` | Usage error (invalid flags, URL, or profile) |
| `3` | Failed evaluation thresholds |
| `4` | Authentication failure (missing, expired, or rejected token) |
| `130` | Interrupted (`Ctrl+C`) |

## Known Limitations

- Currently implemented: Step 1 (scaffold & CLI skeleton) and Step 2 (profiles & authentication).
- `invoke`, `ask`, `doctor`, `services`, `agents`, `compare`, `benchmark`, `eval`, `rag`, `graph`, `trace`, `dev`, `chat`, and `dashboard` are planned for subsequent steps.
