# Step 10: Retrieval / RAG (`mesh rag`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> **Backend prerequisite:** `POST /api/rag/search`, `POST /api/rag/ingest`, and `GET /api/rag/stats` are **proposed gateway additions**, not guaranteed contracts. Verify what exists in `agentic-mesh-api` first. Report missing endpoints clearly and **never simulate successful results**.

## Goal

Implement `mesh rag` commands for authenticated document ingestion, search, retrieval explanation, and statistics.

## Proposed Interface

```bash
mesh rag ingest ./docs
mesh rag ingest README.md --tenant development
mesh rag ingest ./src --include "*.py" --dry-run
mesh rag search "How does authentication work?" --top-k 5
mesh rag explain "How does authentication work?"
mesh rag stats
```

## Requirements

- Use authenticated gateway operations for ingestion, search, and statistics.
- **Ingestion safety:**
  - Preview file selection and destination (especially with `--dry-run`).
  - Respect ignore rules.
  - Exclude secrets (e.g., `.env`, key files).
  - Avoid following symlinks outside the selected directory.
- Enforce **tenant access on the server** (pass tenant parameter; do not trust client-side enforcement).
- **Search & explain:**
  - Show ranked sources and scores when available.
  - Distinguish **documents retrieved** from those **actually used for generation**.
  - Link explanations to the same **request trace** when available.
- Support `--json` and `--profile`.

## Tests (Offline)

- File discovery with `--include`, ignore rules, secret exclusion, and symlink boundary protection.
- `--dry-run` performs no network writes.
- Mocked search, ingest, explain, and stats responses.
- Ranked scores and retrieved vs. used distinction rendered clearly.
- Graceful error reporting when gateway RAG routes are absent (`404`/not implemented).

## Done When

- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh rag` and any remaining backend dependencies.
