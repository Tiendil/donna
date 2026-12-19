from decimal import Decimal

import pytest
from llm_tool_cli.core.errors import FieldValidationError
from llm_tool_cli.core.result import Result

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidIdentifierFormat, InvalidVariableDefault
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import BUILTIN_TYPES, DecimalType, IntegerType, StringType
from donna.machine.artifacts import ArtifactSection
from donna.machine.changes import ChangeAddWorkUnit
from donna.machine.errors import ArtifactSectionNotFound, UnknownVariableType
from donna.machine.operations import FsmMode, OperationMeta
from donna.machine.tests import make as machine_make
from donna.primitives.artifacts.workflow import (
    DuplicateVariableReference,
    FinalOperationHasTransitions,
    LocalVariableShadowsWorkflowVariable,
    NoOutgoingTransitions,
    SectionIsNotAnOperation,
    StartOperationMissing,
    UndeclaredWorkflowVariable,
    Workflow,
    WorkflowConfig,
    WorkflowMeta,
    WorkflowOutsideH1,
    WorkflowSectionNotWorkflow,
    WrongStartOperation,
    find_workflow_sections,
)
from donna.primitives.tests import make
from donna.workspaces.errors import MarkdownInvalidSectionConfig
from donna.workspaces.markdown import SectionSource
from donna.workspaces.markdown_parser import construct_sections_from_markdown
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


def operation_source(config: str, body: str = "") -> SectionSource:
    return workspace_make.section_source_from_markdown(
        f"# Review\n\n## Step\n\n```toml donna\n{config}\n```\n\n{body}", section_index=1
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


class TestWorkflowConfig:
    def test_variable_reference_errors__checks_duplicates_even_when_declarations_are_invalid(self) -> None:
        name = VariableName("source")

        [error] = WorkflowConfig._variable_reference_errors("inputs", [name, name], None)

        assert error["loc"] == ("inputs", 1)
        failure = error["ctx"]["error"]
        assert isinstance(failure, FieldValidationError)
        assert isinstance(failure.diagnostic, DuplicateVariableReference)
        assert failure.diagnostic.variable_name == name

    @pytest.mark.parametrize("field", ["inputs", "outputs"])
    def test_validate_variable_references__reports_each_bad_entry(self, field: str) -> None:
        result = construct_workflow(f'[contract]\n{field} = ["name", "Name", "name"]\n[vars.name]')

        missing, duplicate = result.unwrap_err()
        assert isinstance(missing, UndeclaredWorkflowVariable)
        assert missing.variable_name == VariableName("Name")
        assert missing.scope == (machine_make.ARTIFACT_ID, "Review", f"contract.{field}.1")
        assert isinstance(duplicate, DuplicateVariableReference)
        assert duplicate.variable_name == VariableName("name")
        assert duplicate.scope == (machine_make.ARTIFACT_ID, "Review", f"contract.{field}.2")

    def test_validate_variable_references__requires_a_declaration_when_vars_is_omitted(self) -> None:
        [error] = construct_workflow('[contract]\ninputs = ["source"]').unwrap_err()

        assert isinstance(error, UndeclaredWorkflowVariable)
        assert error.variable_name == VariableName("source")

    def test_validate_variable_references__avoids_missing_name_errors_for_invalid_vars(self) -> None:
        [error] = construct_workflow('[contract]\noutputs = ["count"]\n[vars.count]\ntype = "unknown"').unwrap_err()

        assert isinstance(error, UnknownVariableType)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "vars.count.type")


