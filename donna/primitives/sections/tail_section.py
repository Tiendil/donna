import re

from llm_tool_cli.core.result import Err, Result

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


def extract_task_variables(source: markdown.SectionSource) -> list[VariableName]:
    """Return distinct task_variable names in order of first use in the operation body."""
    # Formatting analysis Markdown can escape underscores in names such as _x.
    names = (
        name
        for token in source.analysis_tokens
        for name in re.findall(r"\$\$donna task_variable (\S+) donna\$\$", token.content)
    )
    return [VariableName(name) for name in dict.fromkeys(names) if VariableName.validate(name)]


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
