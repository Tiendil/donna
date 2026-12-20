import pytest
from llm_tool_cli.config.runtime import runtime_config
from llm_tool_cli.config.tests.fixtures import runtime_settings
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err
from llm_tool_cli.output import output
from llm_tool_cli.protocol import Protocol
from pytest_mock import MockerFixture

from donna.context.tests.helpers import FakeOutputEmitter
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.tests import make

__all__ = ["runtime_settings"]


@pytest.mark.usefixtures("runtime_settings")
class TestJournalCell:
    @pytest.mark.parametrize(
        ("protocol", "actor"),
        [(Protocol.human, "human"), (Protocol.llm, "agent"), (Protocol.automation, "automation")],
    )
    @pytest.mark.parametrize("has_task", [False, True])
    def test_copies_execution_context_without_caches(self, protocol: Protocol, actor: str, has_task: bool) -> None:
        emitter = FakeOutputEmitter()
        context = ExecutionContext(
            current_task_id=make.TASK_ID if has_task else None,
            current_work_unit_id=make.WORK_UNIT_ID,
            current_operation_id=make.PRIMARY_OPERATION_ID,
        )
        with (
            execution_context.scope(context),
            runtime_config.scope(runtime_config.get().replace(protocol=protocol)),
            output.scope(emitter),
        ):
            output.get().journal("event").unwrap()

        assert [cell.model_dump(exclude={"timestamp"}) for cell in emitter.journal_records] == [
            {
                "message": "event",
                "actor_id": actor,
                "current_task_id": context.current_task_id,
                "current_work_unit_id": make.WORK_UNIT_ID,
                "current_operation_id": make.PRIMARY_OPERATION_ID,
            }
        ]

    @pytest.mark.parametrize("actor", [None, "donna"])
    def test_explicit_actor_retains_task_and_execution_context(self, actor: str | None) -> None:
        emitter = FakeOutputEmitter()
        context = ExecutionContext(current_task_id=make.TASK_ID)
        with execution_context.scope(context), output.scope(emitter):
            output.get().journal("event", actor_id=actor).unwrap()

        [record] = emitter.journal_records
        assert record.message == "event"
        assert record.actor_id == actor
        assert record.current_task_id == make.TASK_ID
        assert record.current_work_unit_id is None
        assert record.current_operation_id is None

    def test_emitter_failure_propagates(self, mocker: MockerFixture) -> None:
        failure = EnvironmentError(code="forward_failed", message="Forwarding failed")
        emitter = FakeOutputEmitter()
        emit = mocker.patch.object(emitter, "emit", return_value=Err([failure]))
        with execution_context.scope(ExecutionContext()), output.scope(emitter):
            result = output.get().journal("event", actor_id="donna")

        assert result.unwrap_err() == [failure]
        emit.assert_called_once()
