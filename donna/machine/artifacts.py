from typing import TYPE_CHECKING, Annotated, Self, TypeAlias

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result
from llm_tool_cli.protocol.logic_cells import EnvironmentErrorCell
from pydantic_core import InitErrorDetails

from donna.domain.artifact_ids import ArtifactId
from donna.domain.entities import VariableDeclaration, VariableTypeName
from donna.domain.ids import SectionId, VariableName
from donna.domain.python_path import PythonPath
from donna.domain.variable_types import BUILTIN_TYPES
from donna.machine.caches import caches
from donna.machine.errors import (
    ArtifactPrimarySectionMissing,
    ArtifactSectionNotFound,
    DuplicateSectionId,
    DuplicateVariableReference,
    MultiplePrimarySectionsError,
    UnknownVariableType,
)
from donna.presentation import DiagramConfig, DiagramPresentation
from donna.protocol import ArtifactStatusCell

if TYPE_CHECKING:
    from donna.machine.tasks import OperationVisit, Task


class VariableConfig(VariableDeclaration[object]):
    """Resolve the TOML type name before the declaration parses its default."""

    @pydantic.field_validator("type", mode="before")
    @classmethod
    def resolve_type(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("The variable type must be a string.")

        name = VariableTypeName(value)
        variable_type = BUILTIN_TYPES.get(name)
        if variable_type is None:
            raise FieldValidationError(UnknownVariableType(variable_type=name))
        return variable_type


def _validate_unique_variable_names(names: list[VariableName]) -> list[VariableName]:
    errors: list[InitErrorDetails] = []
    seen: set[VariableName] = set()
    for index, name in enumerate(names):
        if name in seen:
            error = DuplicateVariableReference(variable_name=name)
            errors.append(
                InitErrorDetails(
                    type="value_error", loc=(index,), input=name, ctx={"error": FieldValidationError(error)}
                )
            )
        seen.add(name)

    if errors:
        raise pydantic.ValidationError.from_exception_data("UniqueVariableNames", errors)
    return names


UniqueVariableNames: TypeAlias = Annotated[
    list[VariableName], pydantic.AfterValidator(_validate_unique_variable_names)
]


class InputContractConfig(BaseEntity):
    inputs: UniqueVariableNames = pydantic.Field(default_factory=list)


class ArtifactSectionConfig(BaseEntity):
    id: SectionId
    kind: PythonPath
    diagram: DiagramConfig = pydantic.Field(default_factory=DiagramConfig)

    def resolve_diagram(self, title: str) -> DiagramPresentation:
        """Resolve an ordinary section's presentation using its rendered heading.

        Workflow configs override this method to mark the start node as an endpoint.
        """
        return self.diagram.resolve(title, is_endpoint=False)


class ArtifactSectionMeta(BaseEntity):
    def validate_visit(self, task: "Task", visit: "OperationVisit") -> Result[None]:
        """Check the current visit without changing it or its task.

        The machine calls this after rendering and before dispatch on every attempt, including retries.
        Sections have no visit requirements by default.
        """
        return Ok(None)


class ArtifactSection(BaseEntity):
    """A rendered section with its resolved diagram presentation.

    For direct construction, use the section kind's config_class to parse the section
    and pass diagram=config.resolve_diagram(title).
    """

    id: SectionId
    artifact_id: ArtifactId
    kind: PythonPath
    title: str
    description: str
    primary: bool = False

    meta: ArtifactSectionMeta
    diagram: DiagramPresentation


class Artifact(BaseEntity):
    id: ArtifactId

    sections: list[ArtifactSection]

    @pydantic.model_validator(mode="after")
    def validate_unique_section_ids(self) -> Self:
        seen: set[SectionId] = set()
        for section in self.sections:
            if section.id in seen:
                raise FieldValidationError(DuplicateSectionId(artifact_id=self.id, section_id=section.id))
            seen.add(section.id)
        return self

    def _primary_sections(self) -> list[ArtifactSection]:
        return [section for section in self.sections if section.primary]

    def primary_section(self) -> Result[ArtifactSection]:
        primary_sections = self._primary_sections()
        if len(primary_sections) == 0:
            return Err([ArtifactPrimarySectionMissing(artifact_id=self.id)])
        if len(primary_sections) > 1:
            return Err(
                [
                    MultiplePrimarySectionsError(
                        artifact_id=self.id,
                        primary_sections=sorted(section.id for section in primary_sections),
                    )
                ]
            )
        return Ok(primary_sections[0])

    def validate_artifact(self) -> Result[None]:  # noqa: CCR001
        """Check this artifact's sections. Use donna.machine.operations.validate_artifacts for workflow calls."""
        primary_sections = self._primary_sections()

        errors: EnvironmentErrors = []

        if len(primary_sections) == 0:
            errors.append(ArtifactPrimarySectionMissing(artifact_id=self.id))
        elif len(primary_sections) > 1:
            errors.append(
                MultiplePrimarySectionsError(
                    artifact_id=self.id,
                    primary_sections=sorted(section.id for section in primary_sections),
                )
            )

        for section in self.sections:
            primitive_result = caches.get().primitives.resolve(section.kind)
            if primitive_result.is_err():
                errors.extend(primitive_result.unwrap_err())
                continue

            primitive = primitive_result.unwrap()
            result = primitive.validate_section(self, section.id)

            if result.is_ok():
                continue

            errors.extend(result.unwrap_err())

        if errors:
            return Err(errors)

        return Ok(None)

    def get_section(self, section_id: SectionId | None) -> Result[ArtifactSection]:
        if section_id is None:
            return self.primary_section()
        for section in self.sections:
            if section.id == section_id:
                return Ok(section)
        return Err([ArtifactSectionNotFound(artifact_id=self.id, section_id=section_id)])

    def get_section_number(self, section_id: SectionId) -> int | None:
        for index, section in enumerate(self.sections):
            if section.id == section_id:
                return index

        return None

    def status_cell(self) -> ArtifactStatusCell | EnvironmentErrorCell:
        primary_section_result = self.primary_section()
        if primary_section_result.is_err():
            return EnvironmentErrorCell(error=primary_section_result.unwrap_err()[0])
        primary_section = primary_section_result.unwrap()
        return ArtifactStatusCell(
            artifact_id=self.id,
            artifact_kind=primary_section.kind,
            artifact_title=primary_section.title,
            description=primary_section.description,
        )
