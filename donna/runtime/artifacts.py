from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.result import Result, unwrap_to_error
from llm_tool_cli.output import output

from donna.domain.artifact_ids import ArtifactId
from donna.machine.caches import caches
from donna.machine.operations import get_workflow_meta
from donna.machine.templates import ArtifactRenderContext, RenderMode
from donna.protocol import InputDescription, RenderedArtifactCell, VariableDescription, WorkflowDescriptionCell
from donna.runtime.sessions import active_task_scope
from donna.workspaces.artifacts import fetch_artifact_bytes
from donna.workspaces.templates import render as render_template


@unwrap_to_error
def describe(artifact_id: ArtifactId) -> Result[None]:
    """Describe the selected workflow's startup contract without starting a task."""
    with active_task_scope():
        output.get().journal(f"Describe workflow `{artifact_id}`").unwrap()
        workflow = caches.get().artifacts.load_for_view(artifact_id).unwrap()
        primary = workflow.primary_section().unwrap()
        meta = get_workflow_meta(primary).unwrap()

        inputs = []
        for name in meta.inputs:
            declaration = meta.vars[name]
            default = declaration.default
            inputs.append(
                InputDescription(
                    name=name,
                    type=declaration.type.name,
                    description=declaration.description,
                    default=declaration.type.format_text(default) if default is not None else None,
                )
            )
        outputs = [
            VariableDescription(name=name, type=declaration.type.name, description=declaration.description)
            for name, declaration in meta.output_declarations()
        ]
        cell = WorkflowDescriptionCell(
            artifact_id=workflow.id,
            artifact_kind=primary.kind,
            artifact_title=primary.title,
            description=primary.description,
            config_path=project_config.get().config_path,
            inputs=inputs,
            outputs=outputs,
        )
        return output.get().emit([cell])


@unwrap_to_error
def render(artifact_id: ArtifactId, mode: RenderMode) -> Result[None]:
    """Render the template with project, workspace, cache, execution context and output scopes bound."""
    with active_task_scope():
        output.get().journal(f"Render artifact `{artifact_id}` in `{mode.value}` mode").unwrap()

        content = fetch_artifact_bytes(artifact_id).unwrap().decode("utf-8")
        render_context = ArtifactRenderContext(primary_mode=mode)
        rendered = render_template(artifact_id, content, render_context).unwrap()

        return output.get().emit([RenderedArtifactCell(artifact_id=artifact_id, content=rendered)])
