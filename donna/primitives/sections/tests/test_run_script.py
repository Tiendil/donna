import json
import os
import sys
from pathlib import Path

import pydantic
import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.config.tests.fixtures import runtime_settings
from llm_tool_cli.core.result import Result
from llm_tool_cli.paths import ProjectConfigPath, ProjectRootPath
from pytest_mock import MockerFixture

from donna.domain.ids import VariableName
from donna.domain.variable_types import StringType
from donna.machine.artifacts import Artifact, ArtifactSection, VariableConfig
from donna.machine.changes import Change, ChangeAddWorkUnit, ChangeSetTaskVariable
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.errors import InvalidTransitionBinding, UnassignedTransitionSource
from donna.machine.operations import (
    FsmMode,
    OperationMeta,
    Transition,
    WorkflowMeta,
    validate_operation_transitions,
    variable_defaults,
)
from donna.machine.tasks import Task
from donna.machine.tests import make as machine_make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope
from donna.primitives.sections import run_script
from donna.primitives.sections.run_script import (
    RunScript,
    RunScriptConfig,
    RunScriptGotoOnCodeIncludesZero,
    RunScriptInputContainsNul,
    RunScriptInvalidExitCode,
    RunScriptInvalidOutput,
    RunScriptMeta,
    RunScriptMissingGotoOnFailure,
    RunScriptMissingGotoOnSuccess,
    RunScriptMissingScriptBlock,
    RunScriptOutputDecodeFailed,
    RunScriptReservedStreamName,
    RunScriptUnassignedInput,
    RunScriptUndeclaredInput,
    ScriptStream,
)
from donna.primitives.tests import make
from donna.workspaces.tests import make as workspace_make


def script_transition(field: str, destination: str, **bindings: str) -> Transition:
    return Transition(
        destination_id=make.section_id(destination),
        field=field,
        inputs_from={VariableName(name): VariableName(source) for name, source in bindings.items()},
    )


def finish_section(name: str, *inputs: str) -> ArtifactSection:
    return machine_make.artifact_section(
        id=make.section_id(name),
        kind=make.primitive_kind("donna.lib.finish"),
        meta=OperationMeta(
            fsm_mode=FsmMode.final, allowed_transitions=[], inputs=[VariableName(key) for key in inputs]
        ),
    )


def output_artifact(stdout: str, stderr: str) -> Artifact:
    done = make.section_id("done")
    workflow = machine_make.artifact_section(
        primary=True,
        kind=make.primitive_kind("donna.lib.workflow"),
        meta=WorkflowMeta(
            vars={
                VariableName("report"): machine_make.string_config(),
                VariableName("count"): VariableConfig.model_validate({"type": "integer"}),
            }
        ),
    )
    script = machine_make.artifact_section(
        id=make.section_id("start"),
        kind=make.primitive_kind("donna.lib.run_script"),
        meta=RunScriptMeta(
            vars={VariableName("local"): machine_make.string_config()},
            outputs_from={VariableName(stdout): ScriptStream.stdout, VariableName(stderr): ScriptStream.stderr},
            allowed_transitions=[
                script_transition("on_success", "done"),
                script_transition("on_failure", "done"),
            ],
        ),
    )
    finish = machine_make.artifact_section(
        id=done,
        kind=make.primitive_kind("donna.lib.finish"),
        meta=OperationMeta(
            fsm_mode=FsmMode.final,
            vars={VariableName("private"): machine_make.string_config()},
            allowed_transitions=[],
        ),
    )
    return machine_make.artifact([workflow, script, finish])


