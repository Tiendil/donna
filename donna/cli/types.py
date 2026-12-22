import pathlib
from collections.abc import Sequence
from typing import Annotated

import typer
from llm_tool_cli.cli.errors import InvalidArguments
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.paths import PathInput

from donna.domain import errors as domain_errors
from donna.domain.artifact_ids import (
    ARTIFACT_SECTION_DELIMITER,
    ArtifactId,
    ArtifactSectionId,
    validate_artifact_id,
)
from donna.domain.constants import DONNA_ARTIFACT_EXTENSION
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId
from donna.machine.templates import RenderMode
from donna.workspaces import paths as workspace_paths
from donna.workspaces.artifacts import has_donna_artifact_extension


def _parse_raw_artifact_path(value: str) -> str:
    if not value:
        raise typer.BadParameter("Artifact path must not be empty.")
    return value


@unwrap_to_error
def parse_artifact_id_argument(value: str, project_root: PathInput) -> Result[ArtifactId]:
    artifact_path = workspace_paths.normalize_project_path(
        value, project_root, cwd=PathInput(pathlib.Path.cwd())
    ).unwrap()

    if validate_artifact_id(artifact_path):
        return Ok(ArtifactId(artifact_path))

    # Distinguish an accidental section ID from a file with the wrong extension.
    if not has_donna_artifact_extension(artifact_path.rsplit(ARTIFACT_SECTION_DELIMITER, maxsplit=1)[0]):
        raise typer.BadParameter(
            f"Unsupported artifact extension for '{artifact_path}'. Use '*{DONNA_ARTIFACT_EXTENSION}'."
        )

    return Err([domain_errors.InvalidIdFormat(id_type=ArtifactId.__name__, value=value)])


def parse_artifact_section_id_argument(value: str, project_root: PathInput) -> Result[ArtifactSectionId]:
    return workspace_paths.normalize_artifact_section_id(value, project_root, cwd=PathInput(pathlib.Path.cwd()))


def parse_variable_assignments(values: Sequence[str]) -> Result[dict[VariableName, str]]:
    """Split each --var at the first equals sign and preserve the value for its declared type."""
    assignments: dict[VariableName, str] = {}
    for index, value in enumerate(values, start=1):
        raw_name, separator, text = value.partition("=")
        if not separator:
            reason = f"Assignment {index} for `--var` is missing `=`."
            return Err([InvalidArguments(reason=reason, ways_to_fix=["Use `--var NAME=VALUE`."])])

        parsed = VariableName.parse(raw_name)
        if parsed.is_err():
            reason = f"Invalid input name {raw_name!r} in `--var`."
            [error] = parsed.unwrap_err()
            hints = [hint.format(error=error) for hint in error.ways_to_fix]
            return Err([InvalidArguments(reason=reason, ways_to_fix=hints)])
        name = parsed.unwrap()
        if name in assignments:
            return Err([InvalidArguments(reason=f"Received `--var` more than once for `{name}`.")])
        assignments[name] = text
    return Ok(assignments)


def _parse_action_request_id(value: str) -> ActionRequestId:
    try:
        return ActionRequestId(value)
    except ValueError as exc:
        message = f"Invalid action request ID. Copy the `{ActionRequestId.prefix}-...` ID from `donna details`."
        raise typer.BadParameter(message) from exc


def _parse_input_path(value: str) -> PathInput:
    if value == "-":
        return PathInput(pathlib.Path("-"))

    path = pathlib.Path(value).expanduser()
    if not path.exists():
        raise typer.BadParameter(f"Input path '{value}' does not exist.")
    if not path.is_file():
        raise typer.BadParameter(f"Input path '{value}' is not a file.")

    if not path.is_absolute():
        path = path.resolve()

    return PathInput(path)


ActionRequestIdArgument = Annotated[
    ActionRequestId,
    typer.Argument(
        parser=_parse_action_request_id,
        metavar="ACTION_REQUEST_ID",
        help="Use the action_request_id shown for this request by the details command.",
    ),
]


ArtifactIdArgument = Annotated[
    str,
    typer.Argument(
        parser=_parse_raw_artifact_path,
        help=(
            "Artifact path with the Donna artifact extension "
            "(e.g., '@/workflows/polish.donna.md' or './workflows/polish.donna.md')."
        ),
    ),
]


WorkflowIdArgument = Annotated[
    str,
    typer.Argument(
        parser=_parse_raw_artifact_path,
        metavar="WORKFLOW",
        help="Workflow path from 'donna list', for example '@/workflows/example.donna.md'.",
    ),
]


ArtifactIdsArgument = Annotated[
    list[str] | None,
    typer.Argument(
        parser=_parse_raw_artifact_path,
        help=(
            "Artifact paths with the Donna artifact extension "
            "(e.g., '@/workflows/polish.donna.md' or './workflows/polish.donna.md')."
        ),
    ),
]


ArtifactSectionIdArgument = Annotated[
    str,
    typer.Argument(
        parser=_parse_raw_artifact_path,
        metavar="ARTIFACT:SECTION",
        help="Use the selected destination, for example '@/workflows/example.donna.md:finish'.",
    ),
]


VariableAssignmentsOption = Annotated[
    list[str] | None,
    typer.Option(
        "--var",
        metavar="NAME=VALUE",
        help="Set one variable. Repeat for different names.",
    ),
]


RenderModeOption = Annotated[
    RenderMode,
    typer.Option(
        "--mode",
        help="Artifact render mode to use. Examples: --mode=view, --mode=execute, --mode=analysis.",
    ),
]


InputPathArgument = Annotated[
    PathInput,
    typer.Argument(
        parser=_parse_input_path,
        help="Path to an existing local file used as input, or '-' to read from stdin.",
    ),
]


ProjectDirArgument = Annotated[
    pathlib.Path | None,
    typer.Argument(
        exists=True,
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
        help="Optional project directory. Defaults to the current working directory.",
    ),
]
