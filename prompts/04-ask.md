# Step 4: AI Assistant (`mesh ask`) and SSE Streaming

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Verify `qa.answer`, `qa.answer.langchain`, `qa.answer.streaming`, SSE event schemas, and the frontend's 4,000-character limit before implementing. Report any discrepancies.

## Goal

Implement `mesh ask` supporting single questions, paired comparison questions (`--other`), piped stdin context, and Server-Sent Events streaming (`--stream`).

## Proposed Interface

```bash
mesh ask "What is ADK?"
mesh ask "What is ADK?" --other "What is LangChain?"
mesh ask "How does retrieval work?" --stream --verbose
git diff --staged | mesh ask "Review these changes"
pytest -q 2>&1 | mesh ask "Explain the failing tests"
cat main.py | mesh ask "Suggest improvements"
```

## Service Mapping

| Input | Gateway service | Expected output |
| --- | --- | --- |
| One question | `qa.answer` with `query` | `output.answer` |
| Two questions | `qa.answer.langchain` with `query` and `other_query` | Two ordered values in `output.answers` |
| Streaming | `qa.answer.streaming` with `query` | SSE status, chunk and terminal events |

## Requirements

- Reject `--other` combined with `--stream` (exit code `2`).
- Match the frontend's **4,000-character limit per question**, including appended piped context.
  - Bound stdin reads, reject oversized input, and explain how to narrow it.
- Document in help/README that piped content is sent to the selected gateway and may reach a model provider. Avoid logging code or secrets.
- **SSE streaming (`--stream`):**
  - Put status messages on **stderr** and append chunk text to **stdout**.
  - In `--json` mode, use the final `done` answer **once** (avoid duplicating text already streamed).
  - Treat an `error` event or disconnect before `done` as a **failure** even after HTTP `200`.
  - Support `Ctrl+C` (exit code `130`) and configurable timeouts compatible with the gateway's documented **120-second stream timeout**.
  - Measure time to first text and total elapsed time with a **monotonic clock** (show in `--verbose` or JSON metadata as appropriate).

## Tests (Offline)

- All three QA request shapes (`qa.answer`, `qa.answer.langchain`, `qa.answer.streaming`) against mocked fixtures.
- Ordered answers preserved for `--other`.
- Rejection of `--other` + `--stream`.
- 4,000-character limit enforced for both prompt and prompt + piped stdin.
- SSE stream writes status to stderr and chunks to stdout without duplication in `--json`.
- SSE `error` event and truncated stream (disconnect before `done`) fail even on HTTP `200`.
- Timeout configuration and `Ctrl+C` cancellation behavior.
- Malformed payload handling.

## Done When

- Phase 1 QA flows all pass against offline fixtures.
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh ask`, streaming behavior, stdin privacy note, and limits.
