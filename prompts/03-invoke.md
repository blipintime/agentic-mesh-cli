# Step 3: Service Invocation (`mesh invoke`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Verify `POST /api/invoke` request/response envelope and error payloads in `agentic-mesh-api` before implementing. Report any discrepancies.

## Goal

Implement `mesh invoke` to call any gateway service generically with a JSON object payload.

## Proposed Interface

```bash
mesh invoke animal.name
mesh invoke monthly.report --json | jq '.output.total_revenue'
mesh invoke agentops.time --input '{"timezone":"Asia/Tokyo"}'
mesh invoke reference.lookup --input '{"query":"What color is the sky?"}'
mesh invoke qa.answer --file request.json
printf '%s' '{"query":"Explain RAG"}' | mesh invoke qa.answer --stdin
```

## Requirements

- Send `POST /api/invoke` with `Authorization: Bearer <token>`.
- Wrap the input object in the gateway envelope. Example for the last command above:
  ```json
  {"service":"qa.answer","input":{"query":"Explain RAG"}}
  ```
- Accept **at most one** of `--input`, `--file`, and `--stdin`.
  - Default to an empty object `{}`.
  - Reject invalid JSON and non-object values locally (exit code `2`).
- Support **new service IDs without CLI changes**.
- Explain HTTP `404`, `422`, and unavailable optional services clearly.
- Preserve the **complete response envelope** when `--json` is passed.
- On `401`, exit with code `4` and explain how to renew access.

## Tests (Offline)

- Empty default input, `--input`, `--file`, and `--stdin`.
- Mutual exclusivity rejection when more than one input flag is passed.
- Local rejection of invalid JSON and non-object JSON (arrays, primitives).
- Arbitrary/new service ID invocation.
- `--json` preserves full response envelope and emits a single parseable document on stdout.
- Clear error handling for `401`, `404`, `422`, and unavailable optional service errors.

## Done When

- `mesh invoke` works cleanly with pipes (e.g., `jq`), `--profile`, and `--json`.
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh invoke` examples and input modes.
