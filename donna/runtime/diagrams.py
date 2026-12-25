from pathlib import Path

from llm_tool_cli.core.result import Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol.cell_shortcuts import operation_succeeded

from donna.diagram import Direction, Syntax, WorkflowDiagramOptions, render_mermaid, session_diagram, workflow_diagram
from donna.domain.artifact_ids import ArtifactId
from donna.machine.caches import caches
from donna.protocol import SessionDiagramCell, WorkflowDiagramCell
from donna.runtime.sessions import load_state
from donna.workspaces.files import write_text_output


@unwrap_to_error
def _deliver(cell: WorkflowDiagramCell | SessionDiagramCell, path: Path | None) -> Result[None]:
    if path is None:
        return output.get().emit([cell])
    write_text_output(path, cell.source).unwrap()
    return output.get().emit([operation_succeeded(f"Wrote Mermaid source to {path}.")])


@unwrap_to_error
def workflow(
    workflow_id: ArtifactId,
    options: WorkflowDiagramOptions,
    syntax: Syntax,
    direction: Direction,
    path: Path | None,
    *,
    frontmatter: bool,
) -> Result[None]:
    artifact = caches.get().artifacts.load_for_view(workflow_id).unwrap()
    diagram = workflow_diagram(artifact, options).unwrap()
    source = render_mermaid(diagram, syntax, direction, frontmatter=frontmatter)
    return _deliver(WorkflowDiagramCell(artifact_id=workflow_id, source=source), path)


@unwrap_to_error
def session(syntax: Syntax, direction: Direction, path: Path | None, *, ids: bool, frontmatter: bool) -> Result[None]:
    state = load_state(save_if_missing=False).unwrap()
    diagram = session_diagram(state, ids=ids).unwrap()
    source = render_mermaid(diagram, syntax, direction, frontmatter=frontmatter)
    return _deliver(SessionDiagramCell(source=source), path)
