import uuid
from typing import ClassVar

import pydantic
from llm_tool_cli.core.result import Ok, Result

from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSectionConfig
from donna.machine.primitives import Primitive
from donna.presentation import DiagramConfig
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin


class TextConfig(ArtifactSectionConfig):
    id: SectionId = pydantic.Field(default_factory=lambda: SectionId("markdown" + uuid.uuid4().hex))
    # Accept the default instance while rejecting TOML tables, including an empty [diagram].
    diagram: pydantic.InstanceOf[DiagramConfig] = pydantic.Field(default_factory=DiagramConfig)


class Text(MarkdownTailSectionMixin, Primitive):
    config_class: ClassVar[type[TextConfig]] = TextConfig

    def describe_control_flow(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        return Ok(None)
