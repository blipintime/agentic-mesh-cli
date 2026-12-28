"""Offline coverage of deterministic evaluations and saved run comparisons."""

import json
from pathlib import Path

import httpx
import pytest
import respx
import yaml
from typer.testing import CliRunner

from agentic_mesh_cli.cli import app

runner = CliRunner()
URL = "http://127.0.0.1:8000/api/invoke"
SERVICE = "qa.answer"


@pytest.fixture(autouse=True)
def eval_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(tmp_path / "mesh.json"))
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "ci-token")
    monkeypatch.delenv("AGENTIC_MESH_API_URL", raising=False)


def dataset(path: Path, *cases: dict) -> Path:
    path.write_text(yaml.safe_dump({"name": path.stem, "cases": list(cases)}), encoding="utf-8")
    return path


def case(case_id: str, **assertions: object) -> dict:
    return {"id": case_id, "query": f"Question {case_id}?", **assertions}


def run(path: Path, *options: str):
    return runner.invoke(app, ["eval", "run", str(path), "--service", SERVICE, "--json", *options])


def response(output: object) -> httpx.Response:
    return httpx.Response(200, json={"service": SERVICE, "output": output})


@pytest.mark.parametrize(
    ("raw", "diagnostic"),
    [
        ("name: Broken\ncases: [", "Invalid YAML dataset"),
        ("!!python/object/apply:builtins.print [unsafe]", "Invalid YAML dataset"),
        ("name: Broken\ncases: potatoes", "cases:"),
        ("name: Broken\ncases: [{id: a, query: '?'}]", "at least one assertion"),
        (
            "name: Broken\ncases: [{id: a, query: '?', schema: {type: bogosity}}]",
            "invalid JSON Schema",
        ),
    ],
)
@respx.mock
def test_rejects_invalid_dataset(tmp_path: Path, raw: str, diagnostic: str) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text(raw, encoding="utf-8")
    result = run(path)
    assert result.exit_code == 2, result.output
    assert diagnostic in result.stderr
    assert result.stdout == ""
    assert not respx.calls


@pytest.mark.parametrize("kind", ["empty-dir", "empty-file", "empty-cases"])
@respx.mock
def test_empty_dataset_fails_before_authentication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.delenv("AGENTIC_MESH_ACCESS_TOKEN")
    path = tmp_path / "empty.yaml"
    if kind == "empty-dir":
        path = tmp_path
    elif kind == "empty-cases":
        dataset(path)
    else:
        path.touch()

    result = run(path, "--save", "empty")
    assert result.exit_code == 3, result.output
    report = json.loads(result.stdout)
    assert report["cases"] == []
    assert report["summary"]["pass_rate"] is None
    assert report["summary"]["avg_latency_seconds"] is None
    assert "no cases" in report["threshold_failures"][0]
    assert json.loads((tmp_path / "eval-runs" / "empty.json").read_text()) == report
    assert not respx.calls


@respx.mock
def test_directory_and_assertions(tmp_path: Path) -> None:
    schema = {
        "$defs": {"count": {"type": "integer", "minimum": 1}},
        "type": "object",
        "required": ["count"],
        "properties": {"count": {"$ref": "#/$defs/count"}},
    }
    dataset(tmp_path / "b.yml", case("schema", schema=schema), case("null", exact=None))
    dataset(
        tmp_path / "a.yaml",
        case("contains", contains=["Paris", "France"]),
        case("exact", exact={"answer": "Paris"}),
    )
    (tmp_path / "notes.txt").write_text("not a dataset", encoding="utf-8")
    route = respx.post(URL).mock(
        side_effect=[
            response({"answer": "Paris, France"}),
            response({"answer": "Paris"}),
            response({"count": 3}),
            response(None),
        ]
    )

    result = run(tmp_path, "--min-pass-rate", "1")
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    expected_ids = ["contains", "exact", "schema", "null"]
    assert [item["id"] for item in report["cases"]] == expected_ids
    assert all(item["status"] == "passed" for item in report["cases"])
    assert all(item["latency_seconds"] >= 0 for item in report["cases"])
    assert report["summary"]["pass_rate"] == 1
    assert len(report["dataset_hash"]) == 64
    assert report["settings"]["service"] == SERVICE
    for invocation, case_id in zip(route.calls, expected_ids, strict=True):
        assert invocation.request.headers["Authorization"] == "Bearer ci-token"
        assert json.loads(invocation.request.content) == {
            "service": SERVICE,
            "input": {"query": f"Question {case_id}?"},
        }