def input_artifact(**bindings: object) -> Artifact:
    workflow = machine_make.artifact_section(
        primary=True, meta=WorkflowMeta(vars={VariableName("x"): machine_make.string_config()})
    )
    config = RunScriptConfig.model_validate(
        {
            "id": "start",
            "kind": "donna.lib.run_script",
            "on_success": "done()",
            "on_failure": "done()",
            "vars": {"when": {"type": "datetime", "default": 0.5}, "empty": {"type": "string", "default": ""}},
            **bindings,
        }
    )
    script = f"""#!{sys.executable}
import json, os, sys
with open("received", "w") as data:
    json.dump([sys.argv[1:], os.getenv("INHERIT"), os.getenv("LABEL"), os.getenv("EMPTY")], data)
"""
    source = workspace_make.section_source(
        configs=[workspace_make.code_source("python", script, donna=True, script=True)]
    )
    meta = RunScript().markdown_construct_meta(machine_make.ARTIFACT_ID, source, config, "").unwrap()
    start = machine_make.artifact_section(id=config.id, kind=config.kind, meta=meta)
    return machine_make.artifact([workflow, start, finish_section("done")])


def execute_inputs(tmp_path: Path, artifact: Artifact, task: Task) -> Result[list[Change]]:
    meta = artifact.get_section(make.section_id("start")).unwrap().meta
    assert isinstance(meta, RunScriptMeta)
    unit = machine_make.work_unit(operation_id=make.operation_id("start"), variables=variable_defaults(meta.vars))
    with (
        project_config.scope(ProjectConfig(config_path=ProjectConfigPath(tmp_path / "donna.toml"))),
        services_scope(MachineServices()),
    ):
        return RunScript().execute_section(task, unit, artifact, make.section_id("start"))


def execute_transfer(
    tmp_path: Path, task: Task, exit_code: int, *, output: str = "printf report\nprintf diagnostics >&2"
) -> Result[list[Change]]:
    workflow = machine_make.artifact_section(
        primary=True,
        kind=make.primitive_kind("donna.lib.workflow"),
        meta=WorkflowMeta(
            vars={
                VariableName("result"): machine_make.string_config(default="no report"),
                VariableName("pending"): machine_make.string_config(),
            }
        ),
    )
    script = machine_make.artifact_section(
        id=make.section_id("start"),
        kind=make.primitive_kind("donna.lib.run_script"),
        meta=RunScriptMeta(
            script=f"#!/bin/sh\n{output}\nexit {exit_code}\n",
            vars={VariableName("input"): machine_make.string_config()},
            inputs=[VariableName("input")],
            outputs_from={VariableName("result"): ScriptStream.stdout},
            allowed_transitions=[
                script_transition("on_success", "done", result="stderr", message="result", stdout="input"),
                script_transition("on_failure", "done", result="stderr", message="pending", stdout="input"),
                script_transition("on_exit.2", "stop"),
            ],
        ),
    )
    finish = machine_make.artifact_section(
        id=make.section_id("done"),
        kind=make.primitive_kind("donna.lib.finish"),
        meta=OperationMeta(
            fsm_mode=FsmMode.final,
            vars={
                VariableName("message"): machine_make.string_config(default="fallback"),
                VariableName("stdout"): machine_make.string_config(),
            },
            inputs=[VariableName(name) for name in ("result", "message", "stdout")],
            allowed_transitions=[],
        ),
    )
    artifact = machine_make.artifact([workflow, script, finish, finish_section("stop")])
    unit = machine_make.work_unit(operation_id=make.operation_id("start"), variables=machine_make.variables(input=""))
    services = MachineServices(state=machine_make.mutable_state(tasks=[task]).freeze())
    with (
        project_config.scope(ProjectConfig(config_path=ProjectConfigPath(tmp_path / "donna.toml"))),
        services_scope(services),
    ):
        return RunScript().execute_section(task, unit, artifact, script.id)


class TestParseArgument:
    @pytest.mark.parametrize(
        "argument",
        [42, {"-a": "x"}, "bad\0value", "$", "$1", "$bad name", "$ x", "$x ", "$$x", "${x}", "$x -> --label"],
    )
    def test_rejects_malformed_argument_at_its_index(self, argument: object) -> None:
        with pytest.raises(pydantic.ValidationError) as raised:
            RunScriptConfig.model_validate(
                {"id": "start", "kind": "donna.lib.run_script", "arguments": ["--label", argument]}
            )

        assert raised.value.errors()[0]["loc"] == ("arguments", 1)


