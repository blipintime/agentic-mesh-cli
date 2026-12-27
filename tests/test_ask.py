"""Offline fixtures for the gateway QA services."""

import json
import sys
from collections.abc import Iterator
from io import StringIO
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from agentic_mesh_cli.cli import app
from agentic_mesh_cli.commands import ask

runner = CliRunner()
URL = "http://127.0.0.1:8000/api/invoke"
STREAM_SERVICE = "qa.answer.streaming"
SSE_HEADERS = {"Content-Type": "text/event-stream; charset=utf-8"}


@pytest.fixture(autouse=True)
def ask_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTIC_MESH_CONFIG_FILE", str(tmp_path / "mesh.json"))
    monkeypatch.delenv("AGENTIC_MESH_API_URL", raising=False)
    monkeypatch.setenv("AGENTIC_MESH_ACCESS_TOKEN", "ci-token")


def frame(event: str, **payload: object) -> bytes:
    data = json.dumps({"service": STREAM_SERVICE, **payload}, ensure_ascii=False)
    return f"event: {event}\r\ndata: {data}\r\n\r\n".encode()


STATUS = frame("status", stage="generating", message="Generating answer")
CHUNK = frame("chunk", text="Blue 日本語.")
DONE = frame("done", stage="completed", output={"answer": "Blue 日本語."})


@respx.mock
def test_single_question_and_context() -> None:
    route = respx.post(URL).respond(json={"service": "qa.answer", "output": {"answer": "Blue."}})
    result = runner.invoke(app, ["ask", "  Why?  ", "--verbose"], input="private-source\n")

    assert result.exit_code == 0, result.output
    assert result.stdout == "Blue.\n"
    assert "Invoking" in result.stderr
    assert "private-source" not in result.stderr
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer ci-token"
    assert json.loads(request.content) == {
        "service": "qa.answer",
        "input": {"query": "Why?\n\nprivate-source\n"},
    }


@pytest.mark.parametrize("json_output", [False, True])
@respx.mock
def test_paired_questions_preserve_order(json_output: bool) -> None:
    envelope = {"service": "qa.answer.langchain", "output": {"answers": ["Z first.", "A second."]}}
    route = respx.post(URL).respond(json=envelope)
    args = ["ask", "One?", "--other", "Two?"]
    if json_output:
        args = ["--json", *args]
    result = runner.invoke(app, args, input="Context")

    assert result.exit_code == 0, result.output
    if json_output:
        assert json.loads(result.stdout) == envelope
    else:
        assert result.stdout == "Z first.\n\nA second.\n"
    assert json.loads(route.calls.last.request.content) == {
        "service": "qa.answer.langchain",
        "input": {"query": "One?\n\nContext", "other_query": "Two?"},
    }


@pytest.mark.parametrize(
    ("question", "options", "stdin", "message"),
    [
        ("Q", ["--other", "Second?", "--stream"], None, "cannot be combined"),
        ("x" * 4001, [], None, "4,000-character limit"),
        ("Q", ["--other", "x" * 4001], None, "4,000-character limit"),
        ("Q", [], "x" * 3998, "Pipe only the relevant lines"),
        ("x" * 4000, [], "\n", "4,000-character limit"),
        ("😀" * 2001, [], None, "4,000-character limit"),
        ("Q", [], "😀" * 1999, "4,000-character limit"),
        (" ", [], None, "cannot be blank"),
        ("Q", ["--other", " "], None, "cannot be blank"),
        ("Q", ["--timeout", "0"], None, "positive, finite"),
        ("Q", ["--timeout", "nan"], None, "positive, finite"),
        ("Q", ["--timeout", "inf"], None, "positive, finite"),
    ],
)
@respx.mock(assert_all_called=False)
def test_invalid_arguments(
    question: str, options: list[str], stdin: str | None, message: str
) -> None:
    result = runner.invoke(app, ["ask", question, *options], input=stdin)

    assert result.exit_code == 2, result.output
    assert message in result.stderr
    assert not respx.calls


@respx.mock
def test_question_and_context_at_limit() -> None:
    route = respx.post(URL).respond(json={"service": "qa.answer", "output": {"answer": "Yes."}})
    context = "😀" * 1998 + "x"
    result = runner.invoke(app, ["ask", "Q"], input=context)

    assert result.exit_code == 0, result.output
    assert json.loads(route.calls.last.request.content)["input"]["query"] == f"Q\n\n{context}"


def test_context_read_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    class LongPipe:
        def isatty(self) -> bool:
            return False

        def read(self, size: int) -> str:
            assert size == 3998
            return "x" * size

    monkeypatch.setattr(ask.typer, "get_text_stream", lambda _: LongPipe())
    result = runner.invoke(app, ["ask", "Q"])

    assert result.exit_code == 2
    assert "Pipe only the relevant lines" in result.stderr


