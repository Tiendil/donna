from pathlib import Path

import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.config.tests.fixtures import runtime_settings
from llm_tool_cli.paths import ProjectConfigPath, ProjectRootPath
from pytest_mock import MockerFixture

from donna.domain.ids import VariableName
from donna.machine.changes import ChangeAddWorkUnit, ChangeSetTaskContext
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.tests import make as machine_make
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.primitives.sections import run_script
from donna.primitives.sections.run_script import (
    RunScript,
    RunScriptConfig,
    RunScriptGotoOnCodeIncludesZero,
    RunScriptInvalidExitCode,
    RunScriptMeta,
    RunScriptMissingGotoOnFailure,
    RunScriptMissingGotoOnSuccess,
    RunScriptMissingScriptBlock,
    _coerce_output,
)
from donna.primitives.tests import make
from donna.workspaces.tests import make as workspace_make


class TestRunScriptMeta:
    def test_select_next_operation__uses_success_transition_for_zero_exit_code(self) -> None:
        meta = RunScriptMeta(
            allowed_transitions={make.section_id("next"), make.section_id("done")},
            goto_on_success=make.section_id("next"),
            goto_on_failure=make.section_id("done"),
        )

        assert meta.select_next_operation(0) == make.section_id("next")

    def test_select_next_operation__uses_exit_code_specific_transition(self) -> None:
        meta = RunScriptMeta(
            allowed_transitions={make.section_id("next"), make.section_id("done")},
            goto_on_success=make.section_id("next"),
            goto_on_failure=make.section_id("done"),
            goto_on_code={"2": make.section_id("other")},
        )

        assert meta.select_next_operation(2) == make.section_id("other")

    def test_select_next_operation__falls_back_to_failure_transition(self) -> None:
        meta = RunScriptMeta(
            allowed_transitions={make.section_id("next"), make.section_id("done")},
            goto_on_success=make.section_id("next"),
            goto_on_failure=make.section_id("done"),
        )

        assert meta.select_next_operation(1) == make.section_id("done")


