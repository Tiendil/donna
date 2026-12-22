import re
from collections.abc import Iterator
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


def analysis_texts(*tokens: Token) -> Iterator[str]:
    """Yield directive text in body order without formatting Markdown, which can escape underscores."""
    for token in tokens:
        yield token.info
        if token.children and any(child.attrs for child in token.children):
            yield from _inline_analysis_texts(token.children)
        else:
            yield token.content


def _inline_analysis_texts(children: list[Token]) -> Iterator[str]:
    """Read each link or image's URL and title after its label, including reference definitions."""
    text: list[str] = []
    links: list[Token] = []
    for child in children:
        match child.type:
            case "link_open":
                links.append(child)
                continue
            case "link_close":
                target = links.pop()
            case "image":
                text.extend(analysis_texts(child))
                target = child
            case "softbreak" | "hardbreak":
                text.append("\n")
                continue
            case _:
                # Emphasis can split a marker at underscores in its identifier.
                text.append(child.content or child.markup)
                continue

        yield "".join(text)
        text.clear()
        url = target.attrs.get("href", target.attrs.get("src", ""))
        yield unquote(str(url))
        yield str(target.attrs.get("title", ""))
    yield "".join(text)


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
        self.push_texts(*analysis_texts(*values))

    def push_texts(self, *values: str) -> None:
        for text in values:
            for name in re.findall(r"\$\$donna task_variable (\S+) donna\$\$", text):
                if VariableName.is_valid(name):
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
