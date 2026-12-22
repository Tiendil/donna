import pytest

from donna.domain.ids import SectionId, VariableName


class TestSectionId:
    @pytest.mark.parametrize("value", ["section", "Review-1.0", "_review_1-v2.0"])
    def test_is_valid__accepts_section_id_syntax(self, value: str) -> None:
        assert SectionId.is_valid(value)

    @pytest.mark.parametrize("value", [".name", "-name", "1-review", "section/id", "section id", "секция"])
    def test_is_valid__rejects_invalid_section_id_syntax(self, value: str) -> None:
        assert not SectionId.is_valid(value)


class TestVariableName:
    def test_parse__preserves_dots_hyphens_and_case(self) -> None:
        assert VariableName.parse("_Review_1-v2.0").unwrap() == "_Review_1-v2.0"

    @pytest.mark.parametrize("value", [".name", "-name", "a=b", "child:name"])
    def test_is_valid__rejects_invalid_variable_name_syntax(self, value: str) -> None:
        assert not VariableName.is_valid(value)
