import pytest
from llm_tool_cli.core.errors import EnvironmentError
from pydantic import ValidationError

from donna.domain.ids import SectionId, VariableName
from donna.machine.changes import ChangeAddActionRequest
from donna.machine.operations import FsmMode, Transition, WorkflowMeta
from donna.machine.tests import make as machine_make
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.presentation import Shape
from donna.primitives.artifacts.workflow import BuiltinWorkflowMeta
from donna.primitives.sections.hint import HintMeta, InvalidHintReference, UnassignedHintVariable
from donna.primitives.sections.request_action import (
    RequestAction,
    RequestActionConfig,
    RequestActionDiagramConfig,
    RequestActionMeta,
    resolve_action_hints,
)
from donna.primitives.tests import make
from donna.protocol import HintCell
from donna.workspaces.tests import make as workspace_make


class TestRequestActionDiagramConfig:
    @pytest.mark.parametrize("label", ["Y", " Approve "])
    def test_resolve__preserves_custom_shape_and_choice_labels(self, label: str) -> None:
        config = RequestActionDiagramConfig.model_validate({"shape": "hex", "choices": {"done": label}})

        diagram = config.resolve("Review", is_endpoint=False)

        assert diagram.choices == {SectionId("done"): label}
        assert diagram.shape == Shape.hexagon

    def test_model_validate__rejects_empty_choice_label(self) -> None:
        with pytest.raises(ValidationError) as caught:
            RequestActionDiagramConfig.model_validate({"choices": {"done": ""}})

        [error] = caught.value.errors()
        assert error["loc"] == ("choices", "done")

    def test_resolve__defaults_to_inverted_trapezoid_without_choice_labels(self) -> None:
        diagram = RequestActionDiagramConfig(label="Review").resolve("Ask", is_endpoint=False)

        assert diagram.shape == Shape.trap_t
        assert diagram.choices == {}


class TestRequestActionConfig:
    def test_validate_fsm_mode__rejects_final_mode(self) -> None:
        with pytest.raises(ValidationError):
            RequestActionConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.request_action.RequestAction"),
                fsm_mode=FsmMode.final,
            )


class TestResolveActionHints:
    def test_combines_workflow_and_request_hints_in_section_order(self) -> None:
        name = VariableName("scope")
        rules = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[name]))
        checks = machine_make.artifact_section(id=SectionId("checks"), meta=HintMeta(referenced_variables=[]))
        workflow = BuiltinWorkflowMeta(hints=frozenset({rules.id}), vars={name: machine_make.string_config()})
        request = RequestActionMeta(allowed_transitions=[], hints=frozenset({checks.id}))
        operation = machine_make.artifact_section(id=SectionId("ask"), meta=request)
        primary = machine_make.artifact_section(primary=True, meta=workflow)
        artifact = machine_make.artifact([primary, operation, checks, rules])

        assert resolve_action_hints(artifact, operation, machine_make.variables(scope="")).unwrap() == [checks, rules]

    def test_only_selected_hints_require_assigned_values(self) -> None:
        name = VariableName("scope")
        hint = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[name]))
        primary = machine_make.artifact_section(
            primary=True, meta=WorkflowMeta(vars={name: machine_make.string_config()})
        )
        request = RequestActionMeta(allowed_transitions=[], hints=frozenset())
        draft = machine_make.artifact_section(id=SectionId("draft"), meta=request)
        review = machine_make.artifact_section(
            id=SectionId("review"), meta=request.replace(hints=frozenset({hint.id}))
        )
        artifact = machine_make.artifact([primary, draft, review, hint])

        assert resolve_action_hints(artifact, draft, {}).unwrap() == []
        assert resolve_action_hints(artifact, review, {}).unwrap_err() == [
            UnassignedHintVariable(artifact_id=artifact.id, section_id=review.id, hint_id=hint.id, variable_name=name)
        ]


