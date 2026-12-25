import enum
import os
import re
import subprocess  # noqa: S404
import tempfile
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Annotated, ClassVar, cast

import pydantic
from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.paths import ProjectRootPath

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId
from donna.domain.entities import VariableTypeName, VariableValue
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import StringType
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.calls import QuotedOperationCall
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import (
    FlowRoute,
    OperationConfig,
    OperationMeta,
    SectionFlow,
    Transition,
    VariableDeclarations,
    WorkflowMeta,
    validate_operation_transitions,
)
from donna.machine.primitives import Primitive
from donna.machine.state_transitions import prepare_transition
from donna.machine.tasks import VariableValues
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class ScriptStream(enum.StrEnum):
    stdout = "stdout"
    stderr = "stderr"


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.primitives.sections.run_script."""


class RunScriptMissingGotoOnSuccess(ArtifactValidationError):
    code: str = "donna.workflows.run_script_missing_goto_on_success"
    message: str = "Run script operation `{error.section_id}` must define `on_success`."
    ways_to_fix: list[str] = [
        'Add a call such as `on_success = "finish()"` to the operation config block.',
    ]


class RunScriptMissingGotoOnFailure(ArtifactValidationError):
    code: str = "donna.workflows.run_script_missing_goto_on_failure"
    message: str = "Run script operation `{error.section_id}` must define `on_failure`."
    ways_to_fix: list[str] = [
        'Add a call such as `on_failure = "repair(problem=stderr)"` to the operation config block.',
    ]


class RunScriptMissingScriptBlock(ArtifactValidationError):
    code: str = "donna.workflows.run_script_missing_script_block"
    message: str = "Run script operation `{error.section_id}` must include a single `donna script` code block."
    ways_to_fix: list[str] = [
        "Add one fenced code block with the language followed by `donna script`, for example `bash donna script`.",
    ]


class RunScriptGotoOnCodeIncludesZero(ArtifactValidationError):
    code: str = "donna.workflows.run_script_goto_on_code_includes_zero"
    message: str = "Run script operation `{error.section_id}` must not map exit code 0 in `on_exit`."
    ways_to_fix: list[str] = [
        "Remove the `0` entry from `on_exit` and use `on_success` instead.",
    ]


class RunScriptInvalidExitCode(ArtifactValidationError):
    code: str = "donna.workflows.run_script_invalid_exit_code"
    message: str = "Run script operation `{error.section_id}` has invalid exit code `{error.exit_code}`."
    ways_to_fix: list[str] = [
        'Use nonzero decimal keys such as `"2"` without spaces, a plus sign or leading zeros.',
    ]
    exit_code: str


class RunScriptReservedStreamName(ArtifactValidationError):
    code: str = "donna.workflows.run_script_reserved_stream_name"
    message: str = "Script `{error.section_id}` reserves `{error.variable_name}` for its built-in output."
    ways_to_fix: list[str] = [
        "Rename the workflow or script variable, or remove it from the script's inputs.",
        "Use the built-in output directly in `capture` or in a transition argument.",
    ]
    variable_name: VariableName


class RunScriptUndeclaredInput(ArtifactValidationError):
    code: str = "donna.workflows.run_script_undeclared_input"
    message: str = "Script `{error.section_id}` uses undeclared variable `{error.variable_name}` in `{error.field}`."
    ways_to_fix: list[str] = [
        "Use a variable declared in the workflow or this script. The script produces stdout and stderr after launch.",
    ]
    field: str
    variable_name: VariableName


class RunScriptUnassignedInput(core_errors.EnvironmentError):
    code: str = "donna.workflows.run_script_unassigned_input"
    message: str = (
        "Script `{error.section_id}` did not start. Variable `{error.variable_name}` in `{error.field}` has no value."
    )
    ways_to_fix: list[str] = [
        "Supply the value with `donna continue --var '{error.variable_name}=VALUE'` using the same global options."
    ]
    artifact_id: ArtifactId
    section_id: SectionId
    field: str
    variable_name: VariableName


class RunScriptInputContainsNul(core_errors.EnvironmentError):
    code: str = "donna.workflows.run_script_input_contains_nul"
    message: str = (
        "Script `{error.section_id}` did not start. Variable `{error.variable_name}` in `{error.field}` contains NUL."
    )
    ways_to_fix: list[str] = [
        "Retry with `donna continue --var '{error.variable_name}=VALUE'` using the same global options. Omit NUL."
    ]
    artifact_id: ArtifactId
    section_id: SectionId
    field: str
    variable_name: VariableName


class RunScriptInvalidOutput(ArtifactValidationError):
    code: str = "donna.workflows.run_script_invalid_output"
    message: str = (
        "Script `{error.section_id}` cannot capture `{error.stream}` in `{error.variable_name}`. {error.reason}"
    )
    ways_to_fix: list[str] = [
        "Choose a string variable declared in the workflow's H1 section.",
        'To pass the stream on one route, use a call such as `on_success = "edit(draft=stdout)"`.',
    ]
    stream: ScriptStream
    variable_name: VariableName
    reason: str


class RunScriptOutputDecodeFailed(core_errors.EnvironmentError):
    code: str = "donna.workflows.run_script_output_decode_failed"
    message: str = "Script `{error.section_id}` produced invalid UTF-8 on `{error.stream}`."
    ways_to_fix: list[str] = [
        "Make the script emit UTF-8 text or remove the captures and arguments that use that stream.",
        "The script already ran. Retrying with `donna continue` runs it again and can repeat its effects.",
    ]
    artifact_id: ArtifactId
    section_id: SectionId
    stream: ScriptStream


class RunScriptExecutionFailed(core_errors.EnvironmentError):
    code: str = "donna.workflows.run_script_execution_failed"
    message: str = "Could not execute script `{error.section_id}` in `{error.artifact_id}`. {error.reason}"
    ways_to_fix: list[str] = [
        "Put a shebang such as `#!/bin/sh` before any comments or commands.",
        "Check that the interpreter is available and the temporary directory allows execution.",
    ]
    artifact_id: ArtifactId
    section_id: SectionId
    reason: str


class VariableArgument(BaseEntity):
    name: VariableName


type ScriptArgument = VariableArgument | str


def _parse_argument(value: object) -> ScriptArgument:
    if not isinstance(value, str):
        raise ValueError("A script argument must be a string.")
    if "\x00" in value:
        raise ValueError("A script argument cannot contain NUL.")
    if not value.startswith("$"):
        return value

    name = value[1:]
    if not VariableName.is_valid(name):
        raise ValueError("An argument starting with '$' must name one variable, for example '$draft'.")
    return VariableArgument(name=VariableName(name))


def _validate_environment_name(name: str) -> str:
    if not name or "=" in name or "\x00" in name:
        raise ValueError("An environment variable name must be nonempty and cannot contain '=' or NUL.")
    return name


type EnvironmentName = Annotated[str, pydantic.AfterValidator(_validate_environment_name)]
type ScriptInputs = tuple[list[str], dict[str, str]]


class RunScriptConfig(OperationConfig):
    arguments: list[Annotated[ScriptArgument, pydantic.BeforeValidator(_parse_argument)]] = pydantic.Field(
        default_factory=list
    )
    env: dict[EnvironmentName, VariableName] = pydantic.Field(default_factory=dict)
    capture: dict[VariableName, ScriptStream] = pydantic.Field(default_factory=dict)
    on_success: QuotedOperationCall | None = None
    on_failure: QuotedOperationCall | None = None
    on_exit: dict[str, QuotedOperationCall] = pydantic.Field(default_factory=dict)
    timeout: int = 60

    def build_transitions(self, artifact_id: ArtifactId) -> Result[list[Transition]]:
        """Check the script's routing fields before turning them into operation transitions."""
        errors: EnvironmentErrors = []
        transitions = []
        if self.on_success is None:
            errors.append(RunScriptMissingGotoOnSuccess(artifact_id=artifact_id, section_id=self.id))
        else:
            transitions.append(Transition.automatic("on_success", self.on_success))

        if self.on_failure is None:
            errors.append(RunScriptMissingGotoOnFailure(artifact_id=artifact_id, section_id=self.id))
        else:
            transitions.append(Transition.automatic("on_failure", self.on_failure))

        errors.extend(self._exit_code_errors(artifact_id))
        if errors:
            return Err(errors)

        transitions.extend(Transition.automatic(f"on_exit.{code}", call) for code, call in self.on_exit.items())
        return Ok(transitions)

    def _exit_code_errors(self, artifact_id: ArtifactId) -> Iterator[ArtifactValidationError]:
        for code in self.on_exit:
            if code == "0":
                yield RunScriptGotoOnCodeIncludesZero(artifact_id=artifact_id, section_id=self.id)
            elif not re.fullmatch(r"-?[1-9][0-9]*", code):
                yield RunScriptInvalidExitCode(artifact_id=artifact_id, section_id=self.id, exit_code=code)


