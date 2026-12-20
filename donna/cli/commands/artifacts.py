from typing import Annotated

import click
import typer
from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.result import Err
from llm_tool_cli.output import output
from llm_tool_cli.paths import PathInput
from llm_tool_cli.protocol.cell_shortcuts import operation_succeeded

from donna.cli.application import app
from donna.cli.types import (
    ArtifactIdArgument,
    ArtifactIdsArgument,
    RenderModeOption,
    WorkflowIdArgument,
    parse_artifact_id_argument,
)
from donna.cli.utils import command_context
from donna.machine.caches import caches
from donna.machine.templates import RENDER_CONTEXT_VIEW
from donna.runtime import artifacts as runtime_artifacts
from donna.runtime import sessions


@app.command(name="list", help="List workflow summaries. Use 'describe WORKFLOW' for the run command.")
def list_(
    typer_context: typer.Context,
) -> None:
    with command_context(typer_context), sessions.active_task_scope():
        output.get().journal("List artifacts").unwrap()

        artifacts = caches.get().artifacts.list(RENDER_CONTEXT_VIEW).unwrap()

        output.get().emit([artifact.status_cell() for artifact in artifacts]).unwrap()


@app.command(
    help="Show inputs, declared outputs and the run command without starting a workflow. Use a path from 'donna list'."
)
def describe(typer_context: typer.Context, workflow_path: WorkflowIdArgument) -> None:
    with command_context(typer_context):
        workflow_id = parse_artifact_id_argument(workflow_path, PathInput(project_config.get().project_dir)).unwrap()
        runtime_artifacts.describe(workflow_id).unwrap()


@app.command(help="Render an artifact with the selected render mode and output a Markdown cell.")
def render(
    typer_context: typer.Context,
    artifact_path: ArtifactIdArgument,
    mode: RenderModeOption,
) -> None:
    with command_context(typer_context):
        artifact_id = parse_artifact_id_argument(artifact_path, PathInput(project_config.get().project_dir)).unwrap()
        runtime_artifacts.render(artifact_id, mode).unwrap()


@app.command(help="Validate the given artifact ids, or validate every discovered artifact with --all.")
def validate(  # noqa: CCR001
    typer_context: typer.Context,
    artifact_paths: ArtifactIdsArgument = None,
    all_artifacts: Annotated[
        bool,
        typer.Option("--all", help="Validate every discovered artifact."),
    ] = False,
) -> None:
    with command_context(typer_context):
        if all_artifacts and artifact_paths:
            raise click.UsageError("Pass artifact ids or --all, not both.")

        if not all_artifacts and not artifact_paths:
            raise click.UsageError("Pass artifact ids or --all.")

        artifact_ids = [
            parse_artifact_id_argument(artifact_path, PathInput(project_config.get().project_dir)).unwrap()
            for artifact_path in artifact_paths or ()
        ]
        with sessions.active_task_scope():
            if all_artifacts:
                output.get().journal("Validate all artifacts").unwrap()
                artifacts = caches.get().artifacts.list(RENDER_CONTEXT_VIEW).unwrap()
            else:
                output.get().journal(
                    f"Validate artifacts {', '.join(f'`{artifact_id}`' for artifact_id in artifact_ids)}"
                ).unwrap()
                artifacts = [
                    caches.get().artifacts.load(artifact_id, RENDER_CONTEXT_VIEW).unwrap()
                    for artifact_id in artifact_ids
                ]

            errors = []

            for artifact in artifacts:
                result = artifact.validate_artifact()
                if result.is_err():
                    errors.extend(result.unwrap_err())

            if errors:
                Err(errors).unwrap()

            output.get().emit([operation_succeeded("All artifacts are valid")]).unwrap()
