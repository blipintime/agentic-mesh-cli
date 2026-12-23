# Step 8: Comparison and Benchmarking (`mesh compare`, `mesh benchmark`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Verify available services and streaming/non-streaming behaviors in `agentic-mesh-api` before implementing.

## Goal

Implement `mesh compare` and `mesh benchmark` to compare services or gateway profiles and measure repeatable latency metrics.

## Proposed Interface

```bash
mesh compare "Explain distributed transactions" --services qa.answer,qa.answer.streaming
mesh compare "What is an AI agent?" --targets local,staging --repeat 10
mesh benchmark qa.answer --query "Explain RAG" --repeat 20 --json
```

## Requirements

- Record:
  - Service, profile, and settings
  - Attempt count and failure count
  - Response length
  - Median and p95 latency
- Measure **first-token latency only for streams**.
- Report **cost, tokens, and retrieval timing only with server evidence** (never estimate or fabricate).
- Label **client-observed event intervals** separately from **server timings**.
- Bound concurrency and show the **planned request count** before running.
- Note on ADK vs. LangChain comparisons: the current LangChain service (`qa.answer.langchain`) runs two questions in parallel. Do not draw framework-level conclusions without an equivalent single-question LangChain endpoint. Hold model, prompt, and retrieval settings constant where possible.
- Support `--json` with one parseable document.

## Tests (Offline)

- Comparing multiple services and multiple targets with mocked HTTP/SSE responses.
- Correct calculation of attempts, failures, response length, median, and p95 latency.
- First-token latency populated only for streaming services.
- Unreported server metrics omitted/null rather than fabricated.
- Bounded concurrency respected.
- `--json` output schema validity.

## Done When

- This completes **Phase 2**.
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh compare` and `mesh benchmark` including the ADK vs. LangChain caveat.
