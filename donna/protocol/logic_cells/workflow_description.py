import shlex
from typing import Literal

import pydantic
from llm_tool_cli.paths import ProjectConfigPath
from llm_tool_cli.protocol import Protocol
from llm_tool_cli.protocol.logic_cells.base import LogicCell
from llm_tool_cli.protocol.output_cells import AutomationOutputCell, HumanOutputCell, LLMOutputCell
from llm_tool_cli.protocol.output_cells.base import MetaValue, OutputCell

from donna.domain.artifact_ids import ArtifactId
from donna.domain.python_path import PythonPath
from donna.protocol.logic_cells.variables import (
    InputDescription,
    VariableDescription,
    input_instructions,
    render_command,
)


class WorkflowDescriptionCell(LogicCell):
    """A workflow summary and the variables exposed to its caller, in contract order."""

    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    artifact_id: ArtifactId
    artifact_kind: PythonPath
    artifact_title: str
    description: str
    config_path: ProjectConfigPath
    inputs: list[InputDescription]
    outputs: list[VariableDescription]

    def _metadata(self) -> dict[str, MetaValue]:
        return {
            "artifact_id": self.artifact_id,
            "artifact_kind": str(self.artifact_kind),
            "artifact_title": self.artifact_title,
        }

    def _text(self, protocol: Protocol) -> str:
        command = shlex.join(
            ["donna", "-p", protocol.value, "--config", str(self.config_path), "run", self.artifact_id]
        )
        lines = [render_command(command, self.inputs)]
        if self.outputs:
            lines.extend(["", "# Outputs"])
            width = max(len(item.name) for item in self.outputs)
            for item in self.outputs:
                lines.append(f"#   {item.name:<{width}}  {item.placeholder}{item.description_comment()}")

        parts = [self.description.rstrip("\n"), "## Run command", "\n".join(input_instructions(self.inputs))]
        block = "\n".join(lines)
        parts.append(f"```text\n{block}\n```")
        return "\n\n".join(part for part in parts if part)

    def render_human(self) -> list[OutputCell]:
        return [
            HumanOutputCell.build_markdown(
                kind="workflow_description", content=self._text(Protocol.human), **self._metadata()
            )
        ]

    def render_llm(self) -> list[OutputCell]:
        return [
            LLMOutputCell.build_markdown(
                kind="workflow_description", content=self._text(Protocol.llm), **self._metadata()
            )
        ]

    def render_automation(self) -> list[OutputCell]:
        return [
            AutomationOutputCell(
                kind="workflow_description",
                media_type="text/markdown",
                content=self.description,
                meta=self._metadata(),
                record=self.model_dump(mode="json", include={"inputs", "outputs"}, exclude_none=True),
            )
        ]
