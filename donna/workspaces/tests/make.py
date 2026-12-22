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


def section_source(
    *,
    level: SectionLevel = SectionLevel.h2,
    title: str | None = "Section",
    configs: list[CodeSource] | None = None,
) -> SectionSource:
    section = ParsedSection(level=level, title=title, configs=configs or [], tokens=[])
    return SectionSource.from_sections(section, section, {})


def code_source(format: str = "toml", content: str = "", **properties: str | bool) -> CodeSource:
    return CodeSource(format=format, content=content, properties=properties)


def section_source_from_markdown(text: str, section_index: int = 0) -> SectionSource:
    original = markdown.parse(text, artifact_id=ARTIFACT_ID).unwrap()[section_index]
    masked, markers = markdown.mask_analysis(text, artifact_id=ARTIFACT_ID).unwrap()
    analyzed = markdown.parse(masked, artifact_id=ARTIFACT_ID).unwrap()[section_index]
    return SectionSource.from_sections(original, analyzed, markers)


def section_config(
    *,
    id: SectionId = SectionId("section"),
    kind: PythonPath | None = None,
) -> ArtifactSectionConfig:
    return ArtifactSectionConfig(id=id, kind=kind or text_kind())
