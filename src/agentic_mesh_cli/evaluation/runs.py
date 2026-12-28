"""Collect evaluation outcomes, persist named runs, and compare by case ID."""

from collections import Counter
from contextlib import suppress
from json import dump
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from agentic_mesh_cli.client.gateway import GatewayClient
from agentic_mesh_cli.core.config import get_config_path, validate_profile_name
from agentic_mesh_cli.core.errors import AuthError, MeshError, UsageError
from agentic_mesh_cli.evaluation.datasets import Case, assertion_failures

Status = Literal["passed", "assertion_failed", "transport_error"]


class RunSummary(TypedDict):
    total: int
    passed: int
    assertion_failures: int
    transport_errors: int
    pass_rate: float | None
    avg_latency_seconds: float | None


class CaseComparison(TypedDict):
    id: str
    baseline_status: Status | None
    candidate_status: Status | None
    latency_delta_seconds: float | None


class RunComparison(TypedDict):
    dataset_changed: bool
    baseline_dataset_hash: str
    candidate_dataset_hash: str
    baseline_summary: RunSummary
    candidate_summary: RunSummary
    cases: list[CaseComparison]


class RunSettings(BaseModel):
    service: str
    dataset_path: str
    profile: str | None = None
    gateway_url: str | None = None
    timeout_seconds: float
    min_pass_rate: float | None
    max_avg_latency: float | None


class CaseResult(BaseModel):
    id: str
    status: Status
    latency_seconds: float = Field(ge=0, allow_inf_nan=False)
    assertion_failures: list[str] = Field(default_factory=list)
    transport_error: str | None = None


class RunResult(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    version: Literal[1] = 1
    dataset_names: list[str]
    dataset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    settings: RunSettings
    cases: list[CaseResult]
    threshold_failures: list[str]

    def summary(self) -> RunSummary:
        counts = Counter(case.status for case in self.cases)
        total = len(self.cases)
        return {
            "total": total,
            "passed": counts["passed"],
            "assertion_failures": counts["assertion_failed"],
            "transport_errors": counts["transport_error"],
            "pass_rate": counts["passed"] / total if total else None,
            "avg_latency_seconds": mean(case.latency_seconds for case in self.cases)
            if total
            else None,
        }

    def report(self) -> dict[str, object]:
        return {**self.model_dump(mode="json"), "summary": self.summary()}


def run_case(client: GatewayClient, service: str, token: str, case: Case) -> CaseResult:
    start = monotonic()
    try:
        response = client.invoke(service, {"query": case.query}, token, include_error_detail=False)
    except AuthError:
        raise
    except MeshError as exc:
        return CaseResult(
            id=case.id,
            status="transport_error",
            latency_seconds=monotonic() - start,
            transport_error=exc.message,
        )
    latency = monotonic() - start
    failures = assertion_failures(case, response["output"])
    return CaseResult(
        id=case.id,
        status="assertion_failed" if failures else "passed",
        latency_seconds=latency,
        assertion_failures=failures,
    )


def failed_thresholds(run: RunResult) -> list[str]:
    summary = run.summary()
    pass_rate = summary["pass_rate"]
    avg_latency = summary["avg_latency_seconds"]
    if pass_rate is None:
        return ["Evaluation dataset contains no cases."]
    failures = []
    minimum = run.settings.min_pass_rate
    maximum = run.settings.max_avg_latency
    if minimum is not None and pass_rate < minimum:
        failures.append(f"Pass rate {pass_rate:.2%} is below the minimum of {minimum:.2%}.")
    if maximum is not None and avg_latency is not None and avg_latency > maximum:
        failures.append(f"Average latency {avg_latency:.6g}s exceeds the maximum of {maximum:g}s.")
    return failures


def run_path(name: str) -> Path:
    try:
        name = validate_profile_name(name)
    except UsageError as exc:
        raise UsageError(f"Invalid evaluation run name: {name!r}.", hint=exc.hint) from None
    return get_config_path().parent / "eval-runs" / f"{name}.json"


def save_run(path: Path, run: RunResult) -> None:
    """Publish a complete artifact atomically, even when overwriting an older run."""
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=path.parent, mode="w", encoding="utf-8", delete=False
        ) as stream:
            temporary = Path(stream.name)
            dump(run.report(), stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
        temporary.replace(path)
    except OSError as exc:
        raise MeshError(f"Could not save evaluation run {path}: {exc}") from None
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def load_run(path: Path) -> RunResult:
    try:
        run = RunResult.model_validate_json(path.read_bytes())
        if len({case.id for case in run.cases}) != len(run.cases):
            raise ValueError("duplicate case IDs")
    except FileNotFoundError:
        raise UsageError(
            f"Saved evaluation run {path.stem!r} was not found.",
            hint="Create it with `mesh eval run DATASET --service SERVICE --save NAME`.",
        ) from None
    except (OSError, ValueError) as exc:
        raise MeshError(f"Could not read evaluation run {path}: {exc}") from None
    return run


def compare_runs(baseline: RunResult, candidate: RunResult) -> RunComparison:
    before = {case.id: case for case in baseline.cases}
    after = {case.id: case for case in candidate.cases}
    cases: list[CaseComparison] = []
    for case_id in sorted(before.keys() | after.keys()):
        old, new = before.get(case_id), after.get(case_id)
        cases.append(
            {
                "id": case_id,
                "baseline_status": old.status if old else None,
                "candidate_status": new.status if new else None,
                "latency_delta_seconds": new.latency_seconds - old.latency_seconds
                if old and new
                else None,
            }
        )
    return {
        "dataset_changed": baseline.dataset_hash != candidate.dataset_hash,
        "baseline_dataset_hash": baseline.dataset_hash,
        "candidate_dataset_hash": candidate.dataset_hash,
        "baseline_summary": baseline.summary(),
        "candidate_summary": candidate.summary(),
        "cases": cases,
    }
