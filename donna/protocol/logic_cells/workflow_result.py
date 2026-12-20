from typing import Literal

import pydantic
from llm_tool_cli.protocol.logic_cells.base import LogicCell
from llm_tool_cli.protocol.output_cells import AutomationOutputCell, HumanOutputCell, LLMOutputCell
from llm_tool_cli.protocol.output_cells.base import OutputCell

from donna.domain.entities import VariableValue
from donna.domain.ids import VariableName
from donna.protocol.logic_cells.variables import display_value


class WorkflowResultCell(LogicCell):
    """The completed workflow's declared outputs, in contract order."""

    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    outputs: dict[VariableName, VariableValue[object]]

    def _text(self) -> str:
        lines = ["## Workflow result", "", "```text"]
        for name, value in self.outputs.items():
            text = value.type.format_text(value.value)
            lines.append(f"{name} ({value.type.name}) = {display_value(value.type.name, text)}")
        lines.append("```")
        return "\n".join(lines)

    def render_human(self) -> list[OutputCell]:
        return [HumanOutputCell.build_markdown(kind="workflow_result", content=self._text())]

    def render_llm(self) -> list[OutputCell]:
        return [LLMOutputCell.build_markdown(kind="workflow_result", content=self._text())]

    def render_automation(self) -> list[OutputCell]:
        # JSON Lines sorts object keys, so preserve the contract order separately.
        return [
            AutomationOutputCell(
                kind="workflow_result",
                media_type=None,
                content=None,
                meta={"type": "workflow_result"},
                record={
                    "output_order": list(self.outputs),
                    "outputs": {
                        name: {"type": value.type.name, "value": value.type.format_text(value.value)}
                        for name, value in self.outputs.items()
                    },
                },
            )
        ]
