from typing import ClassVar

from donna.machine.artifacts import ArtifactSectionConfig
from donna.machine.primitives import Primitive
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin


class TextConfig(ArtifactSectionConfig):
    pass


class Text(MarkdownTailSectionMixin, Primitive):
    config_class: ClassVar[type[TextConfig]] = TextConfig
