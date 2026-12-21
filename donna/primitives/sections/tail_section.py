import re
from typing import Self
from urllib.parse import unquote

from llm_tool_cli.core.result import Err, Result
from markdown_it.token import Token

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import VariableName
from donna.machine.artifacts import ArtifactSection
from donna.machine.errors import ArtifactValidationError
from donna.workspaces import markdown
from donna.workspaces.markdown_parser import MarkdownSectionMixin


class TailSectionOutsideH2(ArtifactValidationError):
    code: str = "donna.workflows.tail_section_outside_h2"
    message: str = "H1 section `{error.section_title}` uses a kind that requires an H2 heading."
    ways_to_fix: list[str] = [
        "Use `donna.lib.workflow` for H1. Put operations and `donna.lib.text` notes under H2 headings.",
        "If the H1 inherits its kind, check `defaults.primary_section_kind` in `donna.toml`.",
    ]
    section_title: str


class TaskVariableCollector:
    """Collect distinct task_variable names in first-use order across analysis tokens and text."""

    __slots__ = ("_names",)

    def __init__(self) -> None:
        self._names: dict[VariableName, None] = {}

    @classmethod
    def from_tokens(cls, *values: Token) -> Self:
        collector = cls()
        collector.push_tokens(*values)
        return collector

    def push_tokens(self, *values: Token) -> None:
        # Formatting analysis Markdown can escape underscores in names such as _x.
        for token in values:
            self.push_texts(token.info, token.content)
            # CommonMark moves reference definitions into link and image attributes
            # and percent-encodes spaces in their URLs.
            for child in token.children or ():
                self.push_texts(*(unquote(value) for value in child.attrs.values() if isinstance(value, str)))

    def push_texts(self, *values: str) -> None:
        for text in values:
            for name in re.findall(r"\$\$donna task_variable (\S+) donna\$\$", text):
                if VariableName.validate(name):
                    self._names[VariableName(name)] = None

    def names(self) -> list[VariableName]:
        return list(self._names)


class MarkdownTailSectionMixin(MarkdownSectionMixin):
    """Restrict a Markdown section kind to H2 headings."""

    __slots__ = ()

    def markdown_construct_section(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        config: dict[str, object],
        primary: bool = False,
    ) -> Result[ArtifactSection]:
        if source.level != markdown.SectionLevel.h2:
            return Err([TailSectionOutsideH2(artifact_id=artifact_id, section_title=source.title or "<untitled>")])

        return super().markdown_construct_section(artifact_id, source, config, primary)
