from typing import Literal, Self

import pydantic
from llm_tool_cli.core.result import Ok, Result
from llm_tool_cli.protocol.entities import AggregationKey
from llm_tool_cli.protocol.logic_cells.uniform import UniformCell
from llm_tool_cli.protocol.output_cells.base import OutputCell

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.domain.internal_ids import ActionRequestId


class HintCell(UniformCell):
    """Live guidance shared by the requests that render the same hint."""

    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    artifact_id: ArtifactId
    hint_id: SectionId
    action_request_ids: tuple[ActionRequestId, ...] = pydantic.Field(min_length=1)
    title: str
    content: str

    def aggregation_key(self) -> AggregationKey:
        return AggregationKey((self.artifact_id, self.hint_id, self.title, self.content))

    def merge(self, other: Self) -> Result[Self]:
        request_ids = tuple(dict.fromkeys(self.action_request_ids + other.action_request_ids))
        return Ok(self.replace(action_request_ids=request_ids))

    def _render(self, cell_type: type[OutputCell]) -> OutputCell:
        return cell_type.build_markdown(
            kind="hint",
            type="hint",
            action_request_ids=list(self.action_request_ids),
            hint_id=self.hint_id,
            title=self.title,
            content=self.content,
        )
