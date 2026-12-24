import pytest
from pydantic import ValidationError

from donna.presentation.entities import DiagramConfig, DiagramPresentation, OperationDiagramConfig, Shape


class TestShape:
    @pytest.mark.parametrize("alias", ["cylinder", "database", "db"])
    def test_missing__resolves_mermaid_aliases(self, alias: str) -> None:
        assert Shape(alias) == Shape.cyl

    @pytest.mark.parametrize("name", ["Database", "database ", "unknown"])
    def test_missing__requires_an_exact_alias(self, name: str) -> None:
        with pytest.raises(ValueError):
            Shape(name)


class TestDiagramConfig:
    @pytest.mark.parametrize("label", ["Review", ""])
    def test_resolve__preserves_explicit_label_and_note(self, label: str) -> None:
        config = DiagramConfig(label=label, note="Check the draft")

        assert config.resolve("Original title", is_endpoint=False) == DiagramPresentation(
            label=label, shape=Shape.rectangle, note="Check the draft", choices={}
        )

    @pytest.mark.parametrize(("field", "value"), [("shape", "hex"), ("choices", {})])
    def test_model_validate__rejects_operation_settings(self, field: str, value: object) -> None:
        with pytest.raises(ValidationError) as caught:
            DiagramConfig.model_validate({field: value})

        [error] = caught.value.errors()
        assert error["loc"] == (field,)
        assert error["type"] == "extra_forbidden"


class TestOperationDiagramConfig:
    @pytest.mark.parametrize("is_endpoint", [False, True])
    def test_resolve_shape__uses_override(self, is_endpoint: bool) -> None:
        config = OperationDiagramConfig.model_validate({"shape": "hexagon"})

        assert config.resolve_shape(is_endpoint=is_endpoint) == Shape.hexagon

    def test_model_validate__rejects_even_empty_choices(self) -> None:
        with pytest.raises(ValidationError) as caught:
            OperationDiagramConfig.model_validate({"choices": {}})

        [error] = caught.value.errors()
        assert error["loc"] == ("choices",)
        assert error["type"] == "extra_forbidden"
