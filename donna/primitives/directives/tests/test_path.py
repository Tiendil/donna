import pathlib

import pytest
from llm_tool_cli.config.tests.fixtures import project_settings
from llm_tool_cli.paths.errors import InvalidProjectPath
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import ArtifactId
from donna.machine.templates import DirectiveAnalysis, RenderMode
from donna.machine.tests import make
from donna.primitives.directives.path import (
    Path,
    PathInvalidArguments,
    PathInvalidKeywordArguments,
    PathInvalidMode,
    PathRenderMode,
)


class TestPath:
    @pytest.mark.parametrize("mode", [PathRenderMode.project, PathRenderMode.absolute])
    @pytest.mark.parametrize("value", ["@/", ".."])
    def test_render_view__renders_project_root(self, tmp_path: pathlib.Path, mode: PathRenderMode, value: str) -> None:
        result = Path().render_view(make.directive_context(), value, mode)

        assert result.unwrap() == ("@/" if mode == PathRenderMode.project else str(tmp_path))

    @pytest.mark.parametrize("mode", [PathRenderMode.project, PathRenderMode.absolute])
    @pytest.mark.parametrize("value", ["link/file", "link/../file"])
    def test_render_view__rejects_artifact_relative_internal_link(
        self, mocker: MockerFixture, tmp_path: pathlib.Path, mode: PathRenderMode, value: str
    ) -> None:
        (tmp_path / "workflows").mkdir()
        (tmp_path / "workflows/link").symlink_to(tmp_path)

        result = Path().render_view(make.directive_context(), value, mode)

        assert result.unwrap_err() == [InvalidProjectPath(path=str(tmp_path / "workflows" / value))]

    def test_prepare_arguments__defaults_to_project_mode(self) -> None:
        result = Path()._prepare_arguments(make.directive_context(), "../specs/design.md")

        assert result.is_ok()
        assert result.unwrap() == ("../specs/design.md", PathRenderMode.project)

    def test_prepare_arguments__accepts_absolute_mode(self) -> None:
        result = Path()._prepare_arguments(
            make.directive_context(),
            "@/README.md",
            mode="absolute",
        )

        assert result.is_ok()
        assert result.unwrap()[1] == PathRenderMode.absolute

    def test_prepare_arguments__requires_one_path_argument(self) -> None:
        result = Path()._prepare_arguments(make.directive_context())

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, PathInvalidArguments)
        assert error.provided_count == 0

    def test_prepare_arguments__rejects_unknown_keyword_arguments(self) -> None:
        result = Path()._prepare_arguments(
            make.directive_context(),
            "@/README.md",
            unknown=True,
        )

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, PathInvalidKeywordArguments)
        assert error.keywords == ["unknown"]

    def test_prepare_arguments__rejects_invalid_mode(self) -> None:
        result = Path()._prepare_arguments(
            make.directive_context(),
            "@/README.md",
            mode="host",
        )

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, PathInvalidMode)
        assert error.mode == "host"

    def test_render_view__renders_project_root_anchored_path(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:

        result = Path().render_view(
            make.directive_context(artifact_id=ArtifactId("@/workflows/rfc/design.donna.md")),
            "../specs/design.md",
            PathRenderMode.project,
        )

        assert result.is_ok()
        assert result.unwrap() == "@/workflows/specs/design.md"

    def test_render_view__renders_absolute_path(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:

        result = Path().render_view(
            make.directive_context(artifact_id=ArtifactId("@/workflows/rfc/design.donna.md")),
            "@/README.md",
            PathRenderMode.absolute,
        )

        assert result.is_ok()
        assert result.unwrap() == str(tmp_path / "README.md")

    def test_render_view__accepts_absolute_input(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        absolute = tmp_path / "specs" / "design.md"

        result = Path().render_view(
            make.directive_context(artifact_id=ArtifactId("@/workflows/rfc/design.donna.md")),
            str(absolute),
            PathRenderMode.project,
        )

        assert result.is_ok()
        assert result.unwrap() == "@/specs/design.md"

    def test_render_view__absolute_mode_rejects_symlink_escape(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        link = tmp_path / "outside"
        link.symlink_to(tmp_path.parent, target_is_directory=True)

        result = Path().render_view(
            make.directive_context(artifact_id=ArtifactId("@/workflow.donna.md")),
            "@/outside/file.md",
            PathRenderMode.absolute,
        )

        assert result.unwrap_err() == [InvalidProjectPath(path=str(link / "file.md"))]

    def test_render_view__absolute_mode_rejects_symlink_loop(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        link = tmp_path / "loop"
        link.symlink_to(link)

        result = Path().render_view(
            make.directive_context(artifact_id=ArtifactId("@/workflow.donna.md")),
            "@/loop/file.md",
            PathRenderMode.absolute,
        )
        failure = result.unwrap_err()[0]

        assert failure == InvalidProjectPath(path=str(link / "file.md"))

    def test_render_view__rejects_paths_outside_project(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:

        result = Path().render_view(
            make.directive_context(artifact_id=ArtifactId("@/workflow.donna.md")),
            "../../outside.md",
            PathRenderMode.project,
        )

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, InvalidProjectPath)
        assert error.path == str(tmp_path / "../../outside.md")

    def test_apply_directive__propagates_resolution_failures_in_analysis(self) -> None:
        context = make.directive_context(render_mode=RenderMode.analysis)

        assert Path().apply_directive(context, "@/../outside.txt").is_err(InvalidProjectPath)

    def test_render_analyze__records_the_resolved_path(self) -> None:

        result = Path().render_analyze(
            make.directive_context(render_mode=RenderMode.analysis),
            "../specs/design.md",
            PathRenderMode.project,
        )

        assert result.unwrap() == DirectiveAnalysis(resolved_path="@/specs/design.md")


__all__ = ["project_settings"]

pytestmark = pytest.mark.usefixtures("project_settings")
