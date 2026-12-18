from collections.abc import Iterator
from pathlib import Path

import pytest
from llm_tool_cli.config.tests.fixtures import project_settings
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err, Ok
from pytest_mock import MockerFixture

from donna.context.tests.helpers import FakeOutputEmitter
from donna.machine.templates import RenderMode
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.protocol import RenderedArtifactCell
from donna.runtime import artifacts
from donna.workspaces import errors
from donna.workspaces.tests.fixtures import default_workspace_config
from donna.workspaces.tests.make import ARTIFACT_ID

__all__ = ["default_workspace_config", "project_settings"]


@pytest.mark.usefixtures("project_settings", "default_workspace_config")
class TestRender:
    @pytest.fixture
    def emitter(self) -> Iterator[FakeOutputEmitter]:
        services = MachineServices()
        with services_scope(services):
            yield services.output

    @pytest.fixture
    def artifact_path(self, tmp_path: Path) -> Path:
        path = tmp_path / ARTIFACT_ID.removeprefix("@/")
        path.parent.mkdir()
        return path

    @pytest.mark.parametrize("mode", list(RenderMode))
    def test_renders_raw_template_in_selected_mode(
        self, artifact_path: Path, emitter: FakeOutputEmitter, mode: RenderMode
    ) -> None:
        artifact_path.write_text("  café {{ render_mode }}\n{{ artifact_id }}  ", encoding="utf-8")

        result = artifacts.render(ARTIFACT_ID, mode)

        assert result.unwrap() is None
        assert emitter.cells == [
            RenderedArtifactCell(artifact_id=ARTIFACT_ID, content=f"  café {mode.value}\n{ARTIFACT_ID}  ")
        ]

    def test_reports_missing_artifact_without_output(self, emitter: FakeOutputEmitter) -> None:
        result = artifacts.render(ARTIFACT_ID, RenderMode.view)

        assert result.unwrap_err() == [errors.ArtifactNotFound(artifact_id=ARTIFACT_ID)]
        assert not emitter.cells

    def test_reports_template_failure_without_output(self, artifact_path: Path, emitter: FakeOutputEmitter) -> None:
        artifact_path.write_text('{% include "missing.md" %}', encoding="utf-8")

        result = artifacts.render(ARTIFACT_ID, RenderMode.view)

        assert result.unwrap_err() == [errors.TemplateNotFound(artifact_id=ARTIFACT_ID, template="missing.md")]
        assert not emitter.cells

    @pytest.mark.parametrize("fail_journal", [True, False], ids=["journal", "rendered-cell"])
    def test_propagates_output_failure(
        self, artifact_path: Path, emitter: FakeOutputEmitter, mocker: MockerFixture, fail_journal: bool
    ) -> None:
        artifact_path.write_text("Content", encoding="utf-8")
        failure = EnvironmentError(code="output_failed", message="Output failed")
        outcomes = [Err([failure])] if fail_journal else [Ok(None), Err([failure])]
        mocker.patch.object(emitter, "emit", side_effect=outcomes)

        result = artifacts.render(ARTIFACT_ID, RenderMode.view)

        assert result.unwrap_err() == [failure]
