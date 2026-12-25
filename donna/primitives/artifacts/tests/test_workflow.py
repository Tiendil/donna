from decimal import Decimal

import pytest
from llm_tool_cli.core.errors import InvalidIdentifierFormat
from llm_tool_cli.core.result import Result

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import BUILTIN_TYPES, DecimalType, IntegerType, StringType
from donna.machine.artifacts import ArtifactSection
from donna.machine.calls import OperationCall
from donna.machine.changes import ChangeAddWorkUnit
from donna.machine.errors import (
    DuplicateVariableReference,
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    LocalVariableShadowsWorkflowVariable,
    UnassignedTransitionSource,
    UndeclaredOperationInput,
    UnknownVariableType,
    WorkflowSectionNotWorkflow,
)
from donna.machine.operations import FsmMode, OperationMeta, Transition, WorkflowMeta
from donna.machine.tests import make as machine_make
from donna.presentation import Shape
from donna.primitives.artifacts.workflow import (
    BuiltinWorkflowMeta,
    FinalOperationHasTransitions,
    NoOutgoingTransitions,
    StartOperationMissing,
    UndeclaredWorkflowVariable,
    Workflow,
    WorkflowConfig,
    WorkflowOutsideH1,
)
from donna.primitives.sections.hint import HintMeta, InvalidHintReference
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
        meta=meta or WorkflowMeta(start=OperationCall(id=SectionId("start"), inputs_from={})),
    )


def operation_section(
    *,
    id: SectionId,
    transitions: list[Transition] | None = None,
    fsm_mode: FsmMode = FsmMode.normal,
) -> ArtifactSection:
    return machine_make.artifact_section(
        id=id,
        kind=make.primitive_kind("donna.primitives.sections.text.Text"),
        meta=OperationMeta(
            fsm_mode=fsm_mode,
            allowed_transitions=transitions or [],
        ),
    )


class TestWorkflowConfig:
    def test_resolve_diagram__uses_a_stadium_for_the_workflow_start(self) -> None:
        config = WorkflowConfig(id=SectionId("review"), kind=make.primitive_kind("donna.lib.workflow"))

        diagram = config.resolve_diagram("Review")

        assert diagram.label == "Review"
        assert diagram.shape == Shape.stadium

    def test_model_validate__requires_local_hint_ids(self) -> None:
        [error] = construct_workflow('hints = ["common", "@/other.donna.md:review"]').unwrap_err()

        assert isinstance(error, InvalidIdentifierFormat)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "hints.1")

    @pytest.mark.parametrize(("field", "other"), [("inputs", "outputs"), ("outputs", "inputs")])
    def test_model_validate__duplicate_defers_visibility_checks_for_both_lists(self, field: str, other: str) -> None:
        result = construct_workflow(
            f'[contract]\n{field} = ["name", "Name", "Name"]\n{other} = ["missing"]\n[vars.name]\ntype = "string"'
        )

        [error] = result.unwrap_err()
        assert isinstance(error, DuplicateVariableReference)
        assert error.variable_name == VariableName("Name")
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", f"contract.{field}.2")

    def test_validate_variable_references__checks_both_lists_when_unique(self) -> None:
        result = construct_workflow(
            '[contract]\ninputs = ["name", "Name"]\noutputs = ["missing"]\n[vars.name]\ntype = "string"'
        )

        errors = result.unwrap_err()
        assert len(errors) == 2
        missing = set()
        for error in errors:
            assert isinstance(error, UndeclaredWorkflowVariable)
            missing.add((error.variable_name, error.scope))
        assert missing == {
            (VariableName("Name"), (machine_make.ARTIFACT_ID, "Review", "contract.inputs.1")),
            (VariableName("missing"), (machine_make.ARTIFACT_ID, "Review", "contract.outputs.0")),
        }

    def test_validate_variable_references__requires_a_declaration_when_vars_is_omitted(self) -> None:
        [error] = construct_workflow('[contract]\ninputs = ["source"]').unwrap_err()

        assert isinstance(error, UndeclaredWorkflowVariable)
        assert error.variable_name == VariableName("source")

    def test_validate_variable_references__skips_visibility_checks_when_vars_are_invalid(self) -> None:
        [error] = construct_workflow('[contract]\noutputs = ["count"]\n[vars.count]\ntype = "unknown"').unwrap_err()

        assert isinstance(error, UnknownVariableType)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "vars.count.type")

    def test_model_validate__checks_duplicates_even_when_vars_are_invalid(self) -> None:
        result = construct_workflow('[contract]\noutputs = ["count", "count"]\n[vars.count]\ntype = "unknown"')

        error, duplicate = result.unwrap_err()
        assert isinstance(error, UnknownVariableType)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review", "vars.count.type")
        assert isinstance(duplicate, DuplicateVariableReference)
        assert duplicate.variable_name == VariableName("count")
        assert duplicate.scope == (machine_make.ARTIFACT_ID, "Review", "contract.outputs.1")