class RunScriptMeta(OperationMeta):
    extra_sources: ClassVar[Mapping[VariableName, VariableTypeName]] = {
        VariableName(stream.value): StringType.name for stream in ScriptStream
    }
    script: str | None = None
    arguments: list[ScriptArgument] = pydantic.Field(default_factory=list)
    environment_from: dict[EnvironmentName, VariableName] = pydantic.Field(default_factory=dict)
    outputs_from: dict[VariableName, ScriptStream] = pydantic.Field(default_factory=dict)
    timeout: int = 60

    def input_sources(self) -> Iterator[tuple[str, VariableName]]:
        for index, argument in enumerate(self.arguments):
            if isinstance(argument, VariableArgument):
                yield f"arguments[{index}]", argument.name
        for key, name in self.environment_from.items():
            yield f"env.{key}", name

    def bind_inputs(self, values: Mapping[VariableName, str]) -> ScriptInputs:
        """Build arguments and environment overrides from the formatted text of all input sources."""
        arguments = [
            values[argument.name] if isinstance(argument, VariableArgument) else argument
            for argument in self.arguments
        ]
        environment = {key: values[name] for key, name in self.environment_from.items()}
        return arguments, environment

    def stream_name_conflicts(self, workflow_vars: VariableDeclarations) -> Iterator[VariableName]:
        for name in self.extra_sources:
            if name in workflow_vars or name in self.vars or name in self.inputs:
                yield name

    def select_transition(self, exit_code: int) -> Transition:
        routes = {route.field: route for route in self.allowed_transitions}
        if exit_code == 0:
            return routes["on_success"]
        return routes.get(f"on_exit.{exit_code}", routes["on_failure"])


