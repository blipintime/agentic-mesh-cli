# Step 1: Project Scaffold and CLI Skeleton

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.

## Goal

Initialize the `agentic-mesh-cli` repository structure, Python packaging, Typer entry point, core error/exit-code types, and console output helpers so subsequent commands can plug in cleanly.

## Scope

1. Initialize `pyproject.toml` for Python 3.13 using `uv`:
   - Entry point: `mesh = "agentic_mesh_cli.cli:app"`
   - Runtime dependencies: Typer, Rich, HTTPX, `httpx-sse`, Pydantic, `pydantic-settings`, `platformdirs`, `keyring`
   - Dev dependencies: `pytest`, `RESPX`, `Ruff`
   - Ensure no FastAPI, Gemini, ADK, LangChain, Qdrant, or Neo4j dependencies are included.
2. Create the package skeleton under `src/agentic_mesh_cli/`:
   - `__init__.py` (package version)
   - `cli.py` (root Typer app; running `mesh` alone shows help; supports `--version`, quiet/verbose/no-color flags, and shell completion)
   - `commands/` (empty package ready for feature modules)
   - `client/` (empty package)
   - `core/` (error hierarchy mapped to exit codes `0`, `1`, `2`, `3`, `4`, `130`)
   - `evaluation/` (empty package)
   - `ui/` (Rich console helpers separating stdout results from stderr diagnostics, honoring `--no-color`, `--quiet`, `--verbose`, and `--json`)
3. Add `tests/` with initial `CliRunner` tests covering:
   - `mesh --help`
   - `mesh --version`
   - Running `mesh` with no arguments shows help
   - Exit code mapping and stdout/stderr separation
4. Add initial `README.md` with project purpose, installation (`uv sync`, `uv tool install .`), supported gateway version notes placeholder, and exit codes.

## Done When

- `uv sync` succeeds and `uv.lock` is generated.
- `uv run mesh --help` and `uv run mesh --version` work.
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `uv tool install .` installs `mesh` and `mesh --version` works.
