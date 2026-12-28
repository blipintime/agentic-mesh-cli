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
- `mesh ask` uses the QA services on `POST /api/invoke`, including SSE for `--stream`, verified against gateway commit `aa137ef`.
- `mesh eval` uses the same JSON invocation route. The starter dataset uses `qa.answer`, which requires a Gemini API key on the gateway.
- `mesh agents` uses the public Agent Card and A2A 1.0 HTTP+JSON message endpoint, verified against gateway commit `aa137ef`.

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

## Ask a Question

```bash
mesh ask "What is ADK?"
mesh ask "What is ADK?" --other "What is LangChain?"
mesh ask "How does retrieval work?" --stream --verbose
mesh ask "How does retrieval work?" --stream --json | jq -r '.output.answer'
git diff --staged | mesh ask "Review these changes"
```

`--other` sends two questions in parallel to the LangChain service and prints the answers in question order. Use `--profile` to select a gateway. Each question is limited to 4,000 characters, counted in UTF-16 code units to match the frontend. Piped stdin is appended to the first question, and its separator and text count toward that question's limit. For larger input, pipe only the lines relevant to the question.

**Privacy:** Piped content goes to the selected gateway and may reach a model provider. Review diffs, logs, and files for secrets or sensitive data before piping them into `mesh ask`.

`--stream` writes answer chunks to stdout as they arrive and status messages to stderr. With `--json`, stdout receives one document on success with the final answer in `output.answer` and timing in `metadata`. Use `--quiet` to suppress status messages or `--verbose` to show time to first text and total elapsed time. A stream error or a disconnect before completion exits with code 1, even if some text has already been printed. Press Ctrl+C to cancel with exit code 130. `--other` and `--stream` cannot be combined.

`--timeout SECONDS` sets the HTTP timeout, including how long each read can wait for data. The default is 35 seconds for regular questions and 135 seconds for streams, allowing time for the gateway's default 120-second stream deadline.

The gateway needs a Gemini API key for its local QA services and its LangChain dependencies for `--other`.

## Work with A2A Agents

```bash
mesh config add reference-agent --url https://agent.example.com
mesh agents inspect https://agent.example.com --json
mesh agents ping https://agent.example.com
mesh agents validate reference-agent
mesh agents --profile local list
mesh login --profile local
mesh agents send local "Pick an animal"
mesh agents send local monthly.report --json | jq '.response.message.parts[0].data'
```

`inspect`, `ping`, `validate`, and `send` accept a base URL, a direct card URL ending in `.json`, or a saved profile name. For base URLs, the CLI fetches `/.well-known/agent-card.json` under any configured path prefix. `inspect` shows the card, including its advertised versions, interfaces, and capabilities. `validate` checks the card's name and capabilities and looks for a usable A2A 1.0 HTTP+JSON interface. `ping` reports whether the card endpoint responded and how long it took to receive HTTP headers, even when the HTTP status or card is invalid. These commands use only the public card GET. In JSON mode, `connected`, `http_status`, `latency_ms`, `transport_error`, and `protocol_error` report the outcome independently.

`send` uses the interface URL from the card and posts to its `/message:send` route with `A2A-Version: 1.0` and a fresh message ID. The Mesh gateway advertises `/a2a`. It returns a text part for an animal name and a data part for `monthly.report`. The CLI prints text parts as text and data parts as JSON. With `--json`, the original reply is under `response`, alongside the HTTP measurements. The CLI supports direct message replies with text or data parts.

Agent URLs require HTTPS outside loopback. The card is fetched without a bearer token. Messages go to the card's origin, and redirects are disabled. Stored credentials are looked up using the destination's base URL and the selected profile. `AGENTIC_MESH_ACCESS_TOKEN` applies only to the gateway selected by `AGENTIC_MESH_API_URL`, or by the active profile or default URL when the environment URL is unset. For another authenticated agent, save its base URL as a profile and use `mesh login --profile <name>` if it exposes the Mesh login endpoint.

`list` calls `GET /api/agents` on the selected gateway. Gateway commit `aa137ef` keeps federated peer registrations server-side and does not publish that route. The command reports that the registry is unavailable and exits with code 1 on that gateway. Direct agent commands work independently of the registry.

## Evaluate a Service

```bash
mesh eval run evals/general-knowledge.yaml --service qa.answer --save baseline
mesh eval run evals/general-knowledge.yaml --service qa.answer --save candidate
mesh eval compare baseline candidate
mesh eval run evals/ --service qa.answer --min-pass-rate 0.90 --max-avg-latency 5 --json > results.json
```

Pass a YAML file or a directory. The command reads the immediate `.yaml` and `.yml` files in filename order and sends one `{"query": "..."}` request per case. Case IDs must be unique across the run. Use the active profile or pass `--profile` to `eval run`. In CI, set `AGENTIC_MESH_ACCESS_TOKEN` for the selected gateway. Queries go to the gateway and may reach a model provider.

Each file has a `name` and a `cases` list. Each case has an `id`, a `query`, and at least one assertion. This example applies all three assertions to the same result.

```yaml
name: Answer contract
cases:
  - id: city
    query: Reply with only the name of the capital of France.
    contains: [Paris]
    exact: {answer: Paris}
    schema:
      type: object
      required: [answer]
      properties:
        answer: {type: string}
```

- `contains` requires every listed phrase as a case-sensitive substring of the string output or `output.answer`.
- `exact` compares the complete JSON `output` value, including scalar values and `null`.
- `schema` validates `output` against JSON Schema Draft 2020-12. Put referenced definitions in the schema itself, for example under `$defs`.

Pass rate is the number of passing cases divided by the number attempted. Average latency is the mean client-observed invocation time in seconds across all attempts, including gateway errors. The run reports assertion failures and gateway invocation errors separately. It exits with `3` for an empty dataset or a missed threshold and with `1` for gateway invocation errors when no threshold was missed. An authentication failure exits with `4`. To gate CI on assertion failures, set `--min-pass-rate`.

`--save NAME` writes a JSON report to `eval-runs/NAME.json` beside the CLI configuration file, including when a completed run fails a threshold. Reports include case IDs, a hash of the dataset contents, run settings, case outcomes, and request latency. `eval compare` reads the reports locally, matches cases by ID, and flags a dataset hash mismatch. Use `--json` on either subcommand for one report on stdout and diagnostics on stderr.

Future semantic and retrieval evaluations could use Pydantic Evals, DeepEval, Ragas, or Promptfoo.

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Operational failure |
| `2` | Usage error (invalid flags, JSON input, URL, or profile) |
| `3` | Failed evaluation thresholds or an empty evaluation dataset |
| `4` | Authentication failure (missing, expired, or rejected token) |
| `130` | Interrupted (`Ctrl+C`) |

## Known Limitations

- `mesh invoke` supports services that return JSON. Use `mesh ask --stream` for streaming QA.
- `doctor`, `services`, `compare`, `benchmark`, `rag`, `graph`, `trace`, `dev`, `chat`, and `dashboard` are planned for subsequent steps.
