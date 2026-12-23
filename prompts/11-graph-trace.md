# Step 11: Knowledge Graph and Traces (`mesh graph`, `mesh trace`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> **Backend prerequisite:** `GET /api/traces/{id}` and authenticated `/api/graph/*` routes (search, neighbors, stats, export) are **proposed gateway additions**, not guaranteed contracts. Verify what exists in `agentic-mesh-api` first. Report missing endpoints clearly and **never simulate successful results**.

## Goal

Implement `mesh graph` and `mesh trace` commands for inspecting knowledge graph structure and execution traces.

## Proposed Interface

```bash
mesh graph stats
mesh graph search "authentication"
mesh graph neighbors "Agent"
mesh graph export --format mermaid > graph.mmd
mesh trace "$TRACE_ID"
```

## Requirements

- Use authorized, **bounded** graph queries (never run unbounded dumps).
- Keep all database credentials (e.g., Neo4j) strictly on the backend.
- **Mermaid export:** Properly escape Mermaid node/edge labels so special characters do not break syntax.
- **Traces (`mesh trace`):**
  - Show trace stages, durations, service calls, and failure details.
  - Redact sensitive data before printing.
- Support `--json` and `--profile`.
- Report clearly when gateway graph or trace routes are not implemented.

## Tests (Offline)

- Mocked responses for `graph stats`, `graph search`, `graph neighbors`, and `graph export --format mermaid`.
- Mermaid label escaping for quotes, brackets, parentheses, and special characters.
- Mocked `trace` output showing stages, durations, service calls, failures, and secret redaction.
- Graceful handling of missing (`404`) backend endpoints.

## Done When

- This completes **Phase 3** (alongside `eval` and `rag`).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh graph`, `mesh trace`, and remaining backend dependencies.
