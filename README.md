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
- Service invocation requires `POST /api/invoke` with JSON responses, verified against gateway commit `aa137ef`.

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

## Invoke a Service

```bash
mesh invoke animal.name
mesh invoke monthly.report --json | jq '.output.total_revenue'
mesh invoke agentops.time --profile staging --input '{"timezone":"Asia/Tokyo"}'
mesh invoke reference.lookup --input '{"query":"What color is the sky?"}'
mesh invoke qa.answer --file request.json
printf '%s' '{"query":"Explain RAG"}' | mesh invoke qa.answer --stdin
```

Use one input mode at a time. `--input` takes an inline JSON object, `--file` reads a UTF-8 JSON file, and `--stdin` reads piped JSON. With no input option, `mesh` sends `{}`. The object is sent to the selected gateway and may reach a model provider, depending on the service.

By default, stdout contains the `output` value as formatted JSON. Add `--json` to emit the full response, including the service ID and any extra gateway fields. Diagnostics go to stderr. `--profile` works before or after `invoke`.

Service IDs and input fields are validated by the gateway. `agentops.time` must be enabled, and `reference.lookup` requires a corresponding A2A peer entry. A `404` can indicate an unknown or disabled service. A `422` reports gateway validation errors, and a `503` can indicate missing gateway configuration or dependencies. For `401`, renew the token with `mesh login` for the selected profile or update `AGENTIC_MESH_ACCESS_TOKEN`.

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Operational failure |
| `2` | Usage error (invalid flags, JSON input, URL, or profile) |
| `3` | Failed evaluation thresholds |
| `4` | Authentication failure (missing, expired, or rejected token) |
| `130` | Interrupted (`Ctrl+C`) |

## Known Limitations

- `mesh invoke` supports services that return JSON. Streaming responses such as `qa.answer.streaming` are planned for `mesh ask --stream`.
- `ask`, `doctor`, `services`, `agents`, `compare`, `benchmark`, `eval`, `rag`, `graph`, `trace`, `dev`, `chat`, and `dashboard` are planned for subsequent steps.
