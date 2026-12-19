import shlex
from pathlib import Path

import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.config.runtime import runtime_config
from llm_tool_cli.config.tests.fixtures import runtime_settings
from llm_tool_cli.core.errors import ContextValueNotSet
from llm_tool_cli.paths import ProjectConfigPath
from llm_tool_cli.protocol import Protocol

from donna.domain.artifact_ids import ArtifactSectionId
from donna.domain.errors import InvalidIdentifierFormat
from donna.machine.tests import make as machine_make
from donna.primitives.directives.goto import GoTo, GoToInvalidArguments
from donna.primitives.tests import make


class TestGoTo:
    def test_render_view__requires_an_active_workspace(self) -> None:
        with pytest.raises(ContextValueNotSet) as caught:
            GoTo(analyze_id="goto").render_view(
                make.template_context(),
                ArtifactSectionId("@/workflows/test.donna.md:next"),
            )
        assert caught.value.details == {"name": "project_config"}

    def test_prepare_arguments__requires_one_argument(self) -> None:
        result = GoTo(analyze_id="goto")._prepare_arguments(
            make.template_context(artifact_id=machine_make.ARTIFACT_ID)
        )

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, GoToInvalidArguments)
        assert error.provided_count == 0

    def test_prepare_arguments__builds_artifact_section_id_in_current_artifact(self) -> None:
        result = GoTo(analyze_id="goto")._prepare_arguments(
            make.template_context(artifact_id=machine_make.ARTIFACT_ID), "next"
        )

        assert result.is_ok()
        assert result.unwrap() == (ArtifactSectionId("@/workflows/test.donna.md:next"),)

    def test_prepare_arguments__rejects_padded_section_id(self) -> None:
        result = GoTo(analyze_id="goto")._prepare_arguments(
            make.template_context(artifact_id=machine_make.ARTIFACT_ID), " next "
        )

        [error] = result.unwrap_err()
        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "SectionId"
        assert error.value == " next "

    @pytest.mark.parametrize(
        "config_path",
        ["/project/donna.toml", "/my project/donna.toml", "/Sam's project/donna.toml"],
    )
    @pytest.mark.parametrize(
        "destination",
        [
            "@/workflows/test.donna.md:next",
            "@/workflows/my test.donna.md:next",
            "@/workflows/Sam's test.donna.md:next",
        ],
    )
    def test_render_view__renders_complete_action_request_command(self, config_path: str, destination: str) -> None:
        with (
            runtime_config.scope(runtime_config.get().replace(protocol=Protocol.llm)),
            project_config.scope(ProjectConfig(config_path=ProjectConfigPath(Path(config_path)))),
        ):
            result = GoTo(analyze_id="goto").render_view(
                make.template_context(),
                ArtifactSectionId(destination),
            )

        assert result.is_ok()
        command = result.unwrap()
        assert isinstance(command, str)
        assert shlex.split(command) == [
            "donna",
            "-p",
            "llm",
            "--config",
            config_path,
            "complete-action-request",
            "<action-request-id>",
            destination,
        ]
        assert "'<action-request-id>'" in command

    def test_render_analyze__renders_section_local_marker(self) -> None:
        result = GoTo(analyze_id="goto").render_analyze(
            make.template_context(),
            ArtifactSectionId("@/workflows/test.donna.md:next"),
        )

        assert result.is_ok()
        assert result.unwrap() == "$$donna goto next donna$$"


__all__ = ["runtime_settings"]

pytestmark = pytest.mark.usefixtures("runtime_settings")