class TestWorkflow:
    @pytest.mark.parametrize(("config", "expected"), [("", "first"), ('start = "last()"', "last")])
    def test_describe_control_flow__resolves_entry_and_orders_shared_hints(self, config: str, expected: str) -> None:
        header = construct_workflow('hints = ["rules", "checks"]\n' + config).unwrap()
        first = operation_section(id=SectionId("first"), fsm_mode=FsmMode.final)
        last = operation_section(id=SectionId("last"), fsm_mode=FsmMode.final)
        checks = machine_make.artifact_section(id=SectionId("checks"), meta=HintMeta(referenced_variables=[]))
        rules = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[]))
        artifact = machine_make.artifact([header, first, last, checks, rules])

        flow = Workflow().describe_control_flow(artifact, header.id).unwrap()

        [start] = flow.routes
        assert start.transition == Transition(destination_id=SectionId(expected), field="start", inputs_from={})
        assert flow.hints == [checks.id, rules.id]

    @pytest.mark.parametrize("config", ["", "[vars]"])
    def test_markdown_construct_meta__allows_no_declarations(self, config: str) -> None:
        meta = construct_workflow(config).unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.vars == {}

    @pytest.mark.parametrize(
        "config",
        [
            "",
            'start = "next()"',
            '[contract]\ninputs = ["x"]\noutputs = ["x"]\n[vars.x]\ntype = "string"',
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
        meta = construct_workflow(f'{config}\n[vars.private]\ntype = "string"').unwrap().meta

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
        meta = construct_workflow(f'[vars.x]\ntype = "string"\n[contract]\n{setting}').unwrap().meta

        assert isinstance(meta, WorkflowMeta)
        assert meta.inputs == inputs
        assert meta.outputs == outputs

    @pytest.mark.parametrize("contract_first", [True, False])
    def test_markdown_construct_meta__preserves_input_and_output_order(self, contract_first: bool) -> None:
        contract = '[contract]\ninputs = ["source", "Shared"]\noutputs = ["shared", "Shared"]'
        declarations = '[vars.Shared]\ntype = "string"\n[vars.shared]\ntype = "string"\n[vars.source]\ntype = "string"'
        tables = [contract, declarations] if contract_first else [declarations, contract]
        result = construct_workflow("\n".join(tables))

        meta = result.unwrap().meta
        assert isinstance(meta, WorkflowMeta)
        assert meta.inputs == [VariableName("source"), VariableName("Shared")]
        assert meta.outputs == [VariableName("shared"), VariableName("Shared")]
        assert all(isinstance(name, VariableName) for name in meta.inputs + meta.outputs)

    def test_markdown_construct_meta__keeps_resolved_declarations(self) -> None:
        result = construct_workflow(
            'start = "start()"\n'
            '[vars.pr_number]\ntype = "integer"\ndescription = "Pull request number"\n'
            '[vars.repository]\ntype = "string"\ndefault = "  team/project  "\n'
            '[vars.price]\ntype = "decimal"\ndefault = "12.3400"'
        )

        meta = result.unwrap().meta
        assert isinstance(meta, WorkflowMeta)
        assert meta.start == OperationCall(id=SectionId("start"), inputs_from={})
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
        ("config", "field", "value"),
        [
            ('[vars.42]\ntype = "string"', "vars.42.[key]", "42"),
            ('[contract]\ninputs = ["42"]', "contract.inputs.0", "42"),
            ('[contract]\noutputs = ["good", "42"]\n[vars.good]\ntype = "string"', "contract.outputs.1", "42"),
            ("[contract]\ninputs = [42]", "contract.inputs.0", "42"),
            ("[contract]\noutputs = [false]", "contract.outputs.0", "False"),
        ],
    )
    def test_markdown_construct_section__reports_invalid_variable_name(
        self, config: str, field: str, value: str
    ) -> None:
        [error] = construct_workflow(config).unwrap_err()

        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "VariableName"
        assert error.value == value
        assert error.extra_chars == ".-"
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
            ('start = { id = "first" }', "start"),
            ('start = "first"', "start"),
            ('start = "first(y=x, y=z)"', "start"),
            ('bindings = ["x -> start:y"]', "bindings"),
            ("vars = []", "vars"),
            ('vars.count = "integer"', "vars.count"),
            ("[vars.count]", "vars.count.type"),
            ('[vars.count]\ndefault = "text"', "vars.count.type"),
            ("vars.count.type = []", "vars.count.type"),
            ('[vars.count]\ntype = "integer"\ndescription = 42', "vars.count.description"),
            ('[vars.count]\ntype = "integer"\nextra = 1', "vars.count.extra"),
            ("inputs = []", "inputs"),
            ("outputs = []", "outputs"),
            ('hints = "common"', "hints"),
            ("[[contract]]", "contract"),
            ("[contract]\nextra = []", "contract.extra"),
            ('[contract]\ninputs = "count"', "contract.inputs"),
            ("[contract]\noutputs = {}", "contract.outputs"),
        ],
    )
    def test_markdown_construct_section__reports_invalid_config_shape(self, config: str, field: str) -> None:
        [error] = construct_workflow(config).unwrap_err()

        assert isinstance(error, MarkdownInvalidSectionConfig)
        assert error.scope == (machine_make.ARTIFACT_ID, "Review")
        assert error.field == field

    @pytest.mark.parametrize(("config", "expected"), [("", "first"), ('start = "start()"', "start")])
    def test_execute_section__adds_work_unit_for_resolved_start_operation(self, config: str, expected: str) -> None:
        header = construct_workflow(config).unwrap()
        artifact = machine_make.artifact(
            [
                header,
                operation_section(id=SectionId("first"), fsm_mode=FsmMode.final),
                operation_section(id=make.section_id("start"), fsm_mode=FsmMode.final),
            ]
        )

        workflow_id = make.operation_id("review")
        result = Workflow().execute_section(
            machine_make.task(workflow_id=workflow_id),
            machine_make.work_unit(operation_id=workflow_id),
            artifact,
            header.id,
        )

        assert result.is_ok()
        change = result.unwrap()[0]
        assert isinstance(change, ChangeAddWorkUnit)
        assert change.visit.task_id == machine_make.TASK_ID
        assert change.visit.operation_id == make.operation_id(expected)

    def test_execute_section__passes_one_source_to_multiple_start_arguments(self) -> None:
        header = construct_workflow(
            'start = "initial(text=label, copy=label)"\n[vars.label]\ntype = "string"\n[contract]\ninputs = ["label"]'
        ).unwrap()
        [start] = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID,
            [
                operation_source(
                    'id = "initial"\n[vars.text]\ntype = "string"\n[vars.copy]\ntype = "string"\n'
                    '[contract]\ninputs = ["text", "copy"]'
                )
            ],
            default_section_kind=make.primitive_kind("donna.lib.finish"),
        ).unwrap()
        artifact = machine_make.artifact([header, start])
        workflow_id = make.operation_id("review")
        task = machine_make.task(workflow_id=workflow_id).replace(variables=machine_make.variables(label="ready"))
        unit = machine_make.work_unit(operation_id=workflow_id)

        [change] = Workflow().execute_section(task, unit, artifact, header.id).unwrap()

        assert isinstance(change, ChangeAddWorkUnit)
        assert change.visit.operation_id == make.operation_id("initial")
        assert change.visit.variables == machine_make.variables(text="ready", copy="ready")

    def test_execute_section__workflow_input_can_validate_but_needs_a_value_on_entry(self) -> None:
        header = construct_workflow(
            'start = "start(number=pr)"\n[vars.pr]\ntype = "integer"\n[contract]\ninputs = ["pr"]'
        ).unwrap()
        [start] = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID,
            [operation_source('id = "start"\n[vars.number]\ntype = "integer"\n[contract]\ninputs = ["number"]')],
            default_section_kind=make.primitive_kind("donna.lib.finish"),
        ).unwrap()
        artifact = machine_make.artifact([header, start])
        workflow_id = make.operation_id("review")

        assert Workflow().validate_section(artifact, header.id).is_ok()
        [error] = (
            Workflow()
            .execute_section(
                machine_make.task(workflow_id=workflow_id),
                machine_make.work_unit(operation_id=workflow_id),
                artifact,
                header.id,
            )
            .unwrap_err()
        )

        assert isinstance(error, UnassignedTransitionSource)
        assert error.field == "start"
        assert error.input_name == VariableName("number")
        assert error.variable_name == VariableName("pr")

    def test_validate_section__reports_every_route_that_reads_a_child_output_without_a_call(self) -> None:
        header = construct_workflow(
            'start = "done(text=child:report)"\n[vars.report]\ntype = "string"\ndefault = "ready"'
        ).unwrap()
        sources = [
            operation_source('id = "show"\nkind = "donna.lib.output"\nnext = "done(text=child:report)"'),
            operation_source(
                'id = "check"\nkind = "donna.lib.run_script"\n'
                'on_success = "done(text=child:report)"\n'
                'on_failure = "done(text=child:report)"\n'
                'on_exit.124 = "done(text=child:report)"',
                "```sh donna script\ntrue\n```\n",
            ),
            operation_source('id = "done"\n[vars.text]\ntype = "string"\n[contract]\ninputs = ["text"]'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.finish")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        errors = Workflow().validate_section(artifact, header.id).unwrap_err()

        fields = set()
        for error in errors:
            assert isinstance(error, InvalidTransitionBinding)
            assert error.destination_id == SectionId("done")
            assert error.input_name == VariableName("text")
            assert "child:report" in error.reason
            fields.add(error.field)
        assert fields == {"start", "next", "on_success", "on_failure", "on_exit.124"}

    def test_validate_section__first_operation_needs_a_binding_for_a_required_local(self) -> None:
        header = construct_workflow("").unwrap()
        [start] = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID,
            [operation_source('id = "start"\n[vars.label]\ntype = "string"\n[contract]\ninputs = ["label"]')],
            default_section_kind=make.primitive_kind("donna.lib.finish"),
        ).unwrap()

        [error] = Workflow().validate_section(machine_make.artifact([header, start]), header.id).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.field == "start"
        assert error.input_name == VariableName("label")

    @pytest.mark.parametrize("config", ["", 'hints = ["rules", "checks"]'])
    def test_markdown_construct_meta__collects_the_selected_hint_ids(self, config: str) -> None:
        meta = construct_workflow(config).unwrap().meta

        assert isinstance(meta, BuiltinWorkflowMeta)
        assert meta.hints == (frozenset({SectionId("rules"), SectionId("checks")}) if config else frozenset())

    def test_validate_section__rejects_an_invalid_workflow_hint(self) -> None:
        header = construct_workflow('hints = ["missing"]').unwrap()
        start = operation_section(id=SectionId("start"), fsm_mode=FsmMode.final)
        artifact = machine_make.artifact([header, start])

        assert Workflow().validate_section(artifact, header.id).unwrap_err() == [
            InvalidHintReference(artifact_id=artifact.id, section_id=header.id, hint_id=SectionId("missing"))
        ]

    def test_validate_references__allows_workflow_inputs_and_reused_local_inputs(self) -> None:
        header = construct_workflow('[vars.Result]\ntype = "string"').unwrap()
        contract = '[contract]\ninputs = ["result", "Result"]'
        sources = [
            operation_source(
                f'id = "ask"\nkind = "donna.lib.request_action"\n{contract}\n[vars.result]\ntype = "string"',
                '$$donna {"transitions":["show"]} donna$$',
            ),
            operation_source(
                'id = "show"\nkind = "donna.lib.output"\nnext = "run()"\n'
                f'[vars.result]\ntype = "string"\ndefault = "hello"\n{contract}'
            ),
            operation_source(
                'id = "run"\nkind = "donna.lib.run_script"\non_success = "done()"\non_failure = "done()"\n'
                f'{contract}\n[vars.result]\ntype = "integer"\ndefault = 0',
                "```sh donna script\ntrue\n```\n",
            ),
            operation_source(f'id = "done"\n[vars.result]\ntype = "decimal"\ndefault = "12.3400"\n{contract}'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.finish")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        assert isinstance(header.meta, WorkflowMeta)
        assert Workflow._validate_references(artifact, header.meta).is_ok()
        assert header.meta.inputs == []
        expected = [
            (StringType.name, None),
            (StringType.name, "hello"),
            (IntegerType.name, 0),
            (DecimalType.name, Decimal("12.3400")),
        ]
        for operation, (name, default) in zip(operations, expected, strict=True):
            assert isinstance(operation.meta, OperationMeta)
            assert operation.meta.inputs == [VariableName("result"), VariableName("Result")]
            assert all(isinstance(item, VariableName) for item in operation.meta.inputs)
            assert set(operation.meta.vars) == {VariableName("result")}
            declaration = operation.meta.vars[VariableName("result")]
            assert declaration.type is BUILTIN_TYPES[name]
            assert declaration.default == default

    @pytest.mark.parametrize("name", ["target", "source", "unknown"])
    def test_validate_references__stops_at_first_out_of_scope_input(self, name: str) -> None:
        header = construct_workflow('[vars.Target]\ntype = "string"').unwrap()
        sources = [
            operation_source('id = "start"\n[vars.source]\ntype = "string"'),
            operation_source(f'id = "unused"\n[contract]\ninputs = ["Target", "{name}", "later"]'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.finish")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        assert isinstance(header.meta, WorkflowMeta)
        [error] = Workflow._validate_references(artifact, header.meta).unwrap_err()

        assert isinstance(error, UndeclaredOperationInput)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("unused")
        assert error.variable_name == VariableName(name)

    @pytest.mark.parametrize("name", ["status", "pending"])
    def test_validate_section__reports_local_conflicts_even_in_unreachable_operations(self, name: str) -> None:
        header = construct_workflow(
            '[vars.pending]\ntype = "string"\n[vars.status]\ntype = "string"\ndefault = "ready"'
        ).unwrap()
        sources = [
            operation_source('id = "start"'),
            operation_source(f'id = "unused"\n[vars.{name}]\ntype = "string"'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.finish")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        [error] = Workflow().validate_section(artifact, header.id).unwrap_err()

        assert isinstance(error, LocalVariableShadowsWorkflowVariable)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("unused")
        assert error.variable_name == VariableName(name)

    def test_validate_section__allows_cycles_and_text_notes(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(),
                operation_section(id=SectionId("start"), transitions=machine_make.goto_transitions(SectionId("next"))),
                operation_section(id=SectionId("next"), transitions=machine_make.goto_transitions(SectionId("start"))),
                machine_make.artifact_section(id=SectionId("note")),
            ]
        )

        result = Workflow().validate_section(artifact, SectionId("workflow"))

        assert result.is_ok()

    def test_validate_section__stops_after_variable_failure_in_unreachable_operation(self) -> None:
        sources = [
            operation_source('id = "start"'),
            operation_source('id = "unused"\n[contract]\ninputs = ["missing"]'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.request_action")
        ).unwrap()
        artifact = machine_make.artifact([workflow_section(), *operations])

        [error] = Workflow().validate_section(artifact, make.section_id("workflow")).unwrap_err()

        assert isinstance(error, UndeclaredOperationInput)
        assert error.section_id == SectionId("unused")
        assert error.variable_name == VariableName("missing")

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

    @pytest.mark.parametrize("target", ["missing", "workflow", "note"])
    def test_validate_section__requires_a_real_entry_operation(self, target: str) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(WorkflowMeta(start=OperationCall(id=SectionId(target), inputs_from={}))),
                machine_make.artifact_section(id=SectionId("note")),
            ]
        )

        [error] = Workflow().validate_section(artifact, SectionId("workflow")).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("workflow")
        assert error.field == "start"
        assert error.destination_id == SectionId(target)

    @pytest.mark.parametrize("target", ["note", "missing"])
    def test_validate_section__reports_a_custom_operation_field(self, target: str) -> None:
        route = Transition(destination_id=SectionId(target), field="on_retry", inputs_from={})
        artifact = machine_make.artifact(
            [
                workflow_section(),
                operation_section(id=SectionId("start"), fsm_mode=FsmMode.final),
                operation_section(id=SectionId("unused"), transitions=[route]),
                machine_make.artifact_section(id=SectionId("note")),
            ]
        )

        [error] = Workflow().validate_section(artifact, SectionId("workflow")).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("unused")
        assert error.field == "on_retry"
        assert error.destination_id == SectionId(target)

    @pytest.mark.parametrize("entry", ["start", "done"])
    @pytest.mark.parametrize("target", ["missing", "note", "review"])
    def test_validate_section__reports_invalid_goto_even_in_unreachable_actions(self, entry: str, target: str) -> None:
        header = construct_workflow(f'start = "{entry}()"').unwrap()
        invalid_goto = f'$$donna {{"transitions":["{target}"]}} donna$$'
        sources = [
            operation_source('id = "start"\nkind = "donna.lib.output"\nnext = "verify()"'),
            operation_source(
                'id = "verify"\nkind = "donna.lib.request_action"',
                '$$donna {"transitions":["done"]} donna$$ or ' + invalid_goto,
            ),
            operation_source('id = "done"\nkind = "donna.lib.finish"'),
            operation_source('id = "note"'),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.text")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        [error] = Workflow().validate_section(artifact, header.id).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("verify")
        assert error.field == "transitions"
        assert error.destination_id == SectionId(target)

    def test_validate_section__allows_action_inputs_to_be_supplied_at_completion(self) -> None:
        header = construct_workflow("").unwrap()
        sources = [
            operation_source(
                'id = "ask"\nkind = "donna.lib.request_action"',
                '$$donna {"transitions":["done"]} donna$$',
            ),
            operation_source(
                'id = "done"\nkind = "donna.lib.finish"\n'
                '[vars.answer]\ntype = "string"\n[contract]\ninputs = ["answer"]'
            ),
        ]
        operations = construct_sections_from_markdown(
            machine_make.ARTIFACT_ID, sources, default_section_kind=make.primitive_kind("donna.lib.text")
        ).unwrap()
        artifact = machine_make.artifact([header, *operations])

        assert Workflow().validate_section(artifact, header.id).is_ok()

    @pytest.mark.parametrize("mode", [FsmMode.start, FsmMode.normal])
    def test_validate_route_count__requires_an_outgoing_route_for_nonfinal_operations(self, mode: FsmMode) -> None:
        workflow = workflow_section()
        operation = operation_section(id=SectionId("step"), fsm_mode=mode)

        [error] = Workflow._validate_route_count(workflow, operation).unwrap_err()

        assert isinstance(error, NoOutgoingTransitions)
        assert error.section_id == workflow.id
        assert error.workflow_section_id == operation.id

    def test_validate_section__rejects_outgoing_transitions_on_unreachable_final_operation(self) -> None:
        start = operation_section(id=SectionId("start"), fsm_mode=FsmMode.final)
        final = operation_section(
            id=SectionId("unused"), transitions=machine_make.goto_transitions(start.id), fsm_mode=FsmMode.final
        )
        artifact = machine_make.artifact([workflow_section(), start, final])

        [error] = Workflow().validate_section(artifact, SectionId("workflow")).unwrap_err()

        assert isinstance(error, FinalOperationHasTransitions)
        assert error.workflow_section_id == final.id

    def test_validate_section__rejects_unreachable_nonfinal_operation_without_transitions(self) -> None:
        artifact = machine_make.artifact(
            [
                workflow_section(),
                operation_section(id=SectionId("start"), fsm_mode=FsmMode.final),
                operation_section(id=SectionId("unused")),
            ]
        )

        [error] = Workflow().validate_section(artifact, SectionId("workflow")).unwrap_err()

        assert isinstance(error, NoOutgoingTransitions)
        assert error.workflow_section_id == SectionId("unused")
