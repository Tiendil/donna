import pathlib

import pytest
from llm_tool_cli.cli.errors import InvalidArguments
from llm_tool_cli.paths import PathInput

from donna.cli.types import _parse_input_path, parse_artifact_section_id_argument, parse_variable_assignments
from donna.domain.ids import VariableName


class TestParseVariableAssignments:
    def test_no_assignments(self) -> None:
        assert parse_variable_assignments([]).unwrap() == {}

    def test_preserves_case_empty_values_whitespace_and_additional_equals(self) -> None:
        assignments = parse_variable_assignments(["x= a=b ", "X=", "y.z-1=0"]).unwrap()

        assert assignments == {VariableName("x"): " a=b ", VariableName("X"): "", VariableName("y.z-1"): "0"}
        assert all(isinstance(name, VariableName) for name in assignments)

    @pytest.mark.parametrize("values", [["x"], ["=y"], [" x=y"], ["x =y"], ["x=1", "x=1"], ["x=1", "x=2"]])
    def test_rejects_malformed_or_repeated_assignments(self, values: list[str]) -> None:
        [error] = parse_variable_assignments(values).unwrap_err()

        assert isinstance(error, InvalidArguments)
        assert "--var" in error.reason


class TestParseArtifactSectionIdArgument:
    @pytest.mark.parametrize(
        ("cwd", "value"),
        [
            ("workflows", "@/workflows/release:daily.donna.md:publish"),
            (".", "workflows/release:daily.donna.md:publish"),
            ("workflows", "release:daily.donna.md:publish"),
            ("workflows", "{root}/workflows/release:daily.donna.md:publish"),
        ],
    )
    def test_normalizes_path_and_preserves_section_id(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, cwd: str, value: str
    ) -> None:
        (tmp_path / "workflows").mkdir()
        monkeypatch.chdir(tmp_path / cwd)

        result = parse_artifact_section_id_argument(value.format(root=tmp_path), PathInput(tmp_path))

        assert result.is_ok()
        assert result.unwrap() == "@/workflows/release:daily.donna.md:publish"


class TestParseInputPath:
    def test_only_a_literal_dash_selects_stdin(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        path = tmp_path / " - "
        path.write_text("input", encoding="utf-8")

        assert _parse_input_path("-") == pathlib.Path("-")
        assert _parse_input_path(" - ") == path