class TestWorkflow:
    @pytest.mark.parametrize("config", ["", "[vars]"])
    def test_markdown_construct_meta__allows_no_declarations(self, config: str) -> None:
        meta = construct_workflow(config).unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.vars == {}

    @pytest.mark.parametrize(
        "config",
        [
            "",
            'start_operation_id = "next"',
            '[contract]\ninputs = ["x"]\noutputs = ["x"]\n[vars.x]',
            '[contract]\ninputs = true\noutputs = ["missing"]\n[vars.x]\ntype = "unknown"',
        ],
    )
    def test_markdown_construct_section__rejects_h2_workflow_before_config_validation(self, config: str) -> None:
        [error] = construct_workflow(config, primary=False).unwrap_err()

        assert isinstance(error, WorkflowOutsideH1)
        assert error.artifact_id == machine_make.ARTIFACT_ID
        assert error.section_title == "Review"

    def test_markdown_construct_section__rejects_untitled_h2_workflow_with_invalid_id(self) -> None:
        result = Workflow().markdown_construct_section(
            machine_make.ARTIFACT_ID,
            workspace_make.section_source(title=None),
            {"id": 42, "kind": "donna.lib.workflow"},
        )

        [error] = result.unwrap_err()
        assert isinstance(error, WorkflowOutsideH1)
        assert error.section_title == "<untitled>"

    def test_markdown_construct_section__rejects_each_h2_with_workflow_as_default_kind(self) -> None:
        sections = [workspace_make.section_source(title=title) for title in ("First", "Second")]
        result = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sections, default_section_kind=make.primitive_kind("donna.lib.workflow")
        )

        first, second = result.unwrap_err()
        assert isinstance(first, WorkflowOutsideH1)
        assert first.section_title == "First"
        assert isinstance(second, WorkflowOutsideH1)
        assert second.section_title == "Second"

    @pytest.mark.parametrize("config", ["", "[contract]", "[contract]\ninputs = []\noutputs = []"])
    def test_markdown_construct_meta__keeps_unlisted_variables_private(self, config: str) -> None:
        meta = construct_workflow(f"{config}\n[vars.private]").unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.inputs == []
        assert meta.outputs == []

    @pytest.mark.parametrize(
        ("setting", "inputs", "outputs"),
        [('inputs = ["x"]', [VariableName("x")], []), ('outputs = ["x"]', [], [VariableName("x")])],
    )
    def test_markdown_construct_meta__omitted_list_is_empty(
        self, setting: str, inputs: list[VariableName], outputs: list[VariableName]
    ) -> None:
        meta = construct_workflow(f"[vars.x]\n[contract]\n{setting}").unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.inputs == inputs
        assert meta.outputs == outputs

    @pytest.mark.parametrize("contract_first", [True, False])
    def test_markdown_construct_meta__preserves_input_and_output_order(self, contract_first: bool) -> None:
        contract = '[contract]\ninputs = ["source", "Shared"]\noutputs = ["shared", "Shared"]'
        declarations = "[vars.Shared]\n[vars.shared]\n[vars.source]"
        tables = [contract, declarations] if contract_first else [declarations, contract]
        result = construct_workflow("\n".join(tables))

        meta = result.unwrap().meta
        assert isinstance(meta, WorkflowMeta)
        assert meta.inputs == [VariableName("source"), VariableName("Shared")]
        assert meta.outputs == [VariableName("shared"), VariableName("Shared")]
        assert all(isinstance(name, VariableName) for name in meta.inputs + meta.outputs)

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

    @pytest.mark.parametrize(
        ("config", "field"),
        [
            ("[vars.42]", "vars.42.[key]"),
            ('[contract]\ninputs = ["42"]', "contract.inputs.0"),
            ('[contract]\noutputs = ["good", "42"]\n[vars.good]', "contract.outputs.1"),
        ],
    )
    def test_markdown_construct_section__reports_invalid_variable_name(self, config: str, field: str) -> None:
        [error] = construct_workflow(config).unwrap_err()

        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "VariableName"
        assert error.value == "42"
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", field)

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
            ("inputs = []", "inputs"),
            ("outputs = []", "outputs"),
            ("[[contract]]", "contract"),
            ("[contract]\nextra = []", "contract.extra"),
            ('[contract]\ninputs = "count"', "contract.inputs"),
            ("[contract]\noutputs = {}", "contract.outputs"),
            ("[contract]\ninputs = [42]", "contract.inputs.0"),
            ("[contract]\noutputs = [false]", "contract.outputs.0"),
        ],
    )
    def test_markdown_construct_section__reports_invalid_config_shape(self, config: str, field: str) -> None:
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

    def test_validate_section__allows_different_operations_to_reuse_a_local_name(self) -> None:
        header = construct_workflow("[vars.Result]").unwrap()
        sources = [
            operation_source(
                'id = "ask"\nkind = "donna.lib.request_action"\n[vars.result]', "$$donna goto show donna$$"
            ),
            operation_source(
                'id = "show"\nkind = "donna.lib.output"\nnext_operation_id = "run"\n[vars.result]\ndefault = "hello"'
            ),
            operation_source(
                'id = "run"\nkind = "donna.lib.run_script"\ngoto_on_success = "done"\ngoto_on_failure = "done"\n'
                '[vars.result]\ntype = "integer"\ndefault = 0',
                "```sh donna script\ntrue\n```\n",
            ),
            operation_source('id = "done"\n[vars.result]\ntype = "decimal"\ndefault = "12.3400"'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.finish")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        assert Workflow().validate_section(artifact, header.id).is_ok()
        expected = [
            (StringType.name, None),
            (StringType.name, "hello"),
            (IntegerType.name, 0),
            (DecimalType.name, Decimal("12.3400")),
        ]
        for operation, (name, default) in zip(operations, expected, strict=True):
            assert isinstance(operation.meta, OperationMeta)
            declaration = operation.meta.vars[VariableName("result")]
            assert declaration.type is BUILTIN_TYPES[name]
            assert declaration.default == default

    def test_validate_section__reports_local_conflicts_even_in_unreachable_operations(self) -> None:
        header = construct_workflow('[vars.pending]\n[vars.status]\ndefault = "ready"').unwrap()
        sources = [
            operation_source('id = "start"\n[vars.status]'),
            operation_source('id = "unused"\n[vars.pending]'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.finish")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        errors = Workflow().validate_section(artifact, header.id).unwrap_err()

        for error, (section, name) in zip(errors, (("start", "status"), ("unused", "pending")), strict=True):
            assert isinstance(error, LocalVariableShadowsWorkflowVariable)
            assert error.artifact_id == artifact.id
            assert error.section_id == SectionId(section)
            assert error.variable_name == VariableName(name)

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
