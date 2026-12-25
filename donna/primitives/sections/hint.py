from typing import Annotated, ClassVar, TypeAlias

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import VariableDeclarations, get_workflow_meta
from donna.machine.primitives import Primitive
from donna.machine.templates import DirectiveEffect
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown


class DuplicateHintReference(core_errors.EnvironmentError):
    code: str = "donna.workflows.duplicate_hint_reference"
    message: str = "Hint `{error.hint_id}` appears more than once in this list."
    ways_to_fix: list[str] = ["Keep only one occurrence of the ID in this list."]
    hint_id: SectionId


class InvalidHintReference(ArtifactValidationError):
    code: str = "donna.workflows.invalid_hint_reference"
    message: str = "Section `{error.section_id}` refers to `{error.hint_id}`, which is not a hint in this workflow."
    ways_to_fix: list[str] = ["Use the local ID of a `donna.lib.hint` section in `hints`."]
    hint_id: SectionId


class UndeclaredHintVariable(ArtifactValidationError):
    code: str = "donna.workflows.undeclared_hint_variable"
    message: str = "Hint `{error.section_id}` uses `{error.variable_name}`, which the workflow does not declare."
    ways_to_fix: list[str] = ["Declare the variable in H1. Use operation-local variables in the action request body."]
    variable_name: VariableName


class UnassignedHintVariable(ArtifactValidationError):
    code: str = "donna.workflows.unassigned_hint_variable"
    message: str = "Hint `{error.hint_id}` for `{error.section_id}` needs a value for `{error.variable_name}`."
    ways_to_fix: list[str] = [
        "Supply the workflow value before requesting this action.",
        "For a failed operation, retry with `donna continue --var '{error.variable_name}=VALUE'`.",
        "For a pending request, edit the hint to use available workflow values and run `donna details` again.",
    ]
    hint_id: SectionId
    variable_name: VariableName


def _validate_unique_hints(ids: list[SectionId]) -> list[SectionId]:
    seen: set[SectionId] = set()
    for hint_id in ids:
        if hint_id in seen:
            raise FieldValidationError(DuplicateHintReference(hint_id=hint_id))
        seen.add(hint_id)
    return ids


UniqueHintIds: TypeAlias = Annotated[list[SectionId], pydantic.AfterValidator(_validate_unique_hints)]


class HintReferences(BaseEntity):
    """Metadata shared by section kinds that explicitly select hints."""

    hints: frozenset[SectionId]


class HintMeta(ArtifactSectionMeta):
    referenced_variables: list[VariableName]

    def validate_declarations(
        self, artifact_id: ArtifactId, hint_id: SectionId, workflow_vars: VariableDeclarations
    ) -> Result[None]:
        for name in self.referenced_variables:
            if name not in workflow_vars:
                return Err([UndeclaredHintVariable(artifact_id=artifact_id, section_id=hint_id, variable_name=name)])
        return Ok(None)


def resolve_hint_references(artifact: Artifact, *owners: ArtifactSection) -> Result[list[ArtifactSection]]:
    """Select each referenced hint once, in the order its section appears in the workflow."""
    hints = {section.id: section for section in artifact.sections if isinstance(section.meta, HintMeta)}
    selected: set[SectionId] = set()
    for owner in owners:
        if not isinstance(owner.meta, HintReferences):
            continue
        invalid = owner.meta.hints.difference(hints)
        if invalid:
            return Err([InvalidHintReference(artifact_id=artifact.id, section_id=owner.id, hint_id=min(invalid))])
        selected.update(owner.meta.hints)
    return Ok([hint for hint_id, hint in hints.items() if hint_id in selected])


class Hint(MarkdownTailSectionMixin, Primitive):
    """Provide guidance for action requests without introducing an operation."""

    forbidden_effects: ClassVar[frozenset[DirectiveEffect]] = frozenset({DirectiveEffect.transition})

    def describe_control_flow(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        """Referencing sections supply the hint IDs in their own control flow."""
        return Ok(None)

    def markdown_construct_meta(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        variables = markdown.variable_references(*source.analysis.title, *source.analysis.body)
        return Ok(HintMeta(referenced_variables=variables))

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        meta = artifact.get_section(section_id).unwrap().meta
        assert isinstance(meta, HintMeta)
        workflow = get_workflow_meta(artifact.primary_section().unwrap()).unwrap()
        return meta.validate_declarations(artifact.id, section_id, workflow.vars)
