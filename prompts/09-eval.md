# Step 9: Evaluations and Regression Testing (`mesh eval`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.

## Goal

Implement `mesh eval run` and `mesh eval compare` with a starter dataset so regressions can be caught in CI with explicit thresholds.

## Proposed Interface

```bash
mesh eval run evals/general-knowledge.yaml --service qa.answer --save baseline
mesh eval run evals/general-knowledge.yaml --service qa.answer --save candidate
mesh eval compare baseline candidate
mesh eval run evals/ --service qa.answer --min-pass-rate 0.90 --max-avg-latency 5 --json > results.json
```

## Starter Dataset

Create `evals/general-knowledge.yaml`:

```yaml
name: General knowledge
cases:
  - id: capital-france
    query: What is the capital of France?
    contains: ["Paris"]
  - id: arithmetic
    query: What is 24 multiplied by 12?
    contains: ["288"]
```

## Requirements

- Parse YAML **safely** (`yaml.safe_load` or equivalent). Note: add PyYAML or equivalent dependency in `pyproject.toml` if not already present.
- Start with deterministic assertions:
  - Required phrases (`contains`)
  - Exact values
  - Response schemas
- Save run artifacts containing:
  - Case IDs
  - Dataset hash
  - Run settings
  - Per-case outcomes
  - Latency in seconds
- `mesh eval compare` matches cases by ID and **flags changed datasets** (hash mismatch).
- Separate **transport errors** from **assertion failures**.
- Fail CI with exit code **`3`** on missed thresholds (`--min-pass-rate`, `--max-avg-latency`) or empty datasets.
- Support running a single file or a directory of YAML files, plus `--json`.
- Document future consideration of Pydantic Evals, DeepEval, Ragas, or Promptfoo for semantic and retrieval evaluations (out of scope for this step).

## Tests (Offline)

- Parsing valid and malformed YAML datasets and empty dataset failure (exit code `3`).
- `contains`, exact value, and schema assertions.
- Transport errors vs. assertion failures reported distinctly.
- Threshold pass/fail exit codes (`0` vs. `3`).
- Saving and comparing `baseline` vs. `candidate`, including changed-dataset warning.
- `--json` output validity.

## Done When

- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh eval`, dataset format, and CI exit code `3`.