class TestRequestAction:
    def test_describe_control_flow__keeps_destinations_and_only_local_hints(self) -> None:
        shared = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[]))
        local = machine_make.artifact_section(id=SectionId("checks"), meta=HintMeta(referenced_variables=[]))
        primary = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset({shared.id})))
        choices = machine_make.goto_transitions(SectionId("retry"), SectionId("done"))
        request = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(allowed_transitions=choices, hints=frozenset({local.id}))
        )
        artifact = machine_make.artifact([primary, request, shared, local])

        flow = RequestAction().describe_control_flow(artifact, request.id).unwrap()

        assert [route.transition for route in flow.routes] == choices
        assert flow.hints == [local.id]

    def test_validate_section__reports_its_own_invalid_reference(self) -> None:
        primary = machine_make.artifact_section(
            primary=True, meta=BuiltinWorkflowMeta(hints=frozenset({SectionId("other")}))
        )
        operation = machine_make.artifact_section(
            id=SectionId("ask"),
            meta=RequestActionMeta(hints=frozenset({SectionId("missing")}), allowed_transitions=[]),
        )
        artifact = machine_make.artifact([primary, operation])

        assert RequestAction().validate_section(artifact, operation.id).unwrap_err() == [
            InvalidHintReference(artifact_id=artifact.id, section_id=operation.id, hint_id=SectionId("missing"))
        ]

    def test_validate_section__accepts_a_reference_before_the_variable_has_a_value(self) -> None:
        name = VariableName("scope")
        primary = machine_make.artifact_section(
            primary=True, meta=WorkflowMeta(vars={name: machine_make.string_config()})
        )
        hint = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[name]))
        operation = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(hints=frozenset({hint.id}), allowed_transitions=[])
        )
        artifact = machine_make.artifact([primary, operation, hint])

        assert RequestAction().validate_section(artifact, operation.id).is_ok()

    def test_supplementary_action_request_cells__uses_current_hint_text_and_identifies_the_request(self) -> None:
        hint = machine_make.artifact_section(
            id=SectionId("rules"), meta=HintMeta(referenced_variables=[]), title="Rules", description="Preview."
        )
        primary = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset({hint.id})))
        operation = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(allowed_transitions=[], hints=frozenset())
        )
        view = machine_make.artifact([primary, operation, hint])
        rendered = machine_make.artifact([primary, operation, hint.replace(description="Check spelling.")])

        with services_scope(MachineServices(artifact=rendered)):
            cells = (
                RequestAction()
                .supplementary_action_request_cells(
                    machine_make.task(), view, operation.id, machine_make.ACTION_REQUEST_ID
                )
                .unwrap()
            )

        assert cells == [
            HintCell(
                artifact_id=rendered.id,
                hint_id=hint.id,
                action_request_ids=(machine_make.ACTION_REQUEST_ID,),
                title="Rules",
                content="Check spelling.",
            )
        ]

    def test_supplementary_action_request_cells__skips_rendering_when_there_are_no_hint_sections(self) -> None:
        primary = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset()))
        operation = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(allowed_transitions=[], hints=frozenset())
        )
        artifact = machine_make.artifact([primary, operation])

        with services_scope(MachineServices()):
            cells = (
                RequestAction()
                .supplementary_action_request_cells(
                    machine_make.task(), artifact, operation.id, machine_make.ACTION_REQUEST_ID
                )
                .unwrap()
            )

        assert cells == []

    def test_supplementary_action_request_cells__propagates_render_failures(self) -> None:
        primary = machine_make.artifact_section(primary=True, meta=WorkflowMeta())
        hint = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[]))
        operation = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(allowed_transitions=[], hints=frozenset({hint.id}))
        )
        artifact = machine_make.artifact([primary, operation, hint])
        failure = EnvironmentError(code="render.unavailable", message="Rendering failed")

        with services_scope(MachineServices(artifact_error=[failure])):
            result = RequestAction().supplementary_action_request_cells(
                machine_make.task(), artifact, operation.id, machine_make.ACTION_REQUEST_ID
            )

        assert result.unwrap_err() == [failure]

    def test_markdown_construct_meta__keeps_transitions_in_first_use_order(self) -> None:
        source = workspace_make.section_source_from_markdown(
            '# Workflow\n\n## Ask\n\nChoose $$donna {"transitions":["next","done"]} donna$$.\n\n'
            '$$donna {"transitions":["next","other"]} donna$$\n',
            section_index=1,
        )

        result = RequestAction().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=source,
            section_config=RequestActionConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.request_action.RequestAction"),
            ),
            description="Choose one.",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, RequestActionMeta)
        assert meta.hints == frozenset()
        assert meta.allowed_transitions == [
            Transition(destination_id=make.section_id("next"), field="transitions", inputs_from=None),
            Transition(destination_id=make.section_id("done"), field="transitions", inputs_from=None),
            Transition(destination_id=make.section_id("other"), field="transitions", inputs_from=None),
        ]

    def test_execute_section__adds_action_request_for_current_operation(self) -> None:
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(primary=True, meta=WorkflowMeta()),
                machine_make.artifact_section(
                    id=make.section_id("start"),
                    kind=make.primitive_kind("donna.primitives.sections.request_action.RequestAction"),
                    title="Ask agent",
                    description="Do the work",
                    meta=RequestActionMeta(
                        hints=frozenset(),
                        allowed_transitions=machine_make.goto_transitions(make.section_id("next")),
                    ),
                ),
            ]
        )

        result = RequestAction().execute_section(
            machine_make.task(),
            machine_make.work_unit(operation_id=make.operation_id("start")),
            artifact,
            make.section_id("start"),
        )

        assert result.is_ok()
        change = result.unwrap()[0]
        assert isinstance(change, ChangeAddActionRequest)
        assert change.action_request.id is None
        assert change.action_request.task_id == machine_make.TASK_ID
        assert change.action_request.title == "Ask agent"
        assert change.action_request.request == "Do the work"
        assert change.action_request.operation_id == make.operation_id("start")
