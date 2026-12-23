# Step 6: Service Discovery (`mesh services`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Verify `GET /.well-known/agent-card.json` and check whether `GET /api/services` and `GET /api/services/{id}` exist in `agentic-mesh-api`. Treat registry routes as proposed additions unless confirmed.

## Goal

Implement `mesh services list` and `mesh services inspect` to discover gateway metadata and service schemas when exposed by the server.

## Proposed Interface

```bash
mesh services list
mesh services inspect qa.answer
mesh services inspect qa.answer.streaming --json
```

## Requirements

- Read gateway metadata from `GET /.well-known/agent-card.json`.
- For a complete catalog, request service IDs, descriptions, streaming support, and input/output JSON Schemas from a registry endpoint (`GET /api/services`, `GET /api/services/{id}`) **when available**.
- Use schemas for examples, completion, and validation when present.
- Report clearly if the gateway does not yet implement the service registry routes (do not fabricate entries).
- Keep generic `mesh invoke` usable without discovery.
- Support `--json` and `--profile`.

## Tests (Offline)

- Parsing `/.well-known/agent-card.json`.
- Listing and inspecting services with mocked registry payloads including JSON Schemas and streaming flags.
- Graceful handling when registry endpoints return `404` or are unavailable.
- `--json` output validity.

## Done When

- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh services` and notes any backend dependency on registry routes.