class TestValidateEnvironmentName:
    @pytest.mark.parametrize("name", ["", "A=B", "A\0B"])
    def test_rejects_invalid_environment_name(self, name: str) -> None:
        with pytest.raises(pydantic.ValidationError) as raised:
            RunScriptConfig.model_validate({"id": "start", "kind": "donna.lib.run_script", "env": {name: "x"}})

        assert raised.value.errors()[0]["loc"][0] == "env"


class TestRunScriptConfig:
    def test_build_transitions__appends_exit_codes_in_declaration_order(self) -> None:
        config = RunScriptConfig.model_validate(
            {
                "id": "run",
                "kind": "donna.lib.run_script",
                "on_success": "done()",
                "on_failure": "retry()",
                "on_exit": {"12": "stop()", "-2": "interrupted()"},
            }
        )

        assert config.build_transitions(machine_make.ARTIFACT_ID).unwrap() == [
            script_transition("on_success", "done"),
            script_transition("on_failure", "retry"),
            script_transition("on_exit.12", "stop"),
            script_transition("on_exit.-2", "interrupted"),
        ]

    @pytest.mark.parametrize("source", ["bad name", "$x"])
    def test_model_validate__requires_bare_variable_names_in_env(self, source: str) -> None:
        with pytest.raises(pydantic.ValidationError) as raised:
            RunScriptConfig.model_validate({"id": "start", "kind": "donna.lib.run_script", "env": {"A": source}})

        assert raised.value.errors()[0]["loc"] == ("env", "A")


class TestRunScriptMeta:
    def test_bind_inputs__preserves_order_and_reuses_sources_across_arguments_and_environment(self) -> None:
        artifact = input_artifact(
            arguments=["$x", "--label", "$empty", "--label", "$x"], env={"LABEL": "x", "COPY": "x"}
        )
        meta = artifact.get_section(make.section_id("start")).unwrap().meta
        assert isinstance(meta, RunScriptMeta)

        arguments, environment = meta.bind_inputs({VariableName("x"): "two words", VariableName("empty"): ""})

        assert arguments == ["two words", "--label", "", "--label", "two words"]
        assert environment == {"LABEL": "two words", "COPY": "two words"}

    def test_input_sources__keeps_locations_for_repeated_sources(self) -> None:
        name = VariableName("x")
        artifact = input_artifact(arguments=["x", "$x", "-x", "$x"], env={"X": "x"})
        meta = artifact.get_section(make.section_id("start")).unwrap().meta
        assert isinstance(meta, RunScriptMeta)

        assert list(meta.input_sources()) == [
            ("arguments[1]", name),
            ("arguments[3]", name),
            ("env.X", name),
        ]

    def test_select_transition__keeps_bindings_for_every_route_to_a_shared_destination(self) -> None:
        artifact = input_artifact(
            on_failure="done(text=stdout)",
            on_exit={"2": "done(text=stderr)"},
        )
        meta = artifact.get_section(make.section_id("start")).unwrap().meta
        assert isinstance(meta, RunScriptMeta)

        assert meta.select_transition(0) == script_transition("on_success", "done")
        assert meta.select_transition(1) == script_transition("on_failure", "done", text="stdout")
        assert meta.select_transition(2) == script_transition("on_exit.2", "done", text="stderr")

    @pytest.mark.parametrize(
        ("exit_code", "field", "target"),
        [(0, "on_success", "next"), (1, "on_failure", "done"), (2, "on_exit.2", "other")],
    )
    def test_select_transition__uses_the_route_for_the_exit_code(
        self, exit_code: int, field: str, target: str
    ) -> None:
        meta = RunScriptMeta(
            allowed_transitions=[
                script_transition("on_success", "next"),
                script_transition("on_failure", "done"),
                script_transition("on_exit.2", "other"),
            ],
        )

        transition = meta.select_transition(exit_code)

        assert transition.field == field
        assert transition.destination_id == make.section_id(target)


