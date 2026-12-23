# Step 5: Diagnostics (`mesh doctor`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Check whether `GET /api/health` and `GET /api/health/ready` exist in `agentic-mesh-api`. Treat them as proposed routes unless confirmed — do not fake readiness data.

## Goal

Implement `mesh doctor` to diagnose CLI configuration, gateway reachability, credentials, and optional local dev tooling.

## Proposed Interface

```bash
mesh doctor
mesh doctor --profile staging --json
mesh doctor --live
```

## Requirements

- Check:
  - URL configuration (validity, prefix, HTTPS rule)
  - Gateway reachability
  - Agent card (`GET /.well-known/agent-card.json`)
  - Credential availability and expiry
  - Local Python, Node, frontend settings, and MCP installation when applicable
- **Distinguish unavailable checks from failures.**
- Reserve service calls that may incur cost strictly for explicit `--live`.
- Report Qdrant, Neo4j, and model provider readiness **only when supported by the server**.
- Suggest a **concrete fix** for each failure.
- Support `--profile` and `--json` (one parseable document).

## Tests (Offline)

- Healthy gateway + valid credentials.
- Unreachable gateway, missing/invalid URL, expired token.
- Missing optional local tools reported as unavailable rather than failed.
- `--live` flag gates cost-incurring checks.
- Server without health/readiness endpoints handled gracefully (no simulated Qdrant/Neo4j status).
- `--json` output schema and exit codes.

## Done When

- This completes **Phase 1**. Install the CLI and verify all Phase 1 commands (`config`, `use`, `login`, `whoami`, `logout`, `invoke`, `ask`, `doctor`).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh doctor` and any missing backend readiness routes.
