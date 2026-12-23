# Shared Foundation & Conventions

Reference this file in every implementation prompt for the `agentic-mesh-cli` (`mesh`) project.

## Purpose

Build a Python command-line client named `mesh` for developers working with [agentic-mesh-api](https://github.com/blipintime/agentic-mesh-api) and [agentic-mesh-fe](https://github.com/blipintime/agentic-mesh-fe). Make the same services usable from a terminal, shell pipeline, or CI job.

## Working Rules

- Treat examples in the prompt files as the **proposed interface**.
- Before implementing any command, check the current API routes, tests, MCP adapter, and frontend request handlers. Report discrepancies explicitly.
- Keep future backend work separate and **never simulate successful results for missing capabilities**.
- Implement only the scope requested in the current step; keep changes focused and reviewable.

## Repository and Packaging

Use a dedicated `agentic-mesh-cli` repository. Developers must be able to install the client without running FastAPI or installing Gemini, ADK, LangChain, Qdrant, or Neo4j. Keep service logic and credentials for model providers on the gateway. Release the CLI independently and document which gateway versions it supports.

```text
agentic-mesh-cli/
├── prompts ├── cli.md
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
├── evals/             # YAML evaluation datasets (e.g., general-knowledge.yaml) for mesh eval
└── tests/
```

Create modules as needed:
- **Runtime:** Python 3.13, `uv`, Typer, Rich, HTTPX, `httpx-sse`, Pydantic, `pydantic-settings`, `platformdirs`, `keyring`
- **Development:** `pytest`, Typer's `CliRunner`, `RESPX`, `Ruff`
- **Shared client:** If the CLI and MCP adapter duplicate substantial HTTP logic, extract a small shared Python client with its own contract tests.

```toml
[project.scripts]
mesh = "agentic_mesh_cli.cli:app"
```

## Delivery Plan

| Phase | Deliverable | Completion check |
| --- | --- | --- |
| 1 | Profiles, login, invoke, ask, streaming and basic doctor | Install the CLI and exercise all three QA request shapes against fixtures |
| 2 | Discovery, federation, comparisons and benchmarks | Inspect a gateway and compare repeated requests with reproducible settings |
| 3 | Evaluations, retrieval, graph inspection and traces | Detect a regression in CI and inspect its supporting evidence |
| 4 | Chat, dashboard and local development automation | Run both apps and check their shared contracts |

## Proposed Gateway Additions

Verify current backend support first. Track missing features in `agentic-mesh-api`. These routes are proposals, not guaranteed contracts:

| Capability | Candidate routes |
| --- | --- |
| Service registry | `GET /api/services`, `GET /api/services/{id}` |
| Health and readiness | `GET /api/health`, `GET /api/health/ready` |
| Federation | `GET /api/agents` |
| Execution evidence | `GET /api/traces/{id}` |
| Retrieval | `POST /api/rag/search`, `POST /api/rag/ingest`, `GET /api/rag/stats` |
| Graph | Authenticated search, neighbors, statistics and export under `/api/graph` |

## Cross-Cutting Acceptance Criteria

Every implemented command must meet these standards:

- Provide `--help`, `--version`, shell completion, actionable errors, and usage examples.
- Support quiet, verbose, and no-color output.
- Use **stdout** for results and **stderr** for diagnostics.
- Emit **one parseable JSON document** when `--json` is specified.
- Document and follow consistent **exit codes**:
  - `0` — success
  - `1` — operational failure
  - `2` — usage error
  - `3` — failed evaluation thresholds
  - `4` — authentication failure
  - `130` — interruption (e.g., Ctrl+C)
- Test **offline** with mocked HTTP and SSE fixtures (`RESPX`). Cover profile isolation, expired tokens, malformed payloads, ordered answers, truncated streams, and JSON piping as applicable. Keep live integration tests opt-in.
- Update `README.md` with installation, profiles, examples, and known limitations for the command added.
- Report files changed, checks run, and remaining backend dependencies at the end of each step.

## Standard Verification Commands

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run mesh --help
uv tool install .
mesh --version
```
