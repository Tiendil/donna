import pydantic
import pytest
from llm_tool_cli.protocol import Protocol

from donna.protocol import SessionStateCell
from donna.protocol.logic_cells.tests.helpers import project


class TestSessionStateCell:
    def test_model_validate__rejects_journal_delivery(self) -> None:
        with pytest.raises(pydantic.ValidationError, match="is_journal"):
            SessionStateCell.model_validate(
                {
                    "started": True,
                    "tasks": 2,
                    "queued_work_units": 3,
                    "can_continue": True,
                    "pending_action_requests": 1,
                    "is_journal": True,
                }
            )

    @pytest.mark.parametrize("protocol", list(Protocol))
    @pytest.mark.parametrize(
        ("counts", "runnable", "message"),
        [
            ((False, 0, 0, 0), False, "new session"),
            ((False, 1, 1, 1), True, "new session"),
            ((True, 0, 1, 1), False, "IDLE"),
            ((True, 1, 1, 1), True, "PENDING WORK UNITS"),
            ((True, 1, 0, 1), False, "AWAITING YOUR ACTION"),
            ((True, 2, 1, 1), False, "AWAITING YOUR ACTION"),
            ((True, 1, 0, 0), False, "unfinished TASKS"),
        ],
    )
    def test_render__selects_status_and_preserves_counts(
        self, protocol: Protocol, counts: tuple[bool, int, int, int], runnable: bool, message: str
    ) -> None:
        started, tasks, units, requests = counts
        cell = SessionStateCell(
            started=started,
            tasks=tasks,
            queued_work_units=units,
            pending_action_requests=requests,
            can_continue=runnable,
        )

        output = project(cell, protocol)

        assert output.kind == "session_state_status"
        assert output.media_type == "text/markdown"
        assert output.content is not None
        assert output.content == output.content.strip()
        assert message in output.content
        if started and tasks and units and not runnable:
            assert "wait" in output.content.lower()
        assert output.meta == {
            "tasks": tasks,
            "queued_work_units": units,
            "pending_action_requests": requests,
            "can_continue": runnable,
        }
