import json

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableText


class TestVariableTypeName:
    def test_pydantic_validation__preserves_custom_name_in_diagnostic(self) -> None:
        error = InvalidVariableText.model_validate({"variable_type": "priority", "expected": "an issue priority"})

        assert isinstance(error.variable_type, VariableTypeName)
        payload = error.model_dump_json()
        assert json.loads(payload)["variable_type"] == "priority"

        restored = InvalidVariableText.model_validate_json(payload)
        assert isinstance(restored.variable_type, VariableTypeName)
        assert restored.variable_type == VariableTypeName("priority")
