"""Load evaluation datasets and check deterministic assertions."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator
from referencing import Registry
from referencing.exceptions import Unresolvable

from agentic_mesh_cli.core.errors import UsageError

NonEmptyText = Annotated[str, Field(min_length=1)]


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    id: NonEmptyText
    query: NonEmptyText
    contains: list[NonEmptyText] = Field(default_factory=list)
    exact: JsonValue = None
    response_schema: dict[str, JsonValue] | bool | None = Field(default=None, alias="schema")

    @model_validator(mode="after")
    def validate_assertions(self) -> "Case":
        if not self.id.strip() or not self.query.strip():
            raise ValueError("case ID and query must be nonblank")
        self.query.encode("utf-8")
        if "response_schema" in self.model_fields_set:
            if self.response_schema is None:
                raise ValueError("schema must be a JSON Schema object or boolean")
            try:
                Draft202012Validator.check_schema(self.response_schema)
            except SchemaError as exc:
                location = ".".join(map(str, exc.absolute_path)) or "<root>"
                raise ValueError(f"invalid JSON Schema at {location}: {exc.message}") from None
        if not (
            self.contains or "exact" in self.model_fields_set or self.response_schema is not None
        ):
            raise ValueError(
                "case must specify at least one assertion (contains, exact, or schema)"
            )
        return self


class DatasetFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: NonEmptyText
    cases: list[Case]


@dataclass(frozen=True)
class Dataset:
    names: list[str]
    dataset_hash: str
    cases: list[Case]


def _read_dataset(path: Path, raw: bytes) -> DatasetFile:
    try:
        payload = yaml.safe_load(raw.decode("utf-8"))
        if payload is None:
            return DatasetFile(name=path.stem, cases=[])
        return DatasetFile.model_validate(payload)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        details = [".".join(map(str, error["loc"])) + ": " + error["msg"] for error in errors]
        raise UsageError(f"Invalid dataset {path}: " + "; ".join(details)) from None
    except (yaml.YAMLError, UnicodeError, ValueError, RecursionError) as exc:
        raise UsageError(f"Invalid YAML dataset {path}: {exc}") from None


def load_dataset(path: Path) -> Dataset:
    """Read one file or the immediate YAML files in a directory in filename order."""
    names: list[str] = []
    cases: dict[str, Case] = {}
    digest = sha256()
    try:
        paths = (
            sorted(
                file
                for file in path.iterdir()
                if file.suffix.lower() in {".yaml", ".yml"} and file.is_file()
            )
            if path.is_dir()
            else [path]
        )
        for file in paths:
            raw = file.read_bytes()
            # Frame each file digest so the aggregate depends on file boundaries and contents.
            digest.update(sha256(raw).digest())
            dataset = _read_dataset(file, raw)
            names.append(dataset.name)
            for case in dataset.cases:
                if case.id in cases:
                    raise UsageError(f"Duplicate case ID {case.id!r} in {file}.")
                cases[case.id] = case
    except OSError as exc:
        raise UsageError(f"Could not read dataset {path}: {exc}") from None
    return Dataset(names=names, dataset_hash=digest.hexdigest(), cases=list(cases.values()))


def assertion_failures(case: Case, output: JsonValue) -> list[str]:
    failures = []
    if case.contains:
        answer = output.get("answer") if isinstance(output, dict) else output
        if isinstance(answer, str):
            failures.extend(
                f"Missing required phrase {phrase!r}."
                for phrase in case.contains
                if phrase not in answer
            )
        else:
            failures.append("Expected a text output or string output.answer for contains.")
    if "exact" in case.model_fields_set and not Draft202012Validator(
        {"const": case.exact}
    ).is_valid(output):
        failures.append("Output did not equal the exact value.")
    if case.response_schema is not None:
        validator = Draft202012Validator(case.response_schema, registry=Registry())
        try:
            for error in validator.iter_errors(output):
                failures.append(f"Schema failed at {error.json_path} ({error.validator}).")
        except (Unresolvable, RecursionError) as exc:
            raise UsageError(f"Could not evaluate schema for case {case.id!r}: {exc}") from None
    return failures