class TestRunScript:
    @pytest.mark.parametrize("prefix", ["", "\n", "   ", "\n\t "])
    def test_run_script__ignores_only_whitespace_before_the_shebang(self, tmp_path: Path, prefix: str) -> None:
        script = '#!/bin/sh\n\n    cat "$0"  \n\n'

        result = run_script._run_script(prefix + script, timeout=5, project_dir=ProjectRootPath(tmp_path))

        assert result == (script, "", 0)

    def test_markdown_construct_meta__builds_script_meta_and_allowed_transitions(self) -> None:
        source = workspace_make.section_source(
            configs=[
                workspace_make.code_source(
                    "bash",
                    "echo ok",
                    donna=True,
                    script=True,
                )
            ]
        )

        result = RunScript().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=source,
            section_config=RunScriptConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.run_script.RunScript"),
                goto_on_success=make.section_id("next"),
                goto_on_failure=make.section_id("done"),
                goto_on_code={"2": make.section_id("other")},
                save_stdout_to=VariableName("stdout"),
                save_stderr_to=VariableName("stderr"),
                timeout=5,
            ),
            description="run",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, RunScriptMeta)
        assert meta.script == "echo ok"
        assert meta.save_stdout_to == "stdout"
        assert meta.save_stderr_to == "stderr"
        assert meta.select_next_operation(2) == make.section_id("other")
        assert meta.timeout == 5
        assert meta.allowed_transitions == {make.section_id("next"), make.section_id("done"), make.section_id("other")}

    def test_markdown_construct_meta__requires_script_block(self) -> None:
        result = RunScript().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=RunScriptConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.run_script.RunScript"),
            ),
            description="run",
        )

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], RunScriptMissingScriptBlock)

    @pytest.mark.parametrize("invalid", [" 2 ", "2\t", "02", "+2", "2_0", "-0", "not-an-int"])
    def test_validate_section__collects_transition_config_errors(self, invalid: str) -> None:
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    id=make.section_id("start"),
                    kind=make.primitive_kind("donna.primitives.sections.run_script.RunScript"),
                    meta=RunScriptMeta(
                        allowed_transitions={make.section_id("next")},
                        goto_on_code={
                            "2": make.section_id("next"),
                            invalid: make.section_id("other"),
                            "-2": make.section_id("next"),
                            "0": make.section_id("done"),
                        },
                    ),
                )
            ]
        )

        result = RunScript().validate_section(artifact, make.section_id("start"))

        assert result.is_err()
        assert {type(error) for error in result.unwrap_err()} == {
            RunScriptMissingGotoOnSuccess,
            RunScriptMissingGotoOnFailure,
            RunScriptInvalidExitCode,
            RunScriptGotoOnCodeIncludesZero,
        }
        assert [e.exit_code for e in result.unwrap_err() if isinstance(e, RunScriptInvalidExitCode)] == [invalid]

    def test_execute_section__stores_outputs_and_adds_selected_next_work_unit(self, mocker: MockerFixture) -> None:
        machine_context = MachineServices(state=machine_make.mutable_state(tasks=[machine_make.task()]).freeze())
        unit = machine_make.work_unit(operation_id=make.operation_id("start"))
        emitter = machine_context.output
        run = mocker.patch.object(run_script, "_run_script", return_value=("  stdout\n", "\tstderr ", 2))
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    id=make.section_id("start"),
                    kind=make.primitive_kind("donna.primitives.sections.run_script.RunScript"),
                    title="Run checks",
                    meta=RunScriptMeta(
                        allowed_transitions={
                            make.section_id("next"),
                            make.section_id("done"),
                            make.section_id("other"),
                        },
                        script="#!/bin/sh\n  echo ok\n",
                        save_stdout_to=VariableName("stdout_key"),
                        save_stderr_to=VariableName("stderr_key"),
                        goto_on_success=make.section_id("next"),
                        goto_on_failure=make.section_id("done"),
                        goto_on_code={"2": make.section_id("other")},
                    ),
                )
            ]
        )

        with (
            project_config.scope(ProjectConfig(config_path=ProjectConfigPath(Path("/project/donna.toml")))),
            services_scope(machine_context),
            execution_context.scope(
                ExecutionContext(current_work_unit_id=unit.id, current_operation_id=unit.operation_id)
            ),
        ):
            result = RunScript().execute_section(
                machine_make.task(),
                unit,
                artifact,
                make.section_id("start"),
            )

        assert result.is_ok()
        run.assert_called_once_with(script="#!/bin/sh\n  echo ok\n", timeout=60, project_dir=Path("/project"))
        assert [cell.message for cell in emitter.journal_records] == [
            "Run script `Run checks`",
            "Script finished `Run checks`, exit code: 2, has stdout: True, has stderr: True`",
        ]
        changes = result.unwrap()
        for cell in emitter.journal_records:
            assert cell.actor_id == "donna"
            assert cell.current_task_id == machine_make.TASK_ID
            assert cell.current_work_unit_id == machine_make.WORK_UNIT_ID
            assert cell.current_operation_id == make.operation_id("start")
        assert isinstance(changes[0], ChangeSetTaskContext)
        assert changes[0].key == "stdout_key"
        assert changes[0].value == "  stdout\n"
        assert isinstance(changes[1], ChangeSetTaskContext)
        assert changes[1].key == "stderr_key"
        assert changes[1].value == "\tstderr "
        assert isinstance(changes[2], ChangeAddWorkUnit)
        assert changes[2].operation_id == machine_make.ARTIFACT_ID + ":other"


class TestCoerceOutput:
    def test_returns_empty_string_for_missing_output(self) -> None:
        assert _coerce_output(None) == ""

    def test_decodes_bytes_as_utf8_with_replacement(self) -> None:
        assert _coerce_output(b"ok \xff") == "ok \ufffd"

    def test_returns_string_output_unchanged(self) -> None:
        assert _coerce_output("ok") == "ok"


__all__ = ["runtime_settings"]

pytestmark = pytest.mark.usefixtures("runtime_settings")
