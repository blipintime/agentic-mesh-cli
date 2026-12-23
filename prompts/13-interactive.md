# Step 13: Interactive Terminal (`mesh chat`, `mesh dashboard`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.

## Goal

Implement an interactive REPL (`mesh chat`) and an optional terminal dashboard (`mesh dashboard`), reusing the existing CLI HTTP/SSE client.

## Proposed Interface

```bash
mesh chat
mesh dashboard
```

## Requirements

- **`mesh chat`:**
  - Use `prompt_toolkit` for history and completion, with **sensitive history disabled by default**.
  - Reuse the existing gateway client.
  - Explicitly explain that `qa.answer` starts a **fresh session per call**.
  - Make any client-managed context **explicit and bounded**.
- **`mesh dashboard`:**
  - Use **Textual** as an **optional** dependency extra (keep base CLI install lean).
  - Include views for: service selection, chat, retrieval, traces, evaluations, and health.
  - Reuse the existing client.
  - Handle unavailable backend endpoints gracefully without fabricating data.
- Ensure running `mesh` with no arguments continues to show **help** (do not default to chat or dashboard).

## Tests (Offline)

- `prompt_toolkit` / chat loop logic with mocked client (session disclaimer shown, context bounds enforced, sensitive history disabled by default).
- Dashboard imports cleanly when optional extra is installed; helpful install message when missing.
- Running `mesh` alone still shows help.

## Done When

- This completes **Phase 4**.
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh chat`, optional `mesh dashboard` install extra, and known limitations.
