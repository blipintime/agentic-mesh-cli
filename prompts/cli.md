# Build the Agentic Mesh CLI

Build a Python command-line client named `mesh` for developers working with [agentic-mesh-api](https://github.com/blipintime/agentic-mesh-api) and [agentic-mesh-fe](https://github.com/blipintime/agentic-mesh-fe). Make the same services usable from a terminal, shell pipeline or CI job.

**Start with Phase 1 unless asked for a different phase.** Treat the examples as the proposed interface. Check the current API routes, tests, MCP adapter and frontend request handlers before implementing. Report discrepancies. Keep future backend work separate and never simulate successful results for missing capabilities.

## Repository and packaging

Use a dedicated `agentic-mesh-cli` repository. Developers should be able to install the client without running FastAPI or installing Gemini, ADK, LangChain, Qdrant or Neo4j. Keep service logic and credentials for model providers on the gateway. Release the CLI independently and document which gateway versions it supports.

```text
agentic-mesh-cli/
├── cli.md
├── README.md
├── pyproject.toml
├── uv.lock
├── src/agentic_mesh_cli/
│   ├── __init__.py
│   ├── cli.py
│   ├── commands/      # Typer commands grouped by feature
│   ├── client/        # Gateway, authentication, SSE and A2A
│   ├── core/          # Profiles, configuration and errors
│   ├── evaluation/    # Datasets, metrics and run comparison
│   └── ui/            # Console output and optional dashboard
├── evals/
└── tests/
```

Create modules as needed. Use Python 3.13, uv, Typer, Rich, HTTPX, httpx-sse, Pydantic, pydantic-settings, platformdirs and keyring. Use pytest, Typer's CliRunner, RESPX and Ruff for development. If the CLI and MCP adapter duplicate substantial HTTP logic, extract a small shared Python client with its own contract tests.

```toml
[project.scripts]
mesh = "agentic_mesh_cli.cli:app"
```

## Delivery plan

| Phase | Deliverable | Completion check |
| --- | --- | --- |
| 1 | Profiles, login, invoke, ask, streaming and basic doctor | Install the CLI and exercise all three QA request shapes against fixtures |
| 2 | Discovery, federation, comparisons and benchmarks | Inspect a gateway and compare repeated requests with reproducible settings |
| 3 | Evaluations, retrieval, graph inspection and traces | Detect a regression in CI and inspect its supporting evidence |
| 4 | Chat, dashboard and local development automation | Run both apps and check their shared contracts |

## Profiles and authentication

```bash
mesh config add local --url http://127.0.0.1:8000
mesh config add staging --url https://staging.example.com
mesh config add production --url https://api.example.com
mesh config list
mesh use local
mesh login
mesh whoami
mesh ask "Hello" --profile staging
mesh logout
```

- Resolve explicit options before environment variables, saved profile settings and defaults. Reuse the MCP adapter's `AGENTIC_MESH_API_URL` and `AGENTIC_MESH_ACCESS_TOKEN`. Preserve URL prefixes such as `/mypythonapp`. Require HTTPS outside loopback.
- Prompt for username and hidden password. Send `fe_username` and `fe_password` to `POST /api/fe_login`. Use the returned bearer token and `expires_in`. Store tokens in the OS keyring by profile and URL. Never save passwords or print credentials.
- Avoid sending a token to a different host when switching profiles or following redirects. For CI, accept a token from the environment without prompting.
- Show profile, URL, credential source and known expiry in `whoami`. Only display identity verified by the server. Logout removes local credentials and explains any remaining environment override. On 401, explain how to renew access.

## Service invocation

```bash
mesh invoke animal.name
mesh invoke monthly.report --json | jq '.output.total_revenue'
mesh invoke agentops.time --input '{"timezone":"Asia/Tokyo"}'
mesh invoke reference.lookup --input '{"query":"What color is the sky?"}'
mesh invoke qa.answer --file request.json
printf '%s' '{"query":"Explain RAG"}' | mesh invoke qa.answer --stdin
```

Send `POST /api/invoke` with `Authorization: Bearer <token>`. Wrap the input object in the gateway envelope. For example, the last command sends the following body.

```json
{"service":"qa.answer","input":{"query":"Explain RAG"}}
```

Accept at most one of `--input`, `--file` and `--stdin`. Default to an empty object. Reject invalid JSON and non-object values locally. Support new service IDs without CLI changes. Explain 404, 422 and unavailable optional services clearly. Preserve the complete response envelope in JSON mode.

## AI Assistant

```bash
mesh ask "What is ADK?"
mesh ask "What is ADK?" --other "What is LangChain?"
mesh ask "How does retrieval work?" --stream --verbose
git diff --staged | mesh ask "Review these changes"
pytest -q 2>&1 | mesh ask "Explain the failing tests"
cat main.py | mesh ask "Suggest improvements"
```

| Input | Gateway service | Expected output |
| --- | --- | --- |
| One question | `qa.answer` with `query` | `output.answer` |
| Two questions | `qa.answer.langchain` with `query` and `other_query` | Two ordered values in `output.answers` |
| Streaming | `qa.answer.streaming` with `query` | SSE status, chunk and terminal events |

Reject `--other` with `--stream`. Match the frontend's 4,000-character limit per question, including appended context. Bound reads, reject oversized input and explain how to narrow it. Document that piped content goes to the selected gateway and may reach a model provider. Avoid logging code or secrets.

For Server-Sent Events, put status messages on stderr and append chunk text to stdout. Use the final `done` answer once in JSON mode. Avoid duplicating text already streamed. Treat an `error` event or disconnect before `done` as failure even after HTTP 200. Support Ctrl+C and configurable timeouts compatible with the gateway's documented 120-second stream timeout. Measure time to first text and total elapsed time with a monotonic clock.

## Diagnostics

```bash
mesh doctor
mesh doctor --profile staging --json
mesh doctor --live
```

Check URL configuration, gateway reachability, the agent card, credential availability and expiry. Detect local Python, Node, frontend settings and MCP installation when applicable. Distinguish unavailable checks from failures. Reserve service calls that may incur cost for explicit live checks. Report Qdrant, Neo4j and provider readiness only when supported by the server. Suggest a concrete fix for each failure.

## Service discovery

```bash
mesh services list
mesh services inspect qa.answer
mesh services inspect qa.answer.streaming --json
```

Read gateway metadata from `GET /.well-known/agent-card.json`. For a complete catalog, request service IDs, descriptions, streaming support and input/output JSON Schemas from a registry when available. Use schemas for examples, completion and validation. Keep generic invocation usable without discovery.

## Agents and federation

```bash
mesh agents list
mesh agents inspect https://agent.example.com
mesh agents ping https://agent.example.com
mesh agents validate reference-agent
mesh agents send https://agent.example.com "Pick an animal"
```

Inspect the advertised A2A version, interface and capabilities. For the documented gateway, support A2A 1.0 HTTP+JSON at `POST /a2a/message:send` with a unique message ID and user text part. Handle both text and data replies. Use destination-specific credentials. Separate metadata validation from live message exchange. Show connectivity, latency and protocol errors independently.

## Comparison and benchmarking

```bash
mesh compare "Explain distributed transactions" --services qa.answer,qa.answer.streaming
mesh compare "What is an AI agent?" --targets local,staging --repeat 10
mesh benchmark qa.answer --query "Explain RAG" --repeat 20 --json
```

Record service, profile, settings, attempts, failures, response length, median and p95 latency. Measure first-token latency only for streams. Report cost, tokens and retrieval timing only with evidence. Label client-observed event intervals separately from server timings. Bound concurrency and show the planned request count.

For ADK versus LangChain, use equivalent workloads. The current LangChain service runs two questions in parallel. Add a single-question LangChain endpoint before drawing framework-level conclusions. Hold model, prompt and retrieval settings constant where possible.

## Evaluations and regression testing

```bash
mesh eval run evals/general-knowledge.yaml --service qa.answer --save baseline
mesh eval run evals/general-knowledge.yaml --service qa.answer --save candidate
mesh eval compare baseline candidate
mesh eval run evals/ --service qa.answer --min-pass-rate 0.90 --max-avg-latency 5 --json > results.json
```

Include a starter dataset in `evals/general-knowledge.yaml`.

```yaml
name: General knowledge
cases:
  - id: capital-france
    query: What is the capital of France?
    contains: ["Paris"]
  - id: arithmetic
    query: What is 24 multiplied by 12?
    contains: ["288"]
```

Parse YAML safely. Start with required phrases, exact values and response schemas. Save case IDs, dataset hash, run settings, per-case outcomes and latency in seconds. Compare matching cases and flag changed datasets. Separate transport errors from assertion failures. Fail CI on missed thresholds or empty datasets. Later consider Pydantic Evals, DeepEval, Ragas or Promptfoo for semantic and retrieval evaluations.

## RAG

```bash
mesh rag ingest ./docs
mesh rag ingest README.md --tenant development
mesh rag ingest ./src --include "*.py" --dry-run
mesh rag search "How does authentication work?" --top-k 5
mesh rag explain "How does authentication work?"
mesh rag stats
```

Use authenticated gateway operations for ingestion, search and statistics. Preview file selection and destination, respect ignore rules, exclude secrets and avoid following symlinks outside the selected directory. Enforce tenant access on the server. Show ranked sources and scores when available. Distinguish documents retrieved from those actually used for generation. Link explanations to the same request trace when available.

## Knowledge graph and traces

```bash
mesh graph stats
mesh graph search "authentication"
mesh graph neighbors "Agent"
mesh graph export --format mermaid > graph.mmd
mesh trace "$TRACE_ID"
```

Use authorized, bounded graph queries. Escape Mermaid labels. Show trace stages, durations, service calls and failure details with sensitive data redacted. Keep database credentials on the backend.

## Local development and contract tests

```bash
mesh dev up
mesh dev status
mesh dev logs
mesh dev test
mesh dev build
mesh test contracts
mesh dev down
```

Allow configurable paths to sibling API and frontend checkouts. Start Uvicorn and Vite using the repositories' documented commands. Check port collisions, proxy settings and API base paths. Track and stop only processes started by the CLI.

Test browser cookie login, session restoration, the `X-FE-Session: 1` header, bearer authentication, unauthorized responses, single and paired answers, SSE ordering, failure events and cancellation. Keep these checks distinct from basic CLI unit tests.

## Interactive terminal

```bash
mesh chat
mesh dashboard
```

Use prompt_toolkit for history and completion, with sensitive history disabled by default. Use Textual for an optional dashboard with service selection, chat, retrieval, traces, evaluations and health. Reuse the existing client. Explain that `qa.answer` starts a fresh session per call. Make any client-managed context explicit and bounded. Running `mesh` alone should show help.

## Proposed gateway additions

Verify current support first. Track missing features in the API repository. These routes are proposals, not guaranteed contracts.

| Capability | Candidate routes |
| --- | --- |
| Service registry | `GET /api/services`, `GET /api/services/{id}` |
| Health and readiness | `GET /api/health`, `GET /api/health/ready` |
| Federation | `GET /api/agents` |
| Execution evidence | `GET /api/traces/{id}` |
| Retrieval | `POST /api/rag/search`, `POST /api/rag/ingest`, `GET /api/rag/stats` |
| Graph | Authenticated search, neighbors, statistics and export under `/api/graph` |

## Acceptance criteria for every phase

- Provide help, version, completion, actionable errors and examples. Support quiet, verbose and no-color output. Use stdout for results and stderr for diagnostics. Emit one parseable document for `--json`.
- Document exit codes. Use 0 for success, 1 for operational failure, 2 for usage, 3 for failed evaluation thresholds, 4 for authentication failure and 130 for interruption.
- Test offline with mocked HTTP and SSE fixtures. Cover profile isolation, expired tokens, malformed payloads, ordered answers, truncated streams and JSON piping. Keep live integration tests opt-in.
- Update the README with installation, profiles, examples and known limitations. Report files changed, checks run and remaining backend dependencies.

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run mesh --help
uv tool install .
mesh --version
```