@respx.mock
def test_assertion_failure_and_gateway_errors_are_distinct(tmp_path: Path) -> None:
    path = dataset(
        tmp_path / "mixed.yaml",
        case("assertions", contains=["Paris"], exact={"answer": True}, schema={"required": ["x"]}),
        case("timeout", contains=["Paris"]),
        case("protocol", contains=["Paris"]),
    )
    respx.post(URL).mock(
        side_effect=[
            response({"answer": 1}),
            httpx.ReadTimeout("timed out"),
            httpx.Response(200, json={"service": SERVICE}),
        ],
    )
    result = run(path)
    assert result.exit_code == 1, result.output
    report = json.loads(result.stdout)
    assert report["summary"]["assertion_failures"] == 1
    assert report["summary"]["transport_errors"] == 2
    assertion, timeout, protocol = report["cases"]
    assert assertion["status"] == "assertion_failed"
    assert "contains" in assertion["assertion_failures"][0]
    assert "exact" in assertion["assertion_failures"][1]
    assert "Schema failed" in assertion["assertion_failures"][2]
    assert assertion["transport_error"] is None
    for item in (timeout, protocol):
        assert item["status"] == "transport_error"
        assert item["assertion_failures"] == []
        assert item["transport_error"]


@pytest.mark.parametrize(
    ("minimum", "maximum", "exit_code", "failures"),
    [("0.5", "2", 0, 0), ("0.51", "2", 3, 1), ("0.5", "1.9", 3, 1), ("0.51", "1.9", 3, 2)],
)
@respx.mock
def test_thresholds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    minimum: str,
    maximum: str,
    exit_code: int,
    failures: int,
) -> None:
    times = iter([0.0, 1.0, 2.0, 5.0])
    monkeypatch.setattr("agentic_mesh_cli.evaluation.runs.monotonic", lambda: next(times))
    path = dataset(tmp_path / "thresholds.yaml", case("hit", exact=1), case("miss", exact=2))
    respx.post(URL).mock(side_effect=[response(1), response(3)])

    result = run(
        path, "--min-pass-rate", minimum, "--max-avg-latency", maximum, "--save", "thresholds"
    )
    assert result.exit_code == exit_code, result.output
    report = json.loads(result.stdout)
    assert report["summary"]["pass_rate"] == 0.5
    assert report["summary"]["avg_latency_seconds"] == 2
    assert len(report["threshold_failures"]) == failures
    assert json.loads((tmp_path / "eval-runs" / "thresholds.json").read_text()) == report


@respx.mock
def test_save_and_compare_by_id(tmp_path: Path) -> None:
    path = dataset(tmp_path / "compare.yaml", case("common", exact=1), case("old", exact=1))
    respx.post(URL).mock(side_effect=[response(1), response(1), response(1), response(2)])

    baseline = run(path, "--save", "baseline")
    assert baseline.exit_code == 0, baseline.output

    args = ["eval", "compare", "baseline", "baseline", "--json"]
    unchanged = runner.invoke(app, args)
    assert unchanged.exit_code == 0, unchanged.output
    assert json.loads(unchanged.stdout)["dataset_changed"] is False
    assert unchanged.stderr == ""

    dataset(path, case("new", exact=1), case("common", exact=1))
    candidate = run(path, "--save", "candidate")
    assert candidate.exit_code == 0, candidate.output
    artifact = json.loads((tmp_path / "eval-runs" / "candidate.json").read_text())
    assert artifact == json.loads(candidate.stdout)
    assert "ci-token" not in candidate.stdout

    result = runner.invoke(app, ["eval", "compare", "baseline", "candidate", "--json"])
    assert result.exit_code == 0, result.output
    assert "Dataset changed" in result.stderr
    report = json.loads(result.stdout)
    assert report["dataset_changed"] is True
    assert report["baseline_dataset_hash"] != report["candidate_dataset_hash"]
    compared = {item["id"]: item for item in report["cases"]}
    assert compared["common"]["baseline_status"] == "passed"
    assert compared["common"]["candidate_status"] == "assertion_failed"
    assert isinstance(compared["common"]["latency_delta_seconds"], float)
    assert compared["new"]["baseline_status"] is None
    assert compared["old"]["candidate_status"] is None


@respx.mock
def test_invalid_inputs_and_authentication(tmp_path: Path) -> None:
    path = dataset(tmp_path / "a.yaml", case("a", exact=1))
    dataset(tmp_path / "b.yml", case("a", exact=2))
    duplicate = run(tmp_path)
    assert duplicate.exit_code == 2, duplicate.output
    assert "Duplicate case ID" in duplicate.stderr
    for options in (
        ("--save", "../outside"),
        ("--min-pass-rate", "nan"),
        ("--max-avg-latency", "inf"),
    ):
        assert run(path, *options).exit_code == 2
    assert not respx.calls

    respx.post(URL).respond(401)
    rejected = run(path)
    assert rejected.exit_code == 4, rejected.output
    assert "Token rejected" in rejected.stderr
