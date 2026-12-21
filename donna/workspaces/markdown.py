import enum

import tomli
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import error_scope
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from markdown_it import MarkdownIt
from markdown_it.token import Token
from markdown_it.tree import SyntaxTreeNode
from mdformat.renderer import MDRenderer

from donna.domain.artifact_ids import ArtifactId
from donna.workspaces import errors as world_errors


class SectionLevel(enum.StrEnum):
    h1 = "h1"
    h2 = "h2"


class CodeSource(BaseEntity):
    format: str
    properties: dict[str, str | bool]
    content: str

    def structured_data(
        self, *, artifact_id: ArtifactId | None = None, section_title: str = "<untitled>"
    ) -> Result[dict[str, object]]:
        is_script = "script" in self.properties
        is_config = "config" in self.properties or not is_script

        if is_config and self.format != "toml":
            return Err(
                [
                    world_errors.MarkdownUnsupportedCodeFormat(
                        artifact_id=artifact_id, section_title=section_title, format=self.format
                    )
                ]
            )

        if is_script:
            return Ok({})

        try:
            return Ok(tomli.loads(self.content))
        except ValueError as exc:
            # Oversized integers can raise a plain ValueError.
            with error_scope(artifact_id or "", environment=True), error_scope(section_title, environment=True):
                error = world_errors.MarkdownInvalidSectionConfig(
                    artifact_id=artifact_id,
                    section_title=section_title,
                    field="config",
                    reason=f"Invalid TOML in the config block. {exc}",
                )
            return Err([error.with_cause(exc)])


class ParsedSection(BaseEntity):
    """One Markdown section with Donna fences separated from its body tokens."""

    level: SectionLevel
    title: str | None
    configs: list[CodeSource]
    tokens: list[Token]

    def as_markdown(self, with_title: bool) -> str:
        parts = []

        if with_title and self.title is not None:
            match self.level:
                case SectionLevel.h1:
                    prefix = "#"
                case SectionLevel.h2:
                    prefix = "##"

            parts.append(f"{prefix} {self.title}")

        parts.append(render_back(self.tokens))

        return "\n".join(parts)

    def config(self, *, artifact_id: ArtifactId | None = None) -> Result[dict[str, object]]:
        """Decode the section config. Pass the artifact ID to identify the file in error results."""
        section_title = self.title or "<untitled>"
        config_blocks = [config for config in self.configs if "config" in config.properties]
        if len(config_blocks) > 1:
            return Err([world_errors.MarkdownMultipleConfigBlocksInSection(section_title=section_title)])

        if not config_blocks:
            return Ok({})

        return config_blocks[0].structured_data(artifact_id=artifact_id, section_title=section_title)

    def script(self) -> Result[str | None]:
        script_blocks = [config.content for config in self.configs if "script" in config.properties]
        if len(script_blocks) > 1:
            return Err(
                [
                    world_errors.MarkdownMultipleScriptBlocksInSection(
                        section_title=self.title or "<untitled>",
                    )
                ]
            )

        if not script_blocks:
            return Ok(None)

        return Ok(script_blocks[0])


class SectionSource(ParsedSection):
    """A section in the requested render mode, paired with its analysis render."""

    analysis_source: ParsedSection


def render_back(tokens: list[Token]) -> str:
    renderer = MDRenderer()
    return renderer.render(tokens, {}, {})


def clear_heading(text: str) -> str:
    return text.lstrip("#").strip()


def _parse_h1(sections: list[ParsedSection], node: SyntaxTreeNode, artifact_id: ArtifactId | None) -> Result[None]:
    if sections and any(section.level == SectionLevel.h1 for section in sections):
        return Err([world_errors.MarkdownMultipleH1Sections(artifact_id=artifact_id)])

    if sections:
        return Err([world_errors.MarkdownH1SectionMustBeFirst(artifact_id=artifact_id)])

    new_section = ParsedSection(
        level=SectionLevel.h1,
        title=clear_heading(render_back(node.to_tokens())),
        configs=[],
        tokens=[],
    )

    sections.append(new_section)

    return Ok(None)


def _parse_h2(sections: list[ParsedSection], node: SyntaxTreeNode, artifact_id: ArtifactId | None) -> Result[None]:

    if not sections:
        return Err([world_errors.MarkdownH1SectionMustBeFirst(artifact_id=artifact_id)])

    new_section = ParsedSection(
        level=SectionLevel.h2,
        title=clear_heading(render_back(node.to_tokens())),
        configs=[],
        tokens=[],
    )

    sections.append(new_section)

    return Ok(None)


def _parse_heading(
    sections: list[ParsedSection], node: SyntaxTreeNode, artifact_id: ArtifactId | None
) -> Result[None]:

    if node.tag == "h1":
        return _parse_h1(sections, node, artifact_id)

    if node.tag == "h2":
        return _parse_h2(sections, node, artifact_id)

    if not sections:
        return Err([world_errors.MarkdownH1SectionMustBeFirst(artifact_id=artifact_id)])

    sections[-1].tokens.extend(node.to_tokens())

    return Ok(None)


def _parse_fence(node: SyntaxTreeNode) -> CodeSource | None:
    info_parts = node.info.split()
    markers = info_parts[1:]

    if "donna" not in markers:
        return None

    if markers == ["donna"]:
        markers.append("config")

    properties: dict[str, str | bool] = {}

    for marker in markers:
        if "=" in marker:
            key, value = marker.split("=", 1)
            properties[key] = value
            continue

        properties[marker] = True

    return CodeSource(format=info_parts[0], properties=properties, content=node.content)


def _parse_nested(sections: list[ParsedSection], node: SyntaxTreeNode) -> SyntaxTreeNode | None:
    section = sections[-1]

    assert node.nester_tokens is not None

    section.tokens.append(node.nester_tokens.opening)

    return node.children[0]


def _next_node(section: ParsedSection, node: SyntaxTreeNode) -> SyntaxTreeNode | None:
    while node.next_sibling is None:
        parent = node.parent
        if parent is None or parent.type == "root":
            return None
        assert parent.nester_tokens is not None
        section.tokens.append(parent.nester_tokens.closing)
        node = parent

    return node.next_sibling


@unwrap_to_error
def parse(text: str, *, artifact_id: ArtifactId | None = None) -> Result[list[ParsedSection]]:  # noqa: CCR001
    root = SyntaxTreeNode(MarkdownIt("commonmark").parse(text))
    node: SyntaxTreeNode | None = root.children[0] if root.children else None
    sections: list[ParsedSection] = []

    while node is not None:
        fence = _parse_fence(node) if node.type == "fence" else None
        if node.type == "heading":
            _parse_heading(sections, node, artifact_id).unwrap()
        elif not sections:
            return Err([world_errors.MarkdownH1SectionMustBeFirst(artifact_id=artifact_id)])
        elif fence is not None:
            sections[-1].configs.append(fence)
        elif node.is_nested and node.children:
            node = _parse_nested(sections, node)
            continue
        else:
            sections[-1].tokens.extend(node.to_tokens())

        node = _next_node(sections[-1], node)

    return Ok(sections)
