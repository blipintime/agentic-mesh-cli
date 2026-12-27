"""Ask the gateway's QA services a question."""

from __future__ import annotations

import math
from time import monotonic
from typing import Annotated, TypeGuard

import typer
from rich.markup import escape

from agentic_mesh_cli.client.gateway import (
    DEFAULT_TIMEOUT_SECONDS,
    QA_STREAMING_SERVICE,
    GatewayClient,
)
from agentic_mesh_cli.core.config import load_env_settings, resolve_target
from agentic_mesh_cli.core.credentials import require_access_token
from agentic_mesh_cli.core.errors import InterruptedError, MeshError, UsageError, raise_as_exit
from agentic_mesh_cli.ui.console import OutputContext

QUESTION_LIMIT = 4000
CONTEXT_SEPARATOR = "\n\n"
STREAM_TIMEOUT_SECONDS = 135.0


def _question_length(text: str) -> int:
    # HTML textarea maxlength counts UTF-16 code units.
    try:
        return len(text.encode("utf-16-le")) // 2
    except UnicodeError:
        raise UsageError("Questions and piped context must contain valid Unicode text.") from None


def _validate_question(question: str, label: str) -> str:
    if _question_length(question) > QUESTION_LIMIT:
        raise UsageError(
            f"{label} exceeds the 4,000-character limit.", hint="Shorten the question."
        )
    if not question.strip():
        raise UsageError(f"{label} cannot be blank.")
    return question.strip()


def _append_context(question: str) -> str:
    stdin = typer.get_text_stream("stdin")
    if stdin.isatty():
        return question
    budget = QUESTION_LIMIT - _question_length(question) - len(CONTEXT_SEPARATOR)
    try:
        context = stdin.read(max(budget, 0) + 1)
    except (OSError, UnicodeError):
        raise UsageError("Could not read piped context as text.") from None
    if not context:
        return question
    if _question_length(context) > budget:
        raise UsageError(
            "The question and piped context exceed the 4,000-character limit.",
            hint="Pipe only the relevant lines or shorten the question.",
        )
    return question + CONTEXT_SEPARATOR + context


def _valid_text(value: object) -> TypeGuard[str]:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def _answers(output: object, *, paired: bool = False) -> list[str]:
    if isinstance(output, dict):
        answers = output.get("answers") if paired else [output.get("answer")]
        if (
            isinstance(answers, list)
            and len(answers) == (2 if paired else 1)
            and all(_valid_text(answer) and answer.strip() for answer in answers)
        ):
            return answers
    raise MeshError("Gateway returned an invalid QA answer.")


def _stream_answer(client: GatewayClient, query: str, token: str, out: OutputContext) -> None:
    start = monotonic()
    first_text: float | None = None
    with client.stream_answer(query, token) as events:
        for event in events:
            if event.event not in {"status", "chunk", "done", "error"}:
                continue
            try:
                data = event.json()
            except (ValueError, RecursionError):
                data = None
            if not isinstance(data, dict):
                raise MeshError(f"Gateway returned an invalid {event.event} event.")

            if event.event == "error":
                status = data.get("status_code")
                message = data.get("message")
                if type(status) is not int or not _valid_text(message) or not message.strip():
                    raise MeshError("Gateway returned an invalid error event.")
                raise MeshError(f"Gateway stream failed (HTTP {status}): {message}")

            if event.event == "status":
                message = data.get("message")
                if not _valid_text(message) or not message.strip():
                    raise MeshError("Gateway returned an invalid status event.")
                if not out.quiet:
                    out.stderr.print(message, markup=False, highlight=False)
            elif event.event == "chunk":
                chunk = data.get("text")
                if not _valid_text(chunk):
                    raise MeshError("Gateway returned an invalid chunk event.")
                if chunk and first_text is None:
                    first_text = monotonic()
                if not out.json_output:
                    print(chunk, end="", flush=True)
            else:
                answer = _answers(data.get("output"))[0]
                completed = monotonic()
                first_elapsed = (first_text if first_text is not None else completed) - start
                total_elapsed = completed - start
                out.debug(f"Time to first text {first_elapsed:.3f}s, total {total_elapsed:.3f}s.")
                if out.json_output:
                    out.emit_json(
                        {
                            "service": QA_STREAMING_SERVICE,
                            "output": {"answer": answer},
                            "metadata": {
                                "time_to_first_text_seconds": first_elapsed,
                                "elapsed_seconds": total_elapsed,
                            },
                        }
                    )
                elif first_text is None:
                    print(answer)
                return
    raise MeshError(
        "Gateway stream ended before the done event.",
        hint="Check the gateway connection and retry the question.",
    )


def ask_command(
    ctx: typer.Context,
    question: Annotated[str, typer.Argument(help="Question to send to the gateway.")],
    other: Annotated[str | None, typer.Option(help="Ask a second question in parallel.")] = None,
    stream: Annotated[bool, typer.Option(help="Stream answer text as it arrives.")] = False,
    timeout: Annotated[
        float | None,
        typer.Option(help="HTTP timeout in seconds (default 35, or 135 with --stream)."),
    ] = None,
    profile: Annotated[
        str | None, typer.Option("--profile", "-p", help="Profile to use for the question.")
    ] = None,
    json_output: Annotated[
        bool, typer.Option("--json", help="Emit the completed answer in a single JSON document.")
    ] = False,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Show request and stream timing diagnostics.")
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", "-q", help="Suppress stream status and other diagnostics.")
    ] = False,
    no_color: Annotated[
        bool, typer.Option("--no-color", help="Disable ANSI color output.")
    ] = False,
) -> None:
    """Ask one or two questions of up to 4,000 characters each.

    Piped stdin is appended to the first question and sent to the selected
    gateway. It may reach a model provider.
    """
    out: OutputContext = ctx.obj
    out.json_output = out.json_output or json_output
    out.verbose = out.verbose or verbose
    out.quiet = out.quiet or quiet
    out.no_color = out.no_color or no_color
    try:
        if stream and other is not None:
            raise UsageError("--other and --stream cannot be combined.")
        if timeout is None:
            timeout = STREAM_TIMEOUT_SECONDS if stream else DEFAULT_TIMEOUT_SECONDS
        if not math.isfinite(timeout) or timeout <= 0:
            raise UsageError("--timeout must be a positive, finite number of seconds.")

        query = _validate_question(question, "Question")
        inputs = {"query": query}
        service = "qa.answer"
        if other is not None:
            inputs["other_query"] = _validate_question(other, "Other question")
            service = "qa.answer.langchain"
        elif stream:
            service = QA_STREAMING_SERVICE
        inputs["query"] = _append_context(query)

        env = load_env_settings()
        target = resolve_target(profile=profile if profile is not None else out.profile, env=env)
        token = require_access_token(target, env)
        out.debug(escape(f"Invoking {service!r} on {target.url} (profile {target.profile!r})."))
        with GatewayClient(target.url, timeout=timeout) as client:
            if stream:
                _stream_answer(client, inputs["query"], token, out)
            else:
                result = client.invoke(service, inputs, token, include_error_detail=False)
                answers = _answers(result["output"], paired=other is not None)
                if out.json_output:
                    out.emit_json(result)
                else:
                    print("\n\n".join(answers))
    except MeshError as exc:
        raise_as_exit(exc, out)
    except KeyboardInterrupt:
        raise_as_exit(InterruptedError("Interrupted."), out)
