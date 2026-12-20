import json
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
from donna.domain.entities import VariableTypeName
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId
from donna.domain.variable_types import StringType


class ActionInput(BaseEntity):
    """The text used on omission is absent only for a required input."""

    name: VariableName
    type: VariableTypeName
    description: str | None
    default: str | None
    is_local: bool = pydantic.Field(exclude=True)

    @property
    def placeholder(self) -> str:
        return f"<{self.type}>"

    def argument(self) -> str:
        assignment = shlex.quote(f"{self.name}={self.placeholder}")
        argument = f"--var {assignment}"
        return argument if self.default is None else f"[{argument}]"

    def guidance(self) -> str:
        if self.default is None:
            annotation = "[required]"
        else:
            label = "default" if self.is_local else "current"
            value = json.dumps(self.default, ensure_ascii=False) if self.type == StringType.name else self.default
            annotation = f"[{label}: {value}]"

        if self.description:
            return f"{annotation}\n#       {' '.join(self.description.splitlines())}"
        return annotation


class ActionTransition(BaseEntity):
    """One allowed destination and its inputs in contract order."""

    next_operation: ArtifactSectionId
    inputs: list[ActionInput]

    def render_command(self, prefix: str) -> str:
        parts = split_artifact_section_id(self.next_operation)
        assert parts is not None
        command = f"{prefix} {shlex.quote(self.next_operation)}"
        template = " \\\n    ".join([command, *(item.argument() for item in self.inputs)])
        lines = [f"### {parts.section_id}", "", template]
        if self.inputs:
            lines.extend(["", "# Inputs"])
            name_width = max(len(item.name) for item in self.inputs)
            type_width = max(len(item.placeholder) for item in self.inputs)
            for item in self.inputs:
                lines.append(f"#   {item.name:<{name_width}}  {item.placeholder:<{type_width}}  {item.guidance()}")
        return "\n".join(lines)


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
        guide = ["Execute exactly one command below."]
        if any(transition.inputs for transition in self.transitions):
            guide.append("Replace each typed placeholder with a value. Keep each assignment as one shell argument.")
        if any(item.default is not None for transition in self.transitions for item in transition.inputs):
            guide.append(
                "Remove the brackets around optional arguments you supply. "
                "Omit unused arguments and any trailing backslash."
            )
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
