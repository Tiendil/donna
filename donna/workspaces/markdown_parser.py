from typing import ClassVar, Never, Protocol, cast

from llm_tool_cli.core.errors import EnvironmentErrors, error_scope
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.core.validation import validate_model

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.domain.python_path import PythonPath
from donna.machine import ArtifactRenderContext
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.primitives import Primitive, resolve_primitive
from donna.machine.templates import DirectiveEffect, RenderMode
from donna.workspaces import errors as world_errors
from donna.workspaces import markdown
from donna.workspaces.templates import render, render_environment


class MarkdownSectionConstructor(Protocol):
    def markdown_construct_section(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        config: dict[str, object],
        primary: bool = False,
    ) -> Result[ArtifactSection]:
        pass


class MarkdownSectionMixin:
    """Construct a section from rendered Markdown and enforce its directive policy.

    Section kinds allow all effects by default. Declare overrides as a ClassVar
    on the section kind so Pydantic keeps the policy out of workflow configuration.
    """

    config_class: ClassVar[type[ArtifactSectionConfig]]
    forbidden_effects: ClassVar[frozenset[DirectiveEffect]] = frozenset()

    def markdown_build_title(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        primary: bool = False,
    ) -> str:
        return source.title or ""

    def markdown_build_description(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        primary: bool = False,
    ) -> str:
        return source.as_markdown(with_title=False)

    def markdown_construct_meta(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        return Ok(ArtifactSectionMeta())

    @unwrap_to_error
    def markdown_construct_section(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        config: dict[str, object],
        primary: bool = False,
    ) -> Result[ArtifactSection]:
        section_title = source.title or "<untitled>"
        with error_scope(artifact_id, environment=True), error_scope(section_title, environment=True):
            section_config = validate_model(
                self.config_class,
                config,
                root_field="config",
                fallback=lambda field, reason: world_errors.MarkdownInvalidSectionConfig(
                    artifact_id=artifact_id, section_title=section_title, field=field, reason=reason
                ),
            ).unwrap()

        self._validate_directive_effects(artifact_id, source, section_config).unwrap()

        title = self.markdown_build_title(
            artifact_id=artifact_id,
            source=source,
            section_config=section_config,
            primary=primary,
        )
        description = self.markdown_build_description(
            artifact_id=artifact_id,
            source=source,
            section_config=section_config,
            primary=primary,
        )
        meta = self.markdown_construct_meta(
            artifact_id=artifact_id,
            source=source,
            section_config=section_config,
            description=description,
            primary=primary,
        ).unwrap()

        return Ok(
            ArtifactSection(
                diagram=section_config.resolve_diagram(title),
                id=section_config.id,
                artifact_id=artifact_id,
                kind=section_config.kind,
                title=title,
                description=description,
                primary=primary,
                meta=meta,
            )
        )

    def _validate_directive_effects(
        self, artifact_id: ArtifactId, source: markdown.SectionSource, config: ArtifactSectionConfig
    ) -> Result[None]:
        if not self.forbidden_effects:
            return Ok(None)

        for analysis in source.analysis.all_directives():
            for effect in self.forbidden_effects & analysis.effects:
                error = world_errors.ForbiddenDirectiveEffect(
                    artifact_id=artifact_id, section_id=config.id, section_kind=config.kind, effect=effect
                )
                return Err([error])
        return Ok(None)


@unwrap_to_error
def parse_artifact_content(
    artifact_id: ArtifactId, text: str, render_context: ArtifactRenderContext
) -> Result[list[markdown.SectionSource]]:
    # Parsing an artifact two times is not ideal, but it is straightforward approach that works for now.
    # We should consider optimizing this in the future if performance or stability becomes an issue.
    # For now let's wait till we have more artifact analysis logic and till more use cases emerge.

    environment = render_environment()
    original_markdown_source = render(artifact_id, text, render_context, environment=environment).unwrap()
    original_sections = markdown.parse(original_markdown_source, artifact_id=artifact_id).unwrap()

    analysis_context = render_context.replace(primary_mode=RenderMode.analysis)
    analyzed_markdown_source = render(artifact_id, text, analysis_context, environment=environment).unwrap()
    masked, markers = markdown.mask_analysis(analyzed_markdown_source, artifact_id=artifact_id).unwrap()
    analyzed_sections = markdown.parse(masked, artifact_id=artifact_id).unwrap()

    if len(original_sections) != len(analyzed_sections):
        raise world_errors.MarkdownSectionsCountMismatch(
            details={
                "artifact_id": artifact_id,
                "original_count": len(original_sections),
                "analyzed_count": len(analyzed_sections),
            }
        )

    if not original_sections:
        # return Environment errors
        return Err([world_errors.MarkdownArtifactWithoutSections(artifact_id=artifact_id)])

    return Ok(
        [
            markdown.SectionSource.from_sections(original, analyzed, markers)
            for original, analyzed in zip(original_sections, analyzed_sections, strict=True)
        ]
    )


def construct_artifact_from_bytes(
    artifact_id: ArtifactId,
    content: bytes,
    render_context: ArtifactRenderContext,
    default_section_kind: PythonPath,
    default_primary_section_kind: PythonPath,
    default_primary_section_id: SectionId,
) -> Result[Artifact]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        error = world_errors.ArtifactUnreadable(artifact_id=artifact_id, reason="Expected UTF-8 text.")
        return Err([error.with_cause(exc)])
    return construct_artifact_from_markdown_source(
        artifact_id,
        text,
        render_context,
        default_section_kind=default_section_kind,
        default_primary_section_kind=default_primary_section_kind,
        default_primary_section_id=default_primary_section_id,
    )


@unwrap_to_error
def construct_artifact_from_markdown_source(  # noqa: CCR001
    artifact_id: ArtifactId,
    content: str,
    render_context: ArtifactRenderContext,
    default_section_kind: PythonPath,
    default_primary_section_kind: PythonPath,
    default_primary_section_id: SectionId,
) -> Result[Artifact]:
    original_sections = parse_artifact_content(artifact_id, content, render_context).unwrap()
    head_config = original_sections[0].config(artifact_id=artifact_id).unwrap()

    if "kind" not in head_config or head_config["kind"] is None:
        head_config["kind"] = default_primary_section_kind

    head_kind = _parse_primitive_id(head_config["kind"]).unwrap()

    if "id" not in head_config or head_config["id"] is None:
        head_config["id"] = default_primary_section_id

    primary_primitive = resolve_primitive(head_kind).unwrap()
    _ensure_markdown_constructible(primary_primitive, head_kind).unwrap()
    markdown_primary_primitive = cast(MarkdownSectionMixin, primary_primitive)

    primary_section_result = markdown_primary_primitive.markdown_construct_section(
        artifact_id=artifact_id,
        source=original_sections[0],
        config=head_config,
        primary=True,
    )
    if primary_section_result.is_err():
        return Err(primary_section_result.unwrap_err())
    primary_section = primary_section_result.unwrap()

    sections = construct_sections_from_markdown(
        artifact_id=artifact_id,
        sections=original_sections[1:],
        default_section_kind=default_section_kind,
    ).unwrap()

    def unexpected_artifact_error(field: str, reason: str) -> Never:
        # The artifact ID and individual sections have already passed validation.
        raise world_errors.InternalError(f"Invalid `{field}` while assembling `{artifact_id}`. {reason}")

    return validate_model(
        Artifact,
        {"id": artifact_id, "sections": [primary_section, *sections]},
        root_field="sections",
        fallback=unexpected_artifact_error,
    )


@unwrap_to_error
def construct_sections_from_markdown(  # noqa: CCR001
    artifact_id: ArtifactId,
    sections: list[markdown.SectionSource],
    default_section_kind: PythonPath,
    primitive_overrides: dict[PythonPath, Primitive] | None = None,
) -> Result[list[ArtifactSection]]:
    constructed: list[ArtifactSection] = []
    errors: EnvironmentErrors = []

    for section in sections:
        data = section.config(artifact_id=artifact_id).unwrap()

        if "kind" not in data:
            data["kind"] = default_section_kind

        primitive_id = _parse_primitive_id(data["kind"]).unwrap()

        primitive = _resolve_primitive(primitive_id, primitive_overrides).unwrap()
        _ensure_markdown_constructible(primitive, primitive_id).unwrap()
        markdown_primitive = cast(MarkdownSectionMixin, primitive)

        section_result = markdown_primitive.markdown_construct_section(artifact_id, section, data, primary=False)
        if section_result.is_err():
            errors.extend(section_result.unwrap_err())
            continue
        constructed.append(section_result.unwrap())

    if errors:
        return Err(errors)

    return Ok(constructed)


def _resolve_primitive(
    primitive_id: PythonPath,
    primitive_overrides: dict[PythonPath, Primitive] | None = None,
) -> Result[Primitive]:
    if primitive_overrides is not None and primitive_id in primitive_overrides:
        return Ok(primitive_overrides[primitive_id])

    return resolve_primitive(primitive_id)


def _parse_primitive_id(value: object) -> Result[PythonPath]:
    if isinstance(value, PythonPath):
        return Ok(value)

    return PythonPath.parse(value)


def _ensure_markdown_constructible(
    primitive: Primitive,
    primitive_id: PythonPath | str | None = None,
) -> Result[None]:
    if isinstance(primitive, MarkdownSectionMixin):
        return Ok(None)

    kind_label = f"'{primitive_id}'" if primitive_id is not None else repr(primitive)

    return Err([world_errors.PrimitiveDoesNotSupportMarkdown(primitive_id=kind_label)])
