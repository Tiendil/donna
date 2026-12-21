from donna.domain.artifact_ids import ArtifactId
from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId
from donna.domain.python_path import PythonPath
from donna.machine.artifacts import ArtifactSectionConfig
from donna.workspaces import markdown
from donna.workspaces.markdown import CodeSource, ParsedSection, SectionLevel, SectionSource

ARTIFACT_ID = ArtifactId("@/workflows/test.donna.md")


def text_kind() -> PythonPath:
    return PythonPath(NormalizedRawIdPath("donna.primitives.sections.text.Text"))


def _with_same_analysis(section: ParsedSection) -> SectionSource:
    return SectionSource(
        level=section.level,
        title=section.title,
        configs=section.configs,
        tokens=section.tokens,
        analysis_source=section,
    )


def section_source(
    *,
    level: SectionLevel = SectionLevel.h2,
    title: str | None = "Section",
    configs: list[CodeSource] | None = None,
) -> SectionSource:
    return _with_same_analysis(ParsedSection(level=level, title=title, configs=configs or [], tokens=[]))


def code_source(format: str = "toml", content: str = "", **properties: str | bool) -> CodeSource:
    return CodeSource(format=format, content=content, properties=properties)


def section_source_from_markdown(text: str, section_index: int = 0) -> SectionSource:
    source = markdown.parse(text, artifact_id=ARTIFACT_ID).unwrap()[section_index]
    return _with_same_analysis(source)


def section_config(
    *,
    id: SectionId = SectionId("section"),
    kind: PythonPath | None = None,
) -> ArtifactSectionConfig:
    return ArtifactSectionConfig(id=id, kind=kind or text_kind())
