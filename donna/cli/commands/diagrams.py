from pathlib import Path
from typing import Annotated

import typer
from llm_tool_cli.config.project import project_config
from llm_tool_cli.paths import PathInput

from donna.cli.application import app
from donna.cli.types import WorkflowIdArgument, parse_artifact_id_argument
from donna.cli.utils import command_context
from donna.diagram import Direction, Syntax, WorkflowDiagramOptions
from donna.runtime import diagrams

diagram = typer.Typer(no_args_is_help=True)
app.add_typer(diagram, name="diagram", help="Generate Mermaid source for a workflow or the current session.")

SyntaxOption = Annotated[Syntax, typer.Option(metavar="SYNTAX", help="Mermaid syntax. Choose flowchart or agentflow.")]
DirectionOption = Annotated[Direction, typer.Option(help="Top to bottom (TB) or left to right (LR).")]
FrontmatterOption = Annotated[
    bool, typer.Option("--frontmatter/--no-frontmatter", help="Include the YAML header for label wrapping.")
]
IdsOption = Annotated[
    bool, typer.Option("--ids/--no-ids", help="Show operation IDs and paths for child workflows or session runs.")
]
OutputOption = Annotated[
    Path | None,
    typer.Option(
        "--output", "-o", metavar="FILE", help="Write raw UTF-8 Mermaid source to FILE, overwriting existing output."
    ),
]


@diagram.command(help="Show declared workflow routes without starting the workflow.")
def workflow(  # noqa: CFQ002 - Typer needs one parameter per CLI option.
    typer_context: typer.Context,
    workflow_path: WorkflowIdArgument,
    syntax: SyntaxOption = Syntax.flowchart,
    direction: DirectionOption = Direction.top_to_bottom,
    frontmatter: FrontmatterOption = True,
    depth: Annotated[int, typer.Option(min=0, help="Expand this many levels of child workflows.")] = 0,
    ids: IdsOption = False,
    bindings: Annotated[
        bool, typer.Option("--bindings/--no-bindings", help="Show argument mappings and captures on arrows.")
    ] = True,
    hints: Annotated[bool, typer.Option("--hints/--no-hints", help="Show referenced hint titles.")] = True,
    notes: Annotated[bool, typer.Option("--notes/--no-notes", help="Show section notes.")] = True,
    output: OutputOption = None,
) -> None:
    with command_context(typer_context):
        workflow_id = parse_artifact_id_argument(workflow_path, PathInput(project_config.get().project_dir)).unwrap()
        options = WorkflowDiagramOptions(depth=depth, ids=ids, bindings=bindings, hints=hints, notes=notes)
        diagrams.workflow(workflow_id, options, syntax, direction, output, frontmatter=frontmatter).unwrap()


@diagram.command(help="Show the current invocation stack, pending requests and queued operations.")
def session(
    typer_context: typer.Context,
    syntax: SyntaxOption = Syntax.flowchart,
    direction: DirectionOption = Direction.top_to_bottom,
    frontmatter: FrontmatterOption = True,
    ids: IdsOption = False,
    output: OutputOption = None,
) -> None:
    with command_context(typer_context):
        diagrams.session(syntax, direction, output, ids=ids, frontmatter=frontmatter).unwrap()
