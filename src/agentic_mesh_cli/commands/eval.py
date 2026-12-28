"""Run deterministic evaluations and compare locally saved results."""

from math import isfinite
from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from agentic_mesh_cli.client.gateway import DEFAULT_TIMEOUT_SECONDS, GatewayClient
from agentic_mesh_cli.core.config import load_env_settings, resolve_target
from agentic_mesh_cli.core.credentials import require_access_token
from agentic_mesh_cli.core.errors import (
    EvalThresholdError,
    InterruptedError,
    MeshError,
    UsageError,
    raise_as_exit,
)
from agentic_mesh_cli.evaluation.datasets import load_dataset
from agentic_mesh_cli.evaluation.runs import (
    RunResult,
    RunSettings,
    compare_runs,
    failed_thresholds,
    load_run,
    run_case,
    run_path,
    save_run,
)
from agentic_mesh_cli.ui.console import OutputContext

eval_app = typer.Typer(
    help="Run and compare deterministic service evaluations.", no_args_is_help=True
)


@eval_app.callback()
def eval_options(
    ctx: typer.Context,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Suppress diagnostics.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show run diagnostics.")] = False,
    no_color: Annotated[
        bool, typer.Option("--no-color", help="Disable ANSI color output.")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit a JSON report.")] = False,
) -> None:
    out: OutputContext = ctx.obj
    out.quiet = out.quiet or quiet
    out.verbose = out.verbose or verbose
    out.no_color = out.no_color or no_color
    out.json_output = out.json_output or json_output


def _print_run(out: OutputContext, run: RunResult) -> None:
    if out.json_output:
        out.emit_json(run.report())
        return
    table = Table("Case ID", "Outcome", "Latency (s)", "Details")
    for case in run.cases:
        details = case.transport_error or "\n".join(case.assertion_failures)
        table.add_row(Text(case.id), case.status, f"{case.latency_seconds:.3f}", Text(details))
    if run.cases:
        out.stdout.print(table)
    summary = run.summary()
    out.stdout.print(
        f"{summary['passed']}/{summary['total']} passed, "
        f"{summary['assertion_failures']} assertion failures, "
        f"{summary['transport_errors']} transport errors."
    )
    avg_latency = summary["avg_latency_seconds"]
    if avg_latency is not None:
        out.stdout.print(f"Average latency {avg_latency:.3f}s.")


@eval_app.command("run", epilog="Example: mesh eval run evals/ --service qa.answer --save baseline")
def run_command(
    ctx: typer.Context,
    dataset_path: Annotated[Path, typer.Argument(help="YAML dataset file or directory.")],
    service: Annotated[str, typer.Option(help="Gateway service ID to evaluate.")],
    save: Annotated[str | None, typer.Option(help="Save the report under this run name.")] = None,
    min_pass_rate: Annotated[
        float | None, typer.Option(help="Minimum fraction of cases that must pass (0 to 1).")
    ] = None,
    max_avg_latency: Annotated[
        float | None, typer.Option(help="Maximum average request latency in seconds.")
    ] = None,
    profile: Annotated[str | None, typer.Option("--profile", "-p", help="Gateway profile.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit a JSON report.")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Suppress diagnostics.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show run diagnostics.")] = False,
    no_color: Annotated[
        bool, typer.Option("--no-color", help="Disable ANSI color output.")
    ] = False,
) -> None:
    """Evaluate one JSON service request per case and apply optional CI thresholds."""
    eval_options(ctx, quiet, verbose, no_color, json_output)
    out: OutputContext = ctx.obj
    try:
        if min_pass_rate is not None and not 0 <= min_pass_rate <= 1:
            raise UsageError("--min-pass-rate must be a number from 0 to 1.")
        if max_avg_latency is not None and (not isfinite(max_avg_latency) or max_avg_latency < 0):
            raise UsageError("--max-avg-latency must be a finite, nonnegative number of seconds.")
        if not service.strip():
            raise UsageError("--service cannot be blank.")

        destination = run_path(save) if save is not None else None
        dataset = load_dataset(dataset_path)
        settings = RunSettings(
            service=service,
            dataset_path=str(dataset_path),
            timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
            min_pass_rate=min_pass_rate,
            max_avg_latency=max_avg_latency,
        )
        run = RunResult(
            dataset_names=dataset.names,
            dataset_hash=dataset.dataset_hash,
            settings=settings,
            cases=[],
            threshold_failures=[],
        )
        if dataset.cases:
            env = load_env_settings()
            target = resolve_target(
                profile=profile if profile is not None else out.profile, env=env
            )
            token = require_access_token(target, env)
            settings.profile = target.profile
            settings.gateway_url = target.url
            out.debug(
                escape(f"Evaluating {service!r} on {target.url} ({len(dataset.cases)} cases).")
            )
            with GatewayClient(target.url, timeout=settings.timeout_seconds) as client:
                run.cases.extend(run_case(client, service, token, case) for case in dataset.cases)
        run.threshold_failures = failed_thresholds(run)
        if destination is not None:
            save_run(destination, run)
            out.info(escape(f"Saved evaluation run to {destination}."))
        _print_run(out, run)
        if run.threshold_failures:
            raise EvalThresholdError(" ".join(run.threshold_failures))
        if any(case.status == "transport_error" for case in run.cases):
            raise MeshError("Evaluation encountered gateway invocation errors. See case results.")
    except MeshError as exc:
        raise_as_exit(exc, out)
    except KeyboardInterrupt:
        raise_as_exit(InterruptedError("Interrupted."), out)


@eval_app.command("compare", epilog="Example: mesh eval compare baseline candidate --json")
def compare_command(
    ctx: typer.Context,
    baseline: Annotated[str, typer.Argument(help="Saved baseline run name.")],
    candidate: Annotated[str, typer.Argument(help="Saved candidate run name.")],
    json_output: Annotated[bool, typer.Option("--json", help="Emit a JSON report.")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Suppress diagnostics.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show run diagnostics.")] = False,
    no_color: Annotated[
        bool, typer.Option("--no-color", help="Disable ANSI color output.")
    ] = False,
) -> None:
    """Compare saved runs by case ID and report dataset changes."""
    eval_options(ctx, quiet, verbose, no_color, json_output)
    out: OutputContext = ctx.obj
    try:
        baseline_path, candidate_path = run_path(baseline), run_path(candidate)
        out.debug(escape(f"Comparing {baseline_path} and {candidate_path}."))
        report = compare_runs(load_run(baseline_path), load_run(candidate_path))
        if report["dataset_changed"]:
            out.warn("Dataset changed between runs (dataset hash mismatch).")
        if out.json_output:
            out.emit_json({"baseline": baseline, "candidate": candidate, **report})
            return
        table = Table("Case ID", "Baseline", "Candidate", "Latency delta (s)")
        for case in report["cases"]:
            delta = case["latency_delta_seconds"]
            table.add_row(
                Text(case["id"]),
                case["baseline_status"] or "—",
                case["candidate_status"] or "—",
                f"{delta:+.3f}" if delta is not None else "—",
            )
        out.stdout.print(table)
        for label, summary in (
            ("Baseline", report["baseline_summary"]),
            ("Candidate", report["candidate_summary"]),
        ):
            out.stdout.print(f"{label} passed {summary['passed']}/{summary['total']} cases.")
    except MeshError as exc:
        raise_as_exit(exc, out)
    except KeyboardInterrupt:
        raise_as_exit(InterruptedError("Interrupted."), out)
