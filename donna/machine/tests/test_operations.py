import pytest
from pydantic import ValidationError

from donna.domain.ids import VariableName
from donna.machine.operations import OperationConfig


class TestOperationConfig:
    def test_model_validate__defers_workflow_name_resolution(self) -> None:
        config = OperationConfig.model_validate(
            {"id": "done", "kind": "donna.lib.finish", "contract": {"inputs": ["summary"]}}
        )

        assert config.contract.inputs == [VariableName("summary")]
        assert config.vars == {}

    def test_model_validate__reports_each_repeated_input(self) -> None:
        with pytest.raises(ValidationError) as caught:
            OperationConfig.model_validate(
                {"id": "done", "kind": "donna.lib.finish", "contract": {"inputs": ["x", "y", "x", "y"]}}
            )

        assert [error["loc"] for error in caught.value.errors()] == [
            ("contract", "inputs", 2),
            ("contract", "inputs", 3),
        ]
