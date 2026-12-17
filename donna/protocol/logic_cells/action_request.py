from typing import Literal

import pydantic
from llm_tool_cli.protocol.logic_cells.uniform import UniformCell
from llm_tool_cli.protocol.output_cells.base import OutputCell

from donna.domain.internal_ids import ActionRequestId


class ActionRequestCell(UniformCell):
    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    action_request_id: ActionRequestId | None
    request: str

    def _render(self, cell_type: type[OutputCell]) -> OutputCell:
        return cell_type.build_markdown(
            kind="action_request",
            content=(
                "**This is an action request for the agent. You MUST follow the instructions below.**\n\n"
                f"{self.request}"
            ),
            action_request_id=str(self.action_request_id),
        )
