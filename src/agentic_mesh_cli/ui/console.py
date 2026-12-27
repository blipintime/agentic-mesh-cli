"""Console output helpers separating stdout results from stderr diagnostics."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

from rich.console import Console
from rich.markup import escape


@dataclass
class OutputContext:
    """Shared output and profile context passed through Typer commands."""

    quiet: bool = False
    verbose: bool = False
    no_color: bool = False
    json_output: bool = False
    profile: str | None = None

    @property
    def stdout(self) -> Console:
        return Console(
            stderr=False,
            no_color=self.no_color or self.json_output,
            highlight=not self.json_output,
            soft_wrap=self.json_output,
        )

    @property
    def stderr(self) -> Console:
        return Console(stderr=True, no_color=self.no_color)

    def emit_json(self, payload: Any) -> None:
        """Emit a single parseable JSON document to stdout."""
        # Use print directly to avoid Rich wrapping or ANSI injection.
        print(json.dumps(payload, indent=2, sort_keys=True))

    def info(self, message: str) -> None:
        """Write a diagnostic message to stderr unless quiet or JSON mode is active."""
        if not self.quiet and not self.json_output:
            self.stderr.print(message)

    def warn(self, message: str) -> None:
        """Write a warning message to stderr unless quiet."""
        if not self.quiet:
            self.stderr.print(f"[yellow]Warning:[/yellow] {message}")

    def debug(self, message: str) -> None:
        """Write a verbose diagnostic message to stderr when --verbose is enabled."""
        if self.verbose and not self.quiet:
            self.stderr.print(f"[dim]{message}[/dim]")

    def error(self, message: str, *, hint: str | None = None) -> None:
        """Write an error (and optional actionable hint) to stderr."""
        if self.json_output:
            err: dict[str, str] = {"error": message}
            if hint:
                err["hint"] = hint
            print(json.dumps(err), file=sys.stderr)
            return
        self.stderr.print(f"[red]Error:[/red] {escape(message)}")
        if hint:
            self.stderr.print(f"[dim]Hint:[/dim] {escape(hint)}")
