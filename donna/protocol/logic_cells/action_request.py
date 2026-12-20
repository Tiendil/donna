import shlex
from typing import Literal

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.paths import ProjectConfigPath
from llm_tool_cli.protocol import Protocol
from llm_tool_cli.protocol.logic_cells.base import LogicCell
from llm_tool_cli.protocol.output_cells import AutomationOutputCell, HumanOutputCell, LLMOutputCell
from llm_tool_cli.protocol.output_cells.base import OutputCell

from donna.domain.artifact_ids import ArtifactSectionId, split_artifact_section_id
from donna.domain.internal_ids import ActionRequestId
from donna.protocol.logic_cells.variables import InputDescription, input_instructions, render_command


class ActionInput(InputDescription):
    """Omission keeps the current workflow value or selects the local default."""

    is_local: bool = pydantic.Field(exclude=True)

    @property
    def _value_label(self) -> str:
        return "default" if self.is_local else "current"


class ActionTransition(BaseEntity):
    """One allowed destination and its inputs in contract order."""

    next_operation: ArtifactSectionId
    inputs: list[ActionInput]

    def render_command(self, prefix: str) -> str:
        parts = split_artifact_section_id(self.next_operation)
        assert parts is not None
        command = f"{prefix} {shlex.quote(self.next_operation)}"
        return f"### {parts.section_id}\n\n{render_command(command, self.inputs)}"


class ActionRequestCell(LogicCell):
    """Project a saved request using the current configuration and the issuing task's choices."""

    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    action_request_id: ActionRequestId
    request: str
    config_path: ProjectConfigPath
    transitions: list[ActionTransition]

    def _instructions(self) -> str:
        return (
            "**This is an action request for the agent. You MUST follow the instructions below.**\n\n" + self.request
        )

    def _text(self, protocol: Protocol) -> str:
        prefix = shlex.join(
            [
                "donna",
                "-p",
                protocol.value,
                "--config",
                str(self.config_path),
                "complete-action-request",
                self.action_request_id,
            ]
        )
        commands = "\n\n".join(transition.render_command(prefix) for transition in self.transitions)
        inputs = [item for transition in self.transitions for item in transition.inputs]
        guide = ["Execute exactly one command below.", *input_instructions(inputs)]
        return "\n\n".join(
            [
                self._instructions().rstrip("\n"),
                "## Complete the action request",
                "\n".join(guide),
                f"```text\n{commands}\n```",
            ]
        )

    def render_human(self) -> list[OutputCell]:
        return [
            HumanOutputCell.build_markdown(
                kind="action_request", content=self._text(Protocol.human), action_request_id=self.action_request_id
            )
        ]

    def render_llm(self) -> list[OutputCell]:
        return [
            LLMOutputCell.build_markdown(
                kind="action_request", content=self._text(Protocol.llm), action_request_id=self.action_request_id
            )
        ]

    def render_automation(self) -> list[OutputCell]:
        return [
            AutomationOutputCell(
                kind="action_request",
                media_type="text/markdown",
                content=self._instructions(),
                meta={"action_request_id": self.action_request_id},
                record={"transitions": [item.model_dump(mode="json", exclude_none=True) for item in self.transitions]},
            )
        ]
