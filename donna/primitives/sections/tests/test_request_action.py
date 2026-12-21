import pytest
from pydantic import ValidationError

from donna.domain.errors import InvalidIdentifier
from donna.machine.changes import ChangeAddActionRequest
from donna.machine.operations import FsmMode, OperationMeta, Transition
from donna.machine.tests import make as machine_make
from donna.primitives.sections.request_action import RequestAction, RequestActionConfig, TransitionCollector
from donna.primitives.tests import make
from donna.workspaces.tests import make as workspace_make


class TestTransitionCollector:
    def test_from_tokens__keeps_distinct_destinations_in_first_use_order(self) -> None:
        source = workspace_make.section_source_from_markdown(
            "# Workflow\n\nChoose `$$donna goto next donna$$` or $$donna   goto   done   donna$$."
            "\n\nRepeat $$donna goto next donna$$."
        )

        collector = TransitionCollector.from_tokens(*source.analysis_source.tokens)

        assert collector.destinations() == [make.section_id("next"), make.section_id("done")]

    def test_from_tokens__reads_fence_info_before_the_code(self) -> None:
        source = workspace_make.section_source_from_markdown(
            "# Workflow\n\n```text $$donna goto _first donna$$\n$$donna goto last_ donna$$\n```"
        )

        collector = TransitionCollector.from_tokens(*source.analysis_source.tokens)

        assert collector.destinations() == [make.section_id("_first"), make.section_id("last_")]

    def test_push_tokens__preserves_order_across_texts_and_tokens(self) -> None:
        source = workspace_make.section_source_from_markdown("# Workflow\n\n$$donna goto x donna$$")
        collector = TransitionCollector()

        collector.push_texts("$$donna goto z donna$$", "$$donna goto y donna$$")
        collector.push_tokens(*source.analysis_source.tokens)
        collector.push_texts("$$donna goto z donna$$")

        assert collector.destinations() == [make.section_id("z"), make.section_id("y"), make.section_id("x")]

    def test_destinations__empty_inputs(self) -> None:
        collector = TransitionCollector.from_tokens()

        collector.push_tokens()
        collector.push_texts()

        assert collector.destinations() == []

    def test_push_texts__ignores_text_without_goto(self) -> None:
        collector = TransitionCollector()

        collector.push_texts("No choices", "$$donna task_variable x donna$$")

        assert collector.destinations() == []

    def test_push_texts__rejects_invalid_section_id(self) -> None:
        with pytest.raises(InvalidIdentifier):
            TransitionCollector().push_texts("$$donna goto folder/next donna$$")


class TestRequestActionConfig:
    def test_validate_fsm_mode__rejects_final_mode(self) -> None:
        with pytest.raises(ValidationError):
            RequestActionConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.request_action.RequestAction"),
                fsm_mode=FsmMode.final,
            )


class TestRequestAction:
    def test_markdown_construct_meta__uses_analysis_markdown_for_allowed_transitions(self) -> None:
        source = workspace_make.section_source_from_markdown(
            "# Workflow\n\n## Ask\n\nChoose one.\n\n$$donna goto next donna$$\n",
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
        assert isinstance(meta, OperationMeta)
        assert meta.allowed_transitions == [
            Transition(destination_id=make.section_id("next"), field="goto", inputs_from=None)
        ]

    def test_execute_section__adds_action_request_for_current_operation(self) -> None:
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    id=make.section_id("start"),
                    kind=make.primitive_kind("donna.primitives.sections.request_action.RequestAction"),
                    title="Ask agent",
                    description="Do the work",
                    meta=OperationMeta(allowed_transitions=machine_make.goto_transitions(make.section_id("next"))),
                )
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
