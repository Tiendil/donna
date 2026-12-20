from datetime import UTC, datetime
from decimal import Decimal

import pydantic
import pytest
from llm_tool_cli.protocol import Protocol
from llm_tool_cli.protocol.output_cells import AutomationOutputCell

from donna.domain.entities import VariableValue
from donna.domain.ids import VariableName
from donna.domain.variable_types import DateTimeType, DecimalType
from donna.machine.tests import make
from donna.protocol import WorkflowResultCell
from donna.protocol.logic_cells.tests.helpers import project


class TestWorkflowResultCell:
    @pytest.fixture
    def cell(self) -> WorkflowResultCell:
        return WorkflowResultCell(
            outputs={
                VariableName("z"): make.variable('  "ok"\r\n'),
                VariableName("x"): VariableValue.from_builtin(DecimalType, Decimal("12.3400")),
                VariableName("y"): VariableValue.from_builtin(DateTimeType, datetime.fromtimestamp(0, UTC)),
            }
        )

    def test_model_validate__rejects_journal_delivery(self, cell: WorkflowResultCell) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            WorkflowResultCell.model_validate({**cell.model_dump(), "is_journal": True})

        assert [error["loc"] for error in caught.value.errors()] == [("is_journal",)]

    @pytest.mark.parametrize("protocol", [Protocol.human, Protocol.llm])
    def test_render__shows_each_name_type_and_text_value_in_order(
        self, cell: WorkflowResultCell, protocol: Protocol
    ) -> None:
        output = project(cell, protocol)

        assert output.kind == "workflow_result"
        assert isinstance(output.content, str)
        first = output.content.index(r'z (string) = "  \"ok\"\r\n"')
        second = output.content.index("x (decimal) = 12.3400")
        third = output.content.index("y (datetime) = 1970-01-01T00:00:00+00:00")
        assert first < second < third

    def test_render__automation_preserves_order_and_unescaped_values(self, cell: WorkflowResultCell) -> None:
        output = project(cell, Protocol.automation)

        assert isinstance(output, AutomationOutputCell)
        assert output.kind == "workflow_result"
        assert output.meta == {"type": "workflow_result"}
        assert output.media_type is None
        assert output.content is None
        assert output.record == {
            "output_order": ["z", "x", "y"],
            "outputs": {
                "z": {"type": "string", "value": '  "ok"\r\n'},
                "x": {"type": "decimal", "value": "12.3400"},
                "y": {"type": "datetime", "value": "1970-01-01T00:00:00+00:00"},
            },
        }
