from typing import ClassVar, Literal

import pydantic
from llm_tool_cli.protocol.logic_cells.base import LogicCell
from llm_tool_cli.protocol.output_cells import AutomationOutputCell, HumanOutputCell, LLMOutputCell
from llm_tool_cli.protocol.output_cells.base import MetaValue, OutputCell

from donna.domain.artifact_ids import ArtifactId


class _DiagramCell(LogicCell):
    kind: ClassVar[str]
    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    source: str

    def _metadata(self) -> dict[str, MetaValue]:
        return {}

    def render_human(self) -> list[OutputCell]:
        return [HumanOutputCell.build(kind=self.kind, media_type="text/plain", content=self.source)]

    def render_llm(self) -> list[OutputCell]:
        return [
            LLMOutputCell.build_markdown(kind=self.kind, content=f"```mermaid\n{self.source}\n```", **self._metadata())
        ]

    def render_automation(self) -> list[OutputCell]:
        return [
            AutomationOutputCell.build(
                type=self.kind, kind=self.kind, media_type="text/plain", content=self.source, **self._metadata()
            )
        ]


class WorkflowDiagramCell(_DiagramCell):
    kind: ClassVar[str] = "workflow_diagram"
    artifact_id: ArtifactId

    def _metadata(self) -> dict[str, MetaValue]:
        return {"artifact_id": self.artifact_id}


class SessionDiagramCell(_DiagramCell):
    kind: ClassVar[str] = "session_diagram"