class TestScriptInputs:
    def test_uses_current_values_only_for_bound_variables(self) -> None:
        artifact = input_artifact(arguments=["x", "$empty"], env={"LABEL": "empty"})
        section = artifact.get_section(make.section_id("start")).unwrap()

        result = run_script._script_inputs(section, machine_make.variables(empty="replacement", x="unused\0"))

        assert result.unwrap() == (["x", "replacement"], {"LABEL": "replacement"})


class TestRunScript:
    def test_describe_control_flow__preserves_script_conditions_and_bindings(self) -> None:
        long_code = "9" * 4301
        artifact = input_artifact(
            arguments=["--when", "$when"],
            env={"LABEL": "empty"},
            capture={"x": "stdout"},
            on_exit={"-2": "done()", long_code: "done()"},
        )

        flow = RunScript().describe_control_flow(artifact, make.section_id("start")).unwrap()

        assert [(route.transition, route.condition, route.is_failure) for route in flow.routes] == [
            (script_transition("on_success", "done"), "Success", False),
            (script_transition("on_failure", "done"), "Failure", True),
            (script_transition("on_exit.-2", "done"), "Exit -2", True),
            (script_transition(f"on_exit.{long_code}", "done"), f"Exit {long_code}", True),
        ]
        assert flow.inputs_from == {"arguments[1]": "when", "env.LABEL": "empty"}
        assert flow.outputs_from == {"x": "stdout"}

    @pytest.mark.parametrize(
        ("bindings", "field", "name"),
        [
            ({"arguments": ["$x", "--label", "$missing-1.0"]}, "arguments[2]", "missing-1.0"),
            ({"arguments": ["--text", "$stdout"]}, "arguments[1]", "stdout"),
            ({"env": {"LABEL": "stderr"}}, "env.LABEL", "stderr"),
        ],
    )
    def test_validate_section__rejects_sources_unavailable_before_launch(
        self, bindings: dict[str, object], field: str, name: str
    ) -> None:
        artifact = input_artifact(**bindings)

        [error] = RunScript().validate_section(artifact, make.section_id("start")).unwrap_err()

        assert isinstance(error, RunScriptUndeclaredInput)
        assert error.artifact_id == artifact.id
        assert error.section_id == make.section_id("start")
        assert error.field == field
        assert error.variable_name == VariableName(name)

    def test_execute_section__passes_literal_arguments_and_an_isolated_environment(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        mocker.patch.dict(os.environ, {"INHERIT": "unchanged", "LABEL": "parent", "EMPTY": "parent"})
        text = " a b '\" $HOME $(echo value) * \n"
        literals = ["x", " $x ", "x -> --label", "--text=$x", r"\$x", "", "--"]
        task = machine_make.task().replace(variables=machine_make.variables(x=text))
        artifact = input_artifact(
            arguments=["$x", "--label", "$when", *literals, "$empty", "--label", "$x", "-t", "$when"],
            env={"LABEL": "x", "EMPTY": "empty"},
        )

        execute_inputs(tmp_path, artifact, task).unwrap()

        when = "1970-01-01T00:00:00.500000+00:00"
        assert json.loads((tmp_path / "received").read_bytes()) == [
            [text, "--label", when, *literals, "", "--label", text, "-t", when],
            "unchanged",
            text,
            "",
        ]
        assert os.environ["LABEL"] == os.environ["EMPTY"] == "parent"

    @pytest.mark.parametrize(
        ("bindings", "field"),
        [
            ({"arguments": ["$when", "-x", "$x"]}, "arguments[2]"),
            ({"env": {"LABEL": "x"}}, "env.LABEL"),
        ],
    )
    @pytest.mark.parametrize("value", [None, "bad\0value"])
    def test_execute_section__rejects_unusable_values_before_launch(
        self, tmp_path: Path, bindings: dict[str, object], field: str, value: str | None
    ) -> None:
        task = machine_make.task()
        if value is not None:
            task = task.replace(variables=machine_make.variables(x=value))
        artifact = input_artifact(**bindings)

        [error] = execute_inputs(tmp_path, artifact, task).unwrap_err()

        if value is None:
            assert isinstance(error, RunScriptUnassignedInput)
        else:
            assert isinstance(error, RunScriptInputContainsNul)
        assert error.variable_name == VariableName("x")
        assert error.section_id == make.section_id("start")
        assert error.field == field
        assert not (tmp_path / "received").exists()

    @pytest.mark.parametrize("prefix", ["", "\n", "   ", "\n\t "])
    def test_run_script__ignores_only_whitespace_before_the_shebang(self, tmp_path: Path, prefix: str) -> None:
        script = '#!/bin/sh\n\n    cat "$0"  \n\n'

        result = run_script._run_script(
            prefix + script, timeout=5, project_dir=ProjectRootPath(tmp_path), arguments=[], environment={}
        )

        assert result == (script.encode(), b"", 0)

    def test_run_script__preserves_partial_bytes_on_timeout(self, tmp_path: Path, mocker: MockerFixture) -> None:
        timeout = run_script.subprocess.TimeoutExpired("script", 5, output=b"partial \xc3")
        mocker.patch.object(run_script.subprocess, "run", side_effect=timeout)

        result = run_script._run_script(
            "#!/bin/sh\n", timeout=5, project_dir=ProjectRootPath(tmp_path), arguments=[], environment={}
        )

        assert result == (b"partial \xc3", b"", 124)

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
            section_config=RunScriptConfig.model_validate(
                {
                    "id": "start",
                    "kind": "donna.primitives.sections.run_script.RunScript",
                    "on_success": "next()",
                    "on_failure": "done()",
                    "on_exit": {"2": "other(message=stderr)", "3": "next()"},
                    "capture": {"report": "stdout", "log": "stderr"},
                    "timeout": 5,
                }
            ),
            description="run",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, RunScriptMeta)
        assert meta.script == "echo ok"
        assert meta.outputs_from == {
            VariableName("report"): ScriptStream.stdout,
            VariableName("log"): ScriptStream.stderr,
        }
        assert meta.timeout == 5
        assert meta.allowed_transitions == [
            script_transition("on_success", "next"),
            script_transition("on_failure", "done"),
            script_transition("on_exit.2", "other", message="stderr"),
            script_transition("on_exit.3", "next"),
        ]

    def test_markdown_construct_meta__requires_script_block(self) -> None:
        result = RunScript().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=RunScriptConfig.model_validate(
                {
                    "id": "start",
                    "kind": "donna.primitives.sections.run_script.RunScript",
                    "on_success": "done()",
                    "on_failure": "done()",
                }
            ),
            description="run",
        )

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], RunScriptMissingScriptBlock)

    @pytest.mark.parametrize("invalid", [" 2 ", "2\t", "02", "+2", "2_0", "-0", "not-an-int"])
    def test_markdown_construct_meta__collects_transition_config_errors(self, invalid: str) -> None:
        source = workspace_make.section_source(
            configs=[workspace_make.code_source("sh", "true", donna=True, script=True)]
        )
        config = RunScriptConfig.model_validate(
            {
                "id": "start",
                "kind": "donna.lib.run_script",
                "on_exit": {"2": "next()", invalid: "next()", "-2": "next()", "0": "next()"},
            }
        )

        result = RunScript().markdown_construct_meta(machine_make.ARTIFACT_ID, source, config, "")

        assert result.is_err()
        assert {type(error) for error in result.unwrap_err()} == {
            RunScriptMissingGotoOnSuccess,
            RunScriptMissingGotoOnFailure,
            RunScriptInvalidExitCode,
            RunScriptGotoOnCodeIncludesZero,
        }
        assert [e.exit_code for e in result.unwrap_err() if isinstance(e, RunScriptInvalidExitCode)] == [invalid]

    def test_validate_operation_transitions__checks_later_bindings_to_a_shared_destination(self) -> None:
        artifact = input_artifact(on_exit={"2": "done(missing=stderr)"})
        script = artifact.get_section(make.section_id("start")).unwrap()

        [error] = validate_operation_transitions(artifact, script).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == script.id
        assert error.destination_id == make.section_id("done")
        assert error.field == "on_exit.2"
        assert error.input_name == VariableName("missing")

    @pytest.mark.parametrize("stream", ["stdout", "stderr"])
    @pytest.mark.parametrize("scope", ["workflow", "script", "inputs"])
    def test_validate_section__reserves_stream_names_in_script_scope(self, stream: str, scope: str) -> None:
        name = VariableName(stream)
        workflow = machine_make.artifact_section(
            primary=True,
            kind=make.primitive_kind("donna.lib.workflow"),
            meta=WorkflowMeta(vars={name: machine_make.string_config()} if scope == "workflow" else {}),
        )
        script = machine_make.artifact_section(
            id=make.section_id("start"),
            kind=make.primitive_kind("donna.lib.run_script"),
            meta=RunScriptMeta(
                allowed_transitions=[
                    script_transition("on_success", "done"),
                    script_transition("on_failure", "done"),
                ],
                vars={name: machine_make.string_config()} if scope == "script" else {},
                inputs=[name] if scope == "inputs" else [],
            ),
        )
        artifact = machine_make.artifact([workflow, script, finish_section("done")])

        [error] = RunScript().validate_section(artifact, script.id).unwrap_err()

        assert isinstance(error, RunScriptReservedStreamName)
        assert error.section_id == script.id
        assert error.variable_name == name

    @pytest.mark.parametrize("target", ["missing", "local", "private", "count"])
    def test_validate_section__only_publishes_to_workflow_strings(self, target: str) -> None:
        artifact = output_artifact(target, "report")

        [error] = RunScript().validate_section(artifact, make.section_id("start")).unwrap_err()

        assert isinstance(error, RunScriptInvalidOutput)
        assert error.artifact_id == artifact.id
        assert error.section_id == make.section_id("start")
        assert error.stream == ScriptStream.stdout
        assert error.variable_name == VariableName(target)
        assert error.reason

    def test_execute_section__stores_outputs_and_adds_selected_next_work_unit(self, mocker: MockerFixture) -> None:
        machine_context = MachineServices()
        unit = machine_make.work_unit(operation_id=make.operation_id("start"))
        emitter = machine_context.output
        run = mocker.patch.object(run_script, "_run_script", return_value=(b"  stdout\n", b"\tstderr ", 2))
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    primary=True,
                    kind=make.primitive_kind("donna.lib.workflow"),
                    meta=WorkflowMeta(
                        vars={
                            VariableName("stdout_key"): machine_make.string_config(),
                            VariableName("stderr_key"): machine_make.string_config(),
                        }
                    ),
                ),
                machine_make.artifact_section(
                    id=make.section_id("start"),
                    kind=make.primitive_kind("donna.primitives.sections.run_script.RunScript"),
                    title="Run checks",
                    meta=RunScriptMeta(
                        allowed_transitions=[
                            script_transition("on_success", "next"),
                            script_transition("on_failure", "done"),
                            script_transition("on_exit.2", "other"),
                        ],
                        script="#!/bin/sh\n  echo ok\n",
                        outputs_from={
                            VariableName("stdout_key"): ScriptStream.stdout,
                            VariableName("stderr_key"): ScriptStream.stderr,
                        },
                    ),
                ),
                finish_section("next"),
                finish_section("done"),
                finish_section("other", "stdout_key"),
            ]
        )

        with (
            project_config.scope(ProjectConfig(config_path=ProjectConfigPath(Path("/project/donna.toml")))),
            services_scope(machine_context),
            execution_context.scope(
                ExecutionContext(
                    current_task_id=unit.visit.task_id,
                    current_work_unit_id=unit.id,
                    current_operation_id=unit.visit.operation_id,
                )
            ),
        ):
            result = RunScript().execute_section(
                machine_make.task(),
                unit,
                artifact,
                make.section_id("start"),
            )

        assert result.is_ok()
        run.assert_called_once_with(
            script="#!/bin/sh\n  echo ok\n", timeout=60, project_dir=Path("/project"), arguments=[], environment={}
        )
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
        assert isinstance(changes[0], ChangeSetTaskVariable)
        assert changes[0].name == VariableName("stdout_key")
        assert changes[0].value.type.name == StringType.name
        assert changes[0].value.value == "  stdout\n"
        assert isinstance(changes[1], ChangeSetTaskVariable)
        assert changes[1].name == VariableName("stderr_key")
        assert changes[1].value.type.name == StringType.name
        assert changes[1].value.value == "\tstderr "
        assert isinstance(changes[2], ChangeAddWorkUnit)
        assert changes[2].visit.operation_id == machine_make.ARTIFACT_ID + ":other"

    def test_execute_section__reads_published_values_before_overwriting_workflow_input(self, tmp_path: Path) -> None:
        task = machine_make.task().replace(variables=machine_make.variables(result="previous"))
        state = machine_make.mutable_state(tasks=[task])

        changes = execute_transfer(tmp_path, task, exit_code=0).unwrap()
        state.apply_changes(changes)

        assert native_values(state.tasks[0].variables) == {"result": "diagnostics"}
        [queued] = state.work_units
        assert queued.visit.operation_id == make.operation_id("done")
        assert native_values(queued.visit.variables) == {"message": "report", "stdout": ""}
        assert queued.visit.variables[VariableName("message")].type.name == StringType.name

    @pytest.mark.parametrize(
        ("output", "message", "result"),
        [(r"printf '  \n' >&2", "", "  \n"), (r"printf '  é\r\n\r'", "  é\r\n\r", "")],
    )
    def test_execute_section__preserves_empty_streams_whitespace_and_line_endings(
        self, tmp_path: Path, output: str, message: str, result: str
    ) -> None:
        task = machine_make.task().replace(variables=machine_make.variables(result="previous"))
        state = machine_make.mutable_state(tasks=[task])

        state.apply_changes(execute_transfer(tmp_path, task, exit_code=0, output=output).unwrap())

        assert state.work_units[0].visit.variables[VariableName("message")].value == message
        assert state.tasks[0].variables[VariableName("result")].value == result

    def test_execute_section__ignores_invalid_utf8_on_an_unselected_route(self, tmp_path: Path) -> None:
        task = machine_make.task()
        state = machine_make.mutable_state(tasks=[task])

        changes = execute_transfer(tmp_path, task, exit_code=2, output=r"printf '\377' >&2").unwrap()
        state.apply_changes(changes)

        assert native_values(state.tasks[0].variables) == {"result": ""}
        assert state.work_units[0].visit.operation_id == make.operation_id("stop")

    @pytest.mark.parametrize(
        ("output", "stream"),
        [(r"printf '\377'", ScriptStream.stdout), (r"printf ok && printf '\377' >&2", ScriptStream.stderr)],
    )
    def test_execute_section__rejects_invalid_utf8_in_published_or_forwarded_streams(
        self, tmp_path: Path, output: str, stream: ScriptStream
    ) -> None:
        task = machine_make.task().replace(variables=machine_make.variables(result="previous"))

        [error] = execute_transfer(tmp_path, task, exit_code=0, output=output).unwrap_err()

        assert isinstance(error, RunScriptOutputDecodeFailed)
        assert error.artifact_id == machine_make.ARTIFACT_ID
        assert error.section_id == make.section_id("start")
        assert error.stream == stream
        assert isinstance(error.cause, UnicodeDecodeError)
        assert native_values(task.variables) == {"result": "previous"}

    def test_execute_section__unassigned_source_preserves_output_targets(self, tmp_path: Path) -> None:
        task = machine_make.task().replace(variables=machine_make.variables(result="previous"))

        [error] = execute_transfer(tmp_path, task, exit_code=1).unwrap_err()

        assert isinstance(error, UnassignedTransitionSource)
        assert error.field == "on_failure"
        assert native_values(task.variables) == {"result": "previous"}


__all__ = ["runtime_settings"]

pytestmark = pytest.mark.usefixtures("runtime_settings")
