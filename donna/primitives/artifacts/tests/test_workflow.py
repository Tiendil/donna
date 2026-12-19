from decimal import Decimal

import pytest
from llm_tool_cli.core.result import Result

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidIdentifierFormat, InvalidVariableDefault
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import BUILTIN_TYPES, DecimalType, IntegerType, StringType
from donna.machine.artifacts import ArtifactSection
from donna.machine.changes import ChangeAddWorkUnit
from donna.machine.errors import ArtifactSectionNotFound
from donna.machine.operations import FsmMode, OperationMeta
from donna.machine.tests import make as machine_make
from donna.primitives.artifacts.workflow import (
    FinalOperationHasTransitions,
    NoOutgoingTransitions,
    SectionIsNotAnOperation,
    StartOperationMissing,
    UnknownVariableType,
    VariableConfig,
    Workflow,
    WorkflowMeta,
    WorkflowSectionNotWorkflow,
    WorkflowVariablesOutsideH1,
    WrongStartOperation,
    find_workflow_sections,
)
from donna.primitives.tests import make
from donna.workspaces.errors import MarkdownInvalidSectionConfig
from donna.workspaces.tests import make as workspace_make


def construct_workflow(config: str, *, primary: bool = True) -> Result[ArtifactSection]:
    heading = "# Review" if primary else "# Workflow\n\n## Review"
    source = workspace_make.section_source_from_markdown(
        f'{heading}\n\n```toml donna\nid = "review"\nkind = "donna.lib.workflow"\n{config}\n```\n',
        section_index=-1,
    )
    return Workflow().markdown_construct_section(
        machine_make.ARTIFACT_ID, source, source.config(artifact_id=machine_make.ARTIFACT_ID).unwrap(), primary=primary
    )


def workflow_section(meta: WorkflowMeta | None = None) -> ArtifactSection:
    return machine_make.artifact_section(
        id=make.section_id("workflow"),
        kind=make.primitive_kind("donna.primitives.artifacts.workflow.Workflow"),
        title="Workflow",
        primary=True,
        meta=meta or WorkflowMeta(start_operation_id=make.section_id("start")),
    )


def operation_section(
    *,
    id: SectionId,
    transitions: set[SectionId] | None = None,
    fsm_mode: FsmMode = FsmMode.normal,
) -> ArtifactSection:
    return machine_make.artifact_section(
        id=id,
        kind=make.primitive_kind("donna.primitives.sections.text.Text"),
        meta=OperationMeta(
            fsm_mode=fsm_mode,
            allowed_transitions=transitions or set(),
        ),
    )


class TestFindWorkflowSections:
    def test_follows_operation_transitions_once(self) -> None:
        artifact = machine_make.artifact(
            [
                operation_section(id=make.section_id("start"), transitions={make.section_id("next")}),
                operation_section(id=make.section_id("next"), transitions={make.section_id("start")}),
            ]
        )

        sections = find_workflow_sections(make.section_id("start"), artifact)

        assert sections == {make.section_id("start"), make.section_id("next")}

    def test_stops_at_missing_or_non_operation_sections(self) -> None:
        artifact = machine_make.artifact(
            [
                operation_section(
                    id=make.section_id("start"),
                    transitions={make.section_id("next"), make.section_id("other")},
                ),
                machine_make.artifact_section(
                    id=make.section_id("next"),
                    kind=make.primitive_kind("donna.primitives.sections.text.Text"),
                ),
            ]
        )

        sections = find_workflow_sections(make.section_id("start"), artifact)

        assert sections == {make.section_id("start"), make.section_id("next"), make.section_id("other")}


class TestVariableConfig:
    @pytest.mark.parametrize("name", ["string", "integer", "float", "decimal", "date", "datetime"])
    def test_resolve_type__selects_registered_instance(self, name: str) -> None:
        declaration = VariableConfig.model_validate({"type": name})

        assert declaration.type is BUILTIN_TYPES[VariableTypeName(name)]

    def test_resolve_type__omission_selects_string(self) -> None:
        declaration = VariableConfig.model_validate({})

        assert declaration.type is BUILTIN_TYPES[StringType.name]
        assert declaration.default is None


