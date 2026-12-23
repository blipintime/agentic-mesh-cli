# Step 12: Local Development and Contract Tests (`mesh dev`, `mesh test contracts`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Check the documented startup, test, and build commands and auth/session headers in both `agentic-mesh-api` and `agentic-mesh-fe` before implementing.

## Goal

Implement local development lifecycle commands (`mesh dev *`) and shared API/frontend contract tests (`mesh test contracts`).

## Proposed Interface

```bash
mesh dev up
mesh dev status
mesh dev logs
mesh dev test
mesh dev build
mesh test contracts
mesh dev down
```

## Requirements

- Allow **configurable paths** to sibling `agentic-mesh-api` and `agentic-mesh-fe` checkouts.
- Start Uvicorn and Vite using the repositories' documented commands.
- Check for **port collisions**, proxy settings, and API base paths before starting.
- **Track and stop only processes started by the CLI** (do not kill unrelated user processes).
- **Contract tests (`mesh test contracts`):**
  - Keep distinct from basic CLI unit tests.
  - Cover:
    - Browser cookie login
    - Session restoration
    - The `X-FE-Session: 1` header
    - Bearer authentication
    - Unauthorized (`401`) responses
    - Single and paired answers
    - SSE ordering
    - SSE failure events
    - Cancellation

## Tests (Offline)

- Process tracking (start/status/down only touches CLI-owned PIDs).
- Port collision detection and base-path/proxy checks.
- Contract test suite runnable with mocked fixtures and opt-in against live local services.

## Done When

- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh dev`, checkout path configuration, and `mesh test contracts`.
