from llm_tool_cli.core.entities import BaseEntity

from donna.domain.artifact_ids import ArtifactId
from donna.machine.templates import ArtifactRenderContext


class DirectiveContext(BaseEntity):
    """The artifact and render settings shared by directives in one render pass."""

    artifact_id: ArtifactId
    render_context: ArtifactRenderContext