@pytest.mark.parametrize("mode", ["text", "json", "quiet"])
@respx.mock
def test_stream_output_and_timings(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    data = STATUS + frame("chunk", text="Blue ") + frame("chunk", text="日本語. ") + DONE
    route = respx.post(URL).respond(content=data, headers=SSE_HEADERS)
    timestamps = iter([10.0, 10.25, 12.5])
    monkeypatch.setattr(ask, "monotonic", lambda: next(timestamps))
    flags = {"json": ["--json"], "text": ["--verbose"], "quiet": ["--quiet", "--verbose"]}
    result = runner.invoke(app, ["ask", "Why?", "--stream", *flags[mode]])

    assert result.exit_code == 0, result.output
    if mode == "json":
        assert json.loads(result.stdout) == {
            "service": STREAM_SERVICE,
            "output": {"answer": "Blue 日本語."},
            "metadata": {"time_to_first_text_seconds": 0.25, "elapsed_seconds": 2.5},
        }
    else:
        assert result.stdout == "Blue 日本語. "
    if mode == "quiet":
        assert result.stderr == ""
    else:
        assert "Generating answer" in result.stderr
    if mode == "text":
        assert "Time to first text 0.250s, total 2.500s" in result.stderr
    request = route.calls.last.request
    assert request.headers["Accept"] == "text/event-stream"
    assert request.headers["Authorization"] == "Bearer ci-token"
    assert json.loads(request.content) == {"service": STREAM_SERVICE, "input": {"query": "Why?"}}
    assert request.extensions["timeout"]["read"] == 135


@pytest.mark.parametrize(
    ("tail", "message"),
    [
        (
            frame("error", stage="failed", status_code=504, message="Service deadline exceeded"),
            "Service deadline exceeded",
        ),
        (b"", "ended before the done event"),
        (DONE.rstrip(), "ended before the done event"),
        (frame("done", output={"answer": 12}), "invalid QA answer"),
        (frame("chunk", text={"answer": "Blue"}), "invalid chunk event"),
        (b"event: done\ndata: {\n\n", "invalid done event"),
        (frame("status", message=[]), "invalid status event"),
        (frame("error", message="Failure"), "invalid error event"),
    ],
)
@respx.mock
def test_failed_stream_yields_no_json_result(tail: bytes, message: str) -> None:
    respx.post(URL).respond(content=STATUS + CHUNK + tail, headers=SSE_HEADERS)
    result = runner.invoke(app, ["ask", "Why?", "--stream", "--json"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert message in result.stderr


@pytest.mark.parametrize(
    "failure", [KeyboardInterrupt, httpx.ReadTimeout, httpx.RemoteProtocolError]
)
@respx.mock
def test_live_chunk_and_stream_cleanup(
    failure: type[BaseException],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = False

    class BrokenStream(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            index = CHUNK.index("日".encode()) + 1
            yield STATUS + CHUNK[:index]
            yield CHUNK[index:]
            assert capsys.readouterr().out == "Blue 日本語."
            raise failure("Mock stream failure")

        def close(self) -> None:
            nonlocal closed
            closed = True

    route = respx.post(URL).mock(
        return_value=httpx.Response(200, headers=SSE_HEADERS, stream=BrokenStream())
    )
    monkeypatch.setattr(sys, "argv", ["mesh", "ask", "Why?", "--stream", "--timeout", "2.5"])
    with StringIO() as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        with pytest.raises(SystemExit) as exit_info:
            app()

    assert exit_info.value.code == (130 if failure is KeyboardInterrupt else 1)
    expected = {
        KeyboardInterrupt: "Interrupted",
        httpx.ReadTimeout: "timed out",
        httpx.RemoteProtocolError: "failed before the done event",
    }
    assert expected[failure] in capsys.readouterr().err
    assert closed
    assert route.calls.last.request.extensions["timeout"]["read"] == 2.5


@pytest.mark.parametrize(
    ("options", "output"),
    [
        ([], None),
        ([], {"answer": ""}),
        ([], {"answer": 7}),
        (["--other", "Second?"], {"answers": ["Only one"]}),
        (["--other", "Second?"], {"answers": ["First", {}]}),
    ],
)
@respx.mock
def test_malformed_qa_envelope(options: list[str], output: object) -> None:
    service = "qa.answer.langchain" if options else "qa.answer"
    respx.post(URL).respond(json={"service": service, "output": output})
    result = runner.invoke(app, ["ask", "Why?", *options])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "invalid QA answer" in result.stderr


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [(200, 1, "text/event-stream"), (401, 4, "Token rejected"), (503, 1, "service unavailable")],
)
@respx.mock
def test_stream_http_errors(status: int, code: int, message: str) -> None:
    respx.post(URL).respond(status, json={"detail": "private-source"})
    result = runner.invoke(app, ["ask", "Why?", "--stream"], input="private-source")

    assert result.exit_code == code
    assert result.stdout == ""
    assert message in result.stderr
    assert "private-source" not in result.stderr