class RunScript(MarkdownTailSectionMixin, Primitive):
    config_class: ClassVar[type[RunScriptConfig]] = RunScriptConfig

    @unwrap_to_error
    def describe_control_flow(self, artifact: Artifact, section_id: SectionId) -> Result[SectionFlow]:
        meta = artifact.get_section(section_id).unwrap().meta
        assert isinstance(meta, RunScriptMeta)
        routes = []
        for route in meta.allowed_transitions:
            if route.field == "on_success":
                routes.append(FlowRoute(transition=route, condition="Success"))
            else:
                condition = (
                    "Failure" if route.field == "on_failure" else f"Exit {route.field.removeprefix('on_exit.')}"
                )
                routes.append(FlowRoute(transition=route, condition=condition, is_failure=True))
        return Ok(SectionFlow(routes=routes, inputs_from=dict(meta.input_sources()), outputs_from=meta.outputs_from))

    @unwrap_to_error
    def markdown_construct_meta(
        self,
        artifact_id: "ArtifactId",
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        run_config = cast(RunScriptConfig, section_config)
        script = source.script().unwrap()
        if script is None:
            return Err([RunScriptMissingScriptBlock(artifact_id=artifact_id, section_id=run_config.id)])

        return Ok(
            RunScriptMeta(
                fsm_mode=run_config.fsm_mode,
                vars=run_config.vars,
                inputs=run_config.contract.inputs,
                referenced_variables=markdown.variable_references(*source.analysis.body, *source.analysis.script),
                allowed_transitions=run_config.build_transitions(artifact_id).unwrap(),
                script=script,
                arguments=run_config.arguments,
                environment_from=run_config.env,
                outputs_from=run_config.capture,
                timeout=run_config.timeout,
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        self.validate_section(artifact, section_id).unwrap()
        operation = artifact.get_section(section_id).unwrap()
        validate_operation_transitions(artifact, operation).unwrap()
        meta = cast(RunScriptMeta, operation.meta)

        script = meta.script
        assert script is not None

        arguments, environment = _script_inputs(operation, task.variables | unit.visit.variables).unwrap()
        output.get().journal(f"Run script `{operation.title}`", actor_id="donna").unwrap()

        project_dir = project_config.get().project_dir
        try:
            stdout, stderr, exit_code = _run_script(
                script=script,
                arguments=arguments,
                environment=environment,
                timeout=meta.timeout,
                project_dir=project_dir,
            )
        except OSError as exc:
            error = RunScriptExecutionFailed(
                artifact_id=artifact.id, section_id=section_id, reason=exc.strerror or str(exc)
            )
            return Err([error.with_cause(exc)])

        output.get().journal(
            f"Script finished `{operation.title}`, exit code: {exit_code}, "
            f"has stdout: {bool(stdout)}, has stderr: {bool(stderr)}`",
            actor_id="donna",
        ).unwrap()

        transition = meta.select_transition(exit_code)
        streams = _decode_streams(operation, transition, stdout, stderr).unwrap()
        return prepare_transition(
            artifact,
            task,
            unit.visit,
            transition,
            extra_sources=streams,
            workflow_updates={name: streams[VariableName(stream.value)] for name, stream in meta.outputs_from.items()},
        )

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        section = artifact.get_section(section_id).unwrap()
        meta = cast(RunScriptMeta, section.meta)

        errors: EnvironmentErrors = []
        workflow = artifact.primary_section().unwrap().meta
        workflow_vars = workflow.vars if isinstance(workflow, WorkflowMeta) else {}
        errors.extend(
            RunScriptReservedStreamName(artifact_id=artifact.id, section_id=section_id, variable_name=name)
            for name in meta.stream_name_conflicts(workflow_vars)
        )
        errors.extend(
            RunScriptUndeclaredInput(artifact_id=artifact.id, section_id=section_id, field=field, variable_name=name)
            for field, name in meta.input_sources()
            if name not in workflow_vars and name not in meta.vars
        )
        errors.extend(self._output_target_errors(section, meta, workflow_vars))

        if errors:
            return Err(errors)

        return Ok(None)

    @staticmethod
    def _output_target_errors(
        section: ArtifactSection, meta: RunScriptMeta, workflow_vars: VariableDeclarations
    ) -> Iterator[ArtifactValidationError]:
        for name, stream in meta.outputs_from.items():
            target = workflow_vars.get(name)
            if target is None:
                reason = "The workflow does not declare this variable."
            elif target.type.name != StringType.name:
                reason = f"The stream supplies a string but this variable has type `{target.type.name}`."
            else:
                continue
            yield RunScriptInvalidOutput(
                artifact_id=section.artifact_id,
                section_id=section.id,
                stream=stream,
                variable_name=name,
                reason=reason,
            )


def _script_inputs(operation: ArtifactSection, variables: VariableValues) -> Result[ScriptInputs]:
    meta = cast(RunScriptMeta, operation.meta)
    values: dict[VariableName, str] = {}
    for field, name in meta.input_sources():
        if name in values:
            continue
        variable = variables.get(name)
        if variable is None:
            missing = RunScriptUnassignedInput(
                artifact_id=operation.artifact_id, section_id=operation.id, field=field, variable_name=name
            )
            return Err([missing])
        text = variable.type.format_text(variable.value)
        if "\x00" in text:
            invalid = RunScriptInputContainsNul(
                artifact_id=operation.artifact_id, section_id=operation.id, field=field, variable_name=name
            )
            return Err([invalid])
        values[name] = text

    return Ok(meta.bind_inputs(values))


def _decode_streams(
    operation: ArtifactSection, transition: Transition, stdout: bytes, stderr: bytes
) -> Result[VariableValues]:
    meta = cast(RunScriptMeta, operation.meta)
    assert transition.inputs_from is not None
    values: VariableValues = {}
    for stream, data in ((ScriptStream.stdout, stdout), (ScriptStream.stderr, stderr)):
        if stream not in meta.outputs_from.values() and stream.value not in transition.inputs_from.values():
            continue
        try:
            values[VariableName(stream.value)] = VariableValue.from_builtin(StringType, data.decode("utf-8"))
        except UnicodeDecodeError as exc:
            error = RunScriptOutputDecodeFailed(
                artifact_id=operation.artifact_id, section_id=operation.id, stream=stream
            )
            return Err([error.with_cause(exc)])
    return Ok(values)


def _run_script(  # noqa: CCR001
    script: str, timeout: int, project_dir: ProjectRootPath, *, arguments: list[str], environment: dict[str, str]
) -> tuple[bytes, bytes, int]:
    temp_path = None

    try:
        with tempfile.NamedTemporaryFile("w", prefix="donna-script-", delete=False) as temp:
            trimmed = script.lstrip()
            temp.write(trimmed if trimmed.startswith("#!") else script)
            temp.flush()
            temp_path = temp.name

        os.chmod(temp_path, 0o700)

        try:
            result = subprocess.run(  # noqa: S603
                [temp_path, *arguments],
                capture_output=True,
                cwd=project_dir,
                env=os.environ | environment,
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return exc.stdout or b"", exc.stderr or b"", 124

        return result.stdout, result.stderr, result.returncode
    finally:
        if temp_path is not None:
            try:
                os.remove(temp_path)
            except FileNotFoundError:
                pass