class TestWorkflow:
    @pytest.mark.parametrize("config", ["", "[vars]"])
    def test_markdown_construct_meta__allows_no_declarations(self, config: str) -> None:
        meta = construct_workflow(config).unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.vars == {}

    @pytest.mark.parametrize("config", ["[vars]", "[vars.count]"])
    def test_markdown_construct_meta__rejects_vars_in_h2_workflow(self, config: str) -> None:
        [error] = construct_workflow(config, primary=False).unwrap_err()

        assert isinstance(error, WorkflowVariablesOutsideH1)
        assert error.artifact_id == machine_make.ARTIFACT_ID
        assert error.section_id == SectionId("review")

    def test_markdown_construct_meta__accepts_h2_workflow_without_vars(self) -> None:
        meta = construct_workflow('start_operation_id = "next"', primary=False).unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.start_operation_id == SectionId("next")
        assert meta.vars == {}

    def test_markdown_construct_meta__keeps_resolved_declarations(self) -> None:
        result = construct_workflow(
            'start_operation_id = "start"\n'
            '[vars.pr_number]\ntype = "integer"\ndescription = "Pull request number"\n'
            '[vars.repository]\ndefault = "  team/project  "\n'
            '[vars.price]\ntype = "decimal"\ndefault = "12.3400"'
        )

        meta = result.unwrap().meta
        assert isinstance(meta, WorkflowMeta)
        assert meta.start_operation_id == SectionId("start")
        assert all(isinstance(name, VariableName) for name in meta.vars)
        number = meta.vars[VariableName("pr_number")]
        assert number.type is BUILTIN_TYPES[IntegerType.name]
        assert number.description == "Pull request number"
        assert number.default is None
        repository = meta.vars[VariableName("repository")]
        assert repository.type is BUILTIN_TYPES[StringType.name]
        assert repository.default == "  team/project  "
        price = meta.vars[VariableName("price")]
        assert price.type is BUILTIN_TYPES[DecimalType.name]
        assert isinstance(price.default, Decimal)
        assert price.default.as_tuple() == Decimal("12.3400").as_tuple()

    def test_markdown_construct_section__reports_invalid_variable_name(self) -> None:
        [error] = construct_workflow("[vars.42]").unwrap_err()

        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "VariableName"
        assert error.value == "42"
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "vars.42.[key]")

    @pytest.mark.parametrize("name", ["unknown", "", "Integer"])
    def test_markdown_construct_section__reports_unknown_variable_type(self, name: str) -> None:
        [error] = construct_workflow(f'[vars.count]\ntype = "{name}"\ndefault = 0').unwrap_err()

        assert isinstance(error, UnknownVariableType)
        assert error.variable_type == VariableTypeName(name)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "vars.count.type")

    def test_markdown_construct_section__reports_invalid_variable_default(self) -> None:
        [error] = construct_workflow('[vars.count]\ntype = "integer"\ndefault = "42"').unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == IntegerType.name
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "vars.count.default")

    @pytest.mark.parametrize(
        ("config", "field"),
        [
            ("vars = []", "vars"),
            ('vars.count = "integer"', "vars.count"),
            ("vars.count.type = []", "vars.count.type"),
            ("vars.count.description = 42", "vars.count.description"),
            ("vars.count.extra = 1", "vars.count.extra"),
        ],
    )
    def test_markdown_construct_section__reports_invalid_declaration_shape(self, config: str, field: str) -> None:
        [error] = construct_workflow(config).unwrap_err()

        assert isinstance(error, MarkdownInvalidSectionConfig)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review")
        assert error.field == field

    def test_execute_section__adds_work_unit_for_resolved_start_operation(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(WorkflowMeta(start_operation_id=make.section_id("start"))),
                operation_section(id=make.section_id("start"), fsm_mode=FsmMode.final),
            ]
        )

        result = Workflow().execute_section(
            machine_make.task(),
            machine_make.work_unit(),
            artifact,
            make.section_id("workflow"),
        )

        assert result.is_ok()
        change = result.unwrap()[0]
        assert isinstance(change, ChangeAddWorkUnit)
        assert change.task_id == machine_make.TASK_ID
        assert change.operation_id == make.operation_id("start")

    def test_validate_section__accepts_connected_workflow_ending_in_final_operation(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(WorkflowMeta(start_operation_id=make.section_id("start"))),
                operation_section(id=make.section_id("start"), transitions={make.section_id("next")}),
                operation_section(id=make.section_id("next"), fsm_mode=FsmMode.final),
            ]
        )

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_ok()

    def test_validate_section__uses_first_tail_section_as_default_start_operation(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(WorkflowMeta()),
                operation_section(id=make.section_id("start"), fsm_mode=FsmMode.final),
            ]
        )

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_ok()

    def test_validate_section__rejects_non_workflow_section_meta(self) -> None:
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    id=make.section_id("workflow"),
                    kind=make.primitive_kind("donna.primitives.sections.text.Text"),
                    primary=True,
                )
            ]
        )

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], WorkflowSectionNotWorkflow)

    def test_validate_section__requires_start_operation_when_workflow_has_no_tail_sections(self) -> None:
        artifact = machine_make.artifact([workflow_section(WorkflowMeta())])

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], StartOperationMissing)

    def test_validate_section__reports_wrong_explicit_start_operation(self) -> None:
        artifact = machine_make.artifact([workflow_section(WorkflowMeta(start_operation_id=make.section_id("start")))])

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_err()
        errors = result.unwrap_err()
        assert isinstance(errors[0], ArtifactSectionNotFound)
        assert isinstance(errors[1], WrongStartOperation)

    def test_validate_section__reports_non_operation_workflow_section(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(WorkflowMeta(start_operation_id=make.section_id("start"))),
                operation_section(id=make.section_id("start"), transitions={make.section_id("next")}),
                machine_make.artifact_section(
                    id=make.section_id("next"),
                    kind=make.primitive_kind("donna.primitives.sections.text.Text"),
                ),
            ]
        )

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], SectionIsNotAnOperation)

    def test_validate_section__reports_invalid_transition_rules(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(WorkflowMeta(start_operation_id=make.section_id("start"))),
                operation_section(
                    id=make.section_id("start"),
                    transitions={make.section_id("next"), make.section_id("done")},
                ),
                operation_section(
                    id=make.section_id("next"),
                    transitions={make.section_id("done")},
                    fsm_mode=FsmMode.final,
                ),
                operation_section(id=make.section_id("done")),
            ]
        )

        result = Workflow().validate_section(artifact, make.section_id("workflow"))

        assert result.is_err()
        errors = result.unwrap_err()
        assert {type(error) for error in errors} == {FinalOperationHasTransitions, NoOutgoingTransitions}
