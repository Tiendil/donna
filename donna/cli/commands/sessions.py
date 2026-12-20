import typer
from llm_tool_cli.config.project import project_config
from llm_tool_cli.paths import PathInput

from donna.cli.application import app
from donna.cli.types import (
    ActionRequestIdArgument,
    ArtifactSectionIdArgument,
    VariableAssignmentsOption,
    WorkflowIdArgument,
    parse_artifact_id_argument,
    parse_artifact_section_id_argument,
    parse_variable_assignments,
)
from donna.cli.utils import command_context
from donna.runtime import sessions


@app.command(name="new-session", help="Create fresh session state.")
def new_session(context: typer.Context) -> None:
    with command_context(context):
        sessions.new_session().unwrap()


@app.command(
    name="continue",
    help=(
        "Retry a failed operation or advance queued work for the active workflow. "
        "Only on retry, use --var to set variables declared by the workflow or the failed operation. "
        "Omitted variables keep their saved values."
    ),
)
def continue_(context: typer.Context, variables: VariableAssignmentsOption = None) -> None:
    with command_context(context):
        assignments = parse_variable_assignments(variables or []).unwrap()
        sessions.continue_(assignments).unwrap()


@app.command(help="Show pending request counts and whether the active workflow is waiting for a retry.")
def status(context: typer.Context) -> None:
    with command_context(context):
        sessions.status().unwrap()


@app.command(help="Show session status and full action requests, including completion commands.")
def details(context: typer.Context) -> None:
    with command_context(context):
        sessions.details().unwrap()


@app.command(
    help=(
        "Run a workflow in the current session. "
        "Use --var only for workflow inputs. Check 'describe WORKFLOW' for the required and optional inputs."
    )
)
def run(
    context: typer.Context, workflow_path: WorkflowIdArgument, variables: VariableAssignmentsOption = None
) -> None:
    with command_context(context):
        workflow_id = parse_artifact_id_argument(workflow_path, PathInput(project_config.get().project_dir)).unwrap()
        inputs = parse_variable_assignments(variables or []).unwrap()
        sessions.start_workflow(workflow_id, inputs).unwrap()


@app.command(
    name="complete-action-request",
    help=(
        "Complete a request using its ID and a destination from 'donna details'. "
        "Use --var for the destination's inputs. Supply each input without a current workflow value or local default. "
        "The operation runs immediately if the workflow is active or when it resumes."
    ),
)
def complete_action_request(
    context: typer.Context,
    request_id: ActionRequestIdArgument,
    next_operation_path: ArtifactSectionIdArgument,
    variables: VariableAssignmentsOption = None,
) -> None:
    with command_context(context):
        next_operation_id = parse_artifact_section_id_argument(
            next_operation_path, PathInput(project_config.get().project_dir)
        ).unwrap()
        inputs = parse_variable_assignments(variables or []).unwrap()
        sessions.complete_action_request(request_id, next_operation_id, inputs).unwrap()
