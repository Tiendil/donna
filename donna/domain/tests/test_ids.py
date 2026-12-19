import pydantic
import pytest
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import FieldValidationError

from donna.domain import errors
from donna.domain.ids import Identifier, SectionId, VariableName


class _IdentifierEntity(BaseEntity):
    identifier: Identifier


class _SectionEntity(BaseEntity):
    section_id: SectionId


class TestIdentifier:
    @pytest.mark.parametrize("identifier", [Identifier, SectionId, VariableName])
    @pytest.mark.parametrize("value", ["valid_name", "Review-1.0", "_", "_review_1-v2.0"])
    def test_validate__accepts_identifier_syntax(self, identifier: type[Identifier], value: str) -> None:
        assert identifier.validate(value)

    @pytest.mark.parametrize("identifier", [Identifier, SectionId, VariableName])
    @pytest.mark.parametrize("value", ["42", "1-review", ".name", "-name", "éname"])
    def test_validate__rejects_invalid_first_character(self, identifier: type[Identifier], value: str) -> None:
        assert not identifier.validate(value)

    @pytest.mark.parametrize("value", ["", ".-.", " bad", "bad ", "a\tb", "a=b", "a\x00b", "a/b", "aé", None])
    def test_validate__rejects_non_identifier(self, value: object) -> None:
        assert not Identifier.validate(value)

    def test_init__raises_internal_error_for_invalid_value(self) -> None:
        with pytest.raises(errors.InvalidIdentifier):
            Identifier("not valid")

    def test_parse__returns_identifier(self) -> None:
        result = Identifier.parse("valid_name")

        assert result.is_ok()
        assert result.unwrap() == Identifier("valid_name")

    def test_parse__returns_environment_error_for_invalid_format(self) -> None:
        result = Identifier.parse("not valid")

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, errors.InvalidIdentifierFormat)
        assert error.code == "donna.domain.invalid_identifier_format"
        assert error.id_type == "Identifier"
        assert error.value == "not valid"
        guidance = " ".join(error.ways_to_fix).lower()
        assert "ascii" in guidance
        assert "underscore" in guidance

    def test_pydantic_validation__accepts_identifier_value(self) -> None:
        entity = _IdentifierEntity.model_validate({"identifier": "valid_name"})

        assert entity.identifier == Identifier("valid_name")
        assert entity.model_dump_json() == '{"identifier":"valid_name"}'

    def test_pydantic_validation__rejects_invalid_identifier_value(self) -> None:
        with pytest.raises(pydantic.ValidationError):
            _IdentifierEntity.model_validate({"identifier": "not valid"})

        with pytest.raises(pydantic.ValidationError):
            _IdentifierEntity.model_validate({"identifier": 123})


class TestSectionId:
    @pytest.mark.parametrize("value", ["section", "section-1", "section.name", "section_name"])
    def test_validate__accepts_section_id_syntax(self, value: str) -> None:
        assert SectionId.validate(value)

    @pytest.mark.parametrize("value", ["", "---", "...", "section/id", "section id", "секция", None])
    def test_validate__rejects_invalid_section_id_syntax(self, value: object) -> None:
        assert not SectionId.validate(value)

    def test_parse__returns_section_id(self) -> None:
        result = SectionId.parse("section-1")

        assert result.is_ok()
        assert result.unwrap() == SectionId("section-1")

    def test_parse__returns_environment_error_for_invalid_format(self) -> None:
        result = SectionId.parse("---")

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, errors.InvalidIdentifierFormat)
        assert error.code == "donna.domain.invalid_identifier_format"
        assert error.id_type == "SectionId"
        assert error.value == "---"

    def test_pydantic_validation__accepts_section_id_value(self) -> None:
        entity = _SectionEntity.model_validate({"section_id": "section-1"})

        assert entity.section_id == SectionId("section-1")
        assert entity.model_dump_json() == '{"section_id":"section-1"}'

    def test_pydantic_validation__restores_identifier_type_from_json(self) -> None:
        restored = _SectionEntity.model_validate_json('{"section_id":"section-1"}')

        assert isinstance(restored.section_id, SectionId)
        assert restored.section_id == "section-1"

    def test_pydantic_validation__rejects_invalid_identifier_from_json(self) -> None:
        with pytest.raises(pydantic.ValidationError):
            _SectionEntity.model_validate_json('{"section_id":" section-1 "}')

    def test_pydantic_validation__preserves_section_id_diagnostic(self) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            _SectionEntity.model_validate({"section_id": "---"})

        [detail] = caught.value.errors()
        failure = detail["ctx"]["error"]
        assert isinstance(failure, FieldValidationError)
        error = failure.diagnostic
        assert isinstance(error, errors.InvalidIdentifierFormat)
        assert error.id_type == "SectionId"
        assert error.value == "---"

    def test_pydantic_validation__rejects_non_string_section_id(self) -> None:
        with pytest.raises(pydantic.ValidationError):
            _SectionEntity.model_validate({"section_id": 123})
