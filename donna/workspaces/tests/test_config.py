import pathlib

import pydantic
import pytest
from llm_tool_cli.output.journal import JournalConfig

from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.python_path import PythonPath
from donna.workspaces import config as workspace_config
from donna.workspaces.config import Config, DefaultsConfig


class TestDefaultsConfig:
    def test_defaults__match_configuration_spec(self) -> None:
        defaults = DefaultsConfig()

        assert defaults.tail_section_kind == PythonPath(NormalizedRawIdPath("donna.lib.text"))
        assert defaults.primary_section_kind == PythonPath(NormalizedRawIdPath("donna.lib.workflow"))
        assert defaults.primary_section_id == "primary"

    @pytest.mark.parametrize(
        "data",
        [
            {"tail_section_kind": "not a python path"},
            {"primary_section_kind": "not a python path"},
            {"primary_section_id": "---"},
            {"primary_section_id": "1-review"},
        ],
    )
    def test_validation__rejects_invalid_defaults(self, data: dict[str, str]) -> None:
        with pytest.raises(pydantic.ValidationError):
            DefaultsConfig.model_validate(data)


class TestDefaultWorkflowDirs:
    def test_returns_spec_defaults(self) -> None:
        assert workspace_config._default_workflow_dirs() == [
            pathlib.Path("workflows"),
            pathlib.Path(".session/donna"),
        ]


class TestConfig:
    def test_defaults__match_configuration_spec(self) -> None:
        config = Config(version=2)

        assert config.session_dir == pathlib.Path(".session/donna")
        assert config.workflow_dirs == [pathlib.Path("workflows"), pathlib.Path(".session/donna")]
        assert config.template_dirs == []
        assert config.max_workflow_depth == 32
        assert config.journal == JournalConfig()

    @pytest.mark.parametrize("version", [True, 2.0, "2"])
    def test_validation__rejects_non_integer_versions(self, version: object) -> None:
        with pytest.raises(pydantic.ValidationError):
            Config.model_validate({"version": version})

    def test_validation__accepts_minimum_workflow_depth(self) -> None:
        assert Config.model_validate({"version": 2, "max_workflow_depth": 1}).max_workflow_depth == 1

    @pytest.mark.parametrize("depth", [0, -1, True, 2.0, 1.5, "2"])
    def test_validation__requires_a_positive_integer_for_workflow_depth(self, depth: object) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            Config.model_validate({"version": 2, "max_workflow_depth": depth})

        [error] = caught.value.errors()
        assert error["loc"] == ("max_workflow_depth",)

    @pytest.mark.parametrize("field", ["workflow_dirs", "template_dirs"])
    def test_validate_project_dirs__deduplicates_preserving_order(self, field: str) -> None:
        config = Config.model_validate({"version": 2, field: ["first", "./first", "second"]})

        assert getattr(config, field) == [pathlib.Path("first"), pathlib.Path("second")]

    @pytest.mark.parametrize("field", ["session_dir", "workflow_dirs", "template_dirs"])
    def test_validation__rejects_absolute_project_paths(self, field: str) -> None:
        value = pathlib.Path("/outside")
        data = {field: value if field == "session_dir" else [value]}

        with pytest.raises(pydantic.ValidationError):
            Config.model_validate({"version": 2, **data})

    @pytest.mark.parametrize("field", ["session_dir", "workflow_dirs", "template_dirs"])
    def test_validation__rejects_parent_directory_references(self, field: str) -> None:
        value = pathlib.Path("../outside")
        data = {field: value if field == "session_dir" else [value]}

        with pytest.raises(pydantic.ValidationError):
            Config.model_validate({"version": 2, **data})

    @pytest.mark.parametrize(
        "data",
        [
            {"unknown": True},
            {"defaults": {"unknown": True}},
            {"journal": {"unknown": True}},
        ],
    )
    def test_validation__rejects_unknown_fields(self, data: dict[str, object]) -> None:
        with pytest.raises(pydantic.ValidationError):
            Config.model_validate({"version": 2, **data})

    @pytest.mark.parametrize("field", ["workflow_dirs", "template_dirs"])
    def test_model_dump__serializes_project_dirs_as_project_relative_strings(self, field: str) -> None:
        config = Config.model_validate({"version": 2, field: ["first", "second"]})

        assert config.model_dump(mode="json")[field] == ["./first", "./second"]
