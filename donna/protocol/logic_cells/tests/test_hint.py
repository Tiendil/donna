import pytest
from llm_tool_cli.protocol import Protocol
from pydantic import ValidationError

from donna.domain.ids import SectionId
from donna.domain.internal_ids import ActionRequestId
from donna.machine.tests import make
from donna.protocol import HintCell
from donna.protocol.logic_cells.tests.helpers import project


class TestHintCell:
    @pytest.fixture
    def hint(self) -> HintCell:
        return HintCell(
            artifact_id=make.ARTIFACT_ID,
            hint_id=SectionId("scope"),
            action_request_ids=(make.ACTION_REQUEST_ID,),
            title="Review scope",
            content="  Only check the draft.\n",
        )

    def test_model_validate__requires_at_least_one_request(self, hint: HintCell) -> None:
        with pytest.raises(ValidationError) as caught:
            HintCell.model_validate({**hint.model_dump(), "action_request_ids": ()})

        [error] = caught.value.errors()
        assert error["loc"] == ("action_request_ids",)

    def test_aggregation_key__matches_only_the_same_hint_and_rendering(self, hint: HintCell) -> None:
        key = hint.aggregation_key()

        assert key is not None
        assert key == hint.replace(action_request_ids=(ActionRequestId("AR-4-e"),)).aggregation_key()
        assert key != hint.replace(artifact_id=make.CHILD_ID).aggregation_key()
        assert key != hint.replace(hint_id=SectionId("other")).aggregation_key()
        assert key != hint.replace(title=hint.title.upper()).aggregation_key()
        assert key != hint.replace(content=hint.content.strip()).aggregation_key()

    def test_merge__keeps_distinct_requests_in_first_seen_order(self, hint: HintCell) -> None:
        first, second, third = ActionRequestId("AR-4-e"), make.ACTION_REQUEST_ID, ActionRequestId("AR-5-f")
        left = hint.replace(action_request_ids=(first, second))
        right = hint.replace(action_request_ids=(second, third, first))

        merged = left.merge(right).unwrap()

        assert merged == hint.replace(action_request_ids=(first, second, third))
        assert left.action_request_ids == (first, second)
        assert right.action_request_ids == (second, third, first)

    @pytest.mark.parametrize("protocol", list(Protocol))
    @pytest.mark.parametrize(
        ("ids", "content"),
        [((make.ACTION_REQUEST_ID,), ""), ((make.ACTION_REQUEST_ID, ActionRequestId("AR-4-e")), "  Check this.\n")],
    )
    def test_render__preserves_content_and_all_request_ids(
        self, hint: HintCell, protocol: Protocol, ids: tuple[ActionRequestId, ...], content: str
    ) -> None:
        output = project(hint.replace(action_request_ids=ids, content=content), protocol)

        assert output.kind == "hint"
        assert output.media_type == "text/markdown"
        assert output.content == content
        assert output.meta == {
            "type": "hint",
            "action_request_ids": [str(request_id) for request_id in ids],
            "hint_id": "scope",
            "title": "Review scope",
        }
