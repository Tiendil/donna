from collections.abc import Iterator
from pathlib import Path

import pytest
from llm_tool_cli.config.project import project_config
from llm_tool_cli.config.tests.fixtures import project_settings
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err, Ok
from pytest_mock import MockerFixture

from donna.context.tests.helpers import FakeOutputEmitter
from donna.domain.ids import VariableName
from donna.domain.variable_types import DateTimeType, StringType
from donna.machine import errors as machine_errors
from donna.machine.artifacts import VariableConfig
from donna.machine.operations import WorkflowMeta
from donna.machine.templates import RenderMode
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.protocol import InputDescription, RenderedArtifactCell, VariableDescription, WorkflowDescriptionCell
from donna.runtime import artifacts
from donna.workspaces import errors
from donna.workspaces.tests.fixtures import default_workspace_config
from donna.workspaces.tests.make import ARTIFACT_ID

__all__ = ["default_workspace_config", "project_settings"]


@pytest.mark.usefixtures("project_settings")
class TestDescribe:
    def test_projects_the_selected_workflow_contract_in_view_mode(self) -> None:
        when = VariableName("when")
        name = VariableName("name")
        meta = WorkflowMeta(
            vars={
                name: VariableConfig.model_validate({"type": "string", "description": "Name to check."}),
                when: VariableConfig.model_validate({"type": "datetime", "default": "2026-01-02T03:04Z"}),
            },
            inputs=[when, name],
            outputs=[name, when],
        )
        section = make.artifact_section(primary=True, meta=meta)
        services = MachineServices(artifact=make.artifact([section]))

        with services_scope(services):
            result = artifacts.describe(make.ARTIFACT_ID)

        assert result.unwrap() is None
        assert services.artifacts.viewed == [make.ARTIFACT_ID]
        assert not services.artifacts.executed
        assert services.output.cells == [
            WorkflowDescriptionCell(
                artifact_id=make.ARTIFACT_ID,
                artifact_kind=make.PRIMITIVE_PATH,
                artifact_title=section.title,
                config_path=project_config.get().config_path,
                description=section.description,
                inputs=[
                    InputDescription(
                        name=when, type=DateTimeType.name, description=None, default="2026-01-02T03:04:00+00:00"
                    ),
                    InputDescription(name=name, type=StringType.name, description="Name to check.", default=None),
                ],
                outputs=[
                    VariableDescription(name=name, type=StringType.name, description="Name to check."),
                    VariableDescription(name=when, type=DateTimeType.name, description=None),
                ],
            )
        ]

    def test_propagates_load_errors_without_output(self) -> None:
        failure = errors.ArtifactNotFound(artifact_id=make.ARTIFACT_ID)
        services = MachineServices(artifact_error=[failure])

        with services_scope(services):
            result = artifacts.describe(make.ARTIFACT_ID)

        assert result.unwrap_err() == [failure]
        assert not services.output.cells

    @pytest.mark.parametrize("with_primary", [False, True])
    def test_rejects_artifacts_without_a_workflow_header(self, with_primary: bool) -> None:
        artifact = make.artifact([make.artifact_section(primary=with_primary)])
        services = MachineServices(artifact=artifact)

        with services_scope(services):
            result = artifacts.describe(artifact.id)

        if with_primary:
            assert result.unwrap_err() == [
                machine_errors.WorkflowSectionNotWorkflow(artifact_id=artifact.id, section_id=make.PRIMARY_SECTION_ID)
            ]
        else:
            assert result.unwrap_err() == [machine_errors.ArtifactPrimarySectionMissing(artifact_id=artifact.id)]
        assert not services.output.cells

    @pytest.mark.parametrize("fail_journal", [True, False], ids=["journal", "description"])
    def test_propagates_output_failure(self, mocker: MockerFixture, fail_journal: bool) -> None:
        section = make.artifact_section(primary=True, meta=WorkflowMeta())
        services = MachineServices(artifact=make.artifact([section]))
        failure = EnvironmentError(code="output_failed", message="Output failed")
        outcomes = [Err([failure])] if fail_journal else [Ok(None), Err([failure])]
        mocker.patch.object(services.output, "emit", side_effect=outcomes)

        with services_scope(services):
            result = artifacts.describe(make.ARTIFACT_ID)

        assert result.unwrap_err() == [failure]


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
