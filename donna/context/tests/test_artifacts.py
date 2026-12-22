import pathlib

from llm_tool_cli.core.result import Err, Ok
from llm_tool_cli.paths.errors import FilesUnreadable
from pytest_mock import MockerFixture

from donna.context.artifacts import ArtifactsCache
from donna.context.tests import make
from donna.domain.artifact_ids import ArtifactId
from donna.machine import ArtifactRenderContext
from donna.machine.errors import ArtifactSectionNotFound
from donna.machine.templates import RENDER_CONTEXT_VIEW, RenderMode
from donna.machine.tests import make as machine_make
from donna.workspaces import errors as workspace_errors
from donna.workspaces.files import FileFingerprint


def _write_artifact_file(tmp_path: pathlib.Path, name: str, content: str) -> pathlib.Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


class TestArtifactsCache:
    def test_load__caches_view_rendered_artifact_by_render_mode(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        path = _write_artifact_file(tmp_path, "workflow.donna.md", "# Workflow")
        raw_artifact = make.FakeRawArtifact(path, machine_make.artifact())
        mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Ok(raw_artifact))
        mocker.patch(
            "donna.workspaces.artifacts.artifact_fingerprint", return_value=Ok(FileFingerprint.from_path(path))
        )
        cache = ArtifactsCache()

        first_result = cache.load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW)
        second_result = cache.load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW)

        assert first_result.is_ok()
        assert second_result.is_ok()
        assert first_result.unwrap() == second_result.unwrap()
        assert raw_artifact.render_modes == [RenderMode.view]

    def test_load__renders_execute_mode_every_time(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        path = _write_artifact_file(tmp_path, "workflow.donna.md", "# Workflow")
        raw_artifact = make.FakeRawArtifact(path, machine_make.artifact())
        mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Ok(raw_artifact))
        mocker.patch(
            "donna.workspaces.artifacts.artifact_fingerprint", return_value=Ok(FileFingerprint.from_path(path))
        )
        render_context = ArtifactRenderContext(primary_mode=RenderMode.execute)
        cache = ArtifactsCache()

        assert cache.load(machine_make.ARTIFACT_ID, render_context).is_ok()
        assert cache.load(machine_make.ARTIFACT_ID, render_context).is_ok()

        assert raw_artifact.render_modes == [RenderMode.execute, RenderMode.execute]

    def test_load__refreshes_stale_raw_artifact(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        first_path = _write_artifact_file(tmp_path, "first.donna.md", "# First")
        second_path = _write_artifact_file(tmp_path, "second.donna.md", "# Second with changed size")
        first_raw_artifact = make.FakeRawArtifact(first_path, machine_make.artifact())
        second_raw_artifact = make.FakeRawArtifact(second_path, machine_make.artifact())
        mocker.patch(
            "donna.workspaces.artifacts.fetch_raw_artifact",
            side_effect=[Ok(first_raw_artifact), Ok(second_raw_artifact)],
        )
        mocker.patch(
            "donna.workspaces.artifacts.artifact_fingerprint",
            return_value=Ok(FileFingerprint.from_path(second_path)),
        )
        cache = ArtifactsCache()

        assert cache.load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW).is_ok()
        result = cache.load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW)

        assert result.is_ok()
        assert first_raw_artifact.render_modes == [RenderMode.view]
        assert second_raw_artifact.render_modes == [RenderMode.view]

    def test_load__reports_missing_artifact_after_fetch(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        missing_path = tmp_path / "missing.donna.md"
        raw_artifact = make.FakeRawArtifact(missing_path, machine_make.artifact())
        mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Ok(raw_artifact))

        result = ArtifactsCache().load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW)

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, workspace_errors.ArtifactNotFound)
        assert error.artifact_id == machine_make.ARTIFACT_ID

    def test_load_section_for_view__resolves_non_primary_section_from_cached_view(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        primary = machine_make.artifact_section(primary=True)
        section = machine_make.artifact_section(id=machine_make.SECONDARY_SECTION_ID)
        artifact = machine_make.artifact([primary, section])
        path = _write_artifact_file(tmp_path, "workflow.donna.md", "# Workflow")
        raw_artifact = make.FakeRawArtifact(path, artifact)
        fetch = mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Ok(raw_artifact))
        mocker.patch(
            "donna.workspaces.artifacts.artifact_fingerprint", return_value=Ok(FileFingerprint.from_path(path))
        )
        cache = ArtifactsCache()
        assert cache.load_for_view(artifact.id).unwrap() == artifact

        assert cache.load_section_for_view(machine_make.SECONDARY_OPERATION_ID).unwrap() == section
        fetch.assert_called_once_with(artifact.id)
        assert raw_artifact.render_modes == [RenderMode.view]

    def test_load_section_for_view__reports_missing_section(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        path = _write_artifact_file(tmp_path, "workflow.donna.md", "# Workflow")
        raw_artifact = make.FakeRawArtifact(path, machine_make.artifact())
        mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Ok(raw_artifact))

        result = ArtifactsCache().load_section_for_view(machine_make.SECONDARY_OPERATION_ID)

        assert result.unwrap_err() == [
            ArtifactSectionNotFound(artifact_id=machine_make.ARTIFACT_ID, section_id=machine_make.SECONDARY_SECTION_ID)
        ]

    def test_load_section_for_view__propagates_artifact_lookup_failure(self, mocker: MockerFixture) -> None:
        failure = FilesUnreadable(path="/project/workflow.donna.md", reason="cannot read file")
        mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Err([failure]))

        assert ArtifactsCache().load_section_for_view(machine_make.PRIMARY_OPERATION_ID).unwrap_err() == [failure]

    def test_invalidate__removes_cached_rendered_artifact(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        path = _write_artifact_file(tmp_path, "workflow.donna.md", "# Workflow")
        raw_artifact = make.FakeRawArtifact(path, machine_make.artifact())
        mocker.patch("donna.workspaces.artifacts.fetch_raw_artifact", return_value=Ok(raw_artifact))
        mocker.patch(
            "donna.workspaces.artifacts.artifact_fingerprint", return_value=Ok(FileFingerprint.from_path(path))
        )
        cache = ArtifactsCache()
        assert cache.load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW).is_ok()

        cache.invalidate(machine_make.ARTIFACT_ID)
        assert cache.load(machine_make.ARTIFACT_ID, RENDER_CONTEXT_VIEW).is_ok()

        assert raw_artifact.render_modes == [RenderMode.view, RenderMode.view]

    def test_list__returns_loaded_artifacts_in_workspace_order(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        first_id = machine_make.ARTIFACT_ID
        second_id = ArtifactId("@/workflows/other.donna.md")
        first_path = _write_artifact_file(tmp_path, "first.donna.md", "# First")
        second_path = _write_artifact_file(tmp_path, "second.donna.md", "# Second")
        first_artifact = machine_make.artifact()
        second_artifact = machine_make.artifact().replace(id=second_id)
        mocker.patch("donna.workspaces.artifacts.list_artifact_ids", return_value=Ok([first_id, second_id]))
        mocker.patch(
            "donna.workspaces.artifacts.fetch_raw_artifact",
            side_effect=[
                Ok(make.FakeRawArtifact(first_path, first_artifact)),
                Ok(make.FakeRawArtifact(second_path, second_artifact)),
            ],
        )

        result = ArtifactsCache().list(RENDER_CONTEXT_VIEW)

        assert result.is_ok()
        assert result.unwrap() == [first_artifact, second_artifact]

    def test_list__collects_artifact_loading_errors(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        missing_id = ArtifactId("@/workflows/missing.donna.md")
        path = _write_artifact_file(tmp_path, "workflow.donna.md", "# Workflow")
        mocker.patch(
            "donna.workspaces.artifacts.list_artifact_ids", return_value=Ok([machine_make.ARTIFACT_ID, missing_id])
        )
        mocker.patch(
            "donna.workspaces.artifacts.fetch_raw_artifact",
            side_effect=[
                Ok(make.FakeRawArtifact(path, machine_make.artifact())),
                Ok(make.FakeRawArtifact(tmp_path / "missing.donna.md", machine_make.artifact())),
            ],
        )

        result = ArtifactsCache().list(RENDER_CONTEXT_VIEW)

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, workspace_errors.ArtifactNotFound)
        assert error.artifact_id == missing_id

    def test_list__propagates_discovery_failure(self, mocker: MockerFixture) -> None:
        failure = FilesUnreadable(path="/project", reason="cannot list directory")
        mocker.patch("donna.workspaces.artifacts.list_artifact_ids", return_value=Err([failure]))

        assert ArtifactsCache().list(RENDER_CONTEXT_VIEW).unwrap_err() == [failure]
