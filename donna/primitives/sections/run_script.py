import os
import re
import subprocess  # noqa: S404
import tempfile
from typing import TYPE_CHECKING, ClassVar, cast

import pydantic
from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.errors import EnvironmentErrors
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.paths import ProjectRootPath

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId, artifact_section_id, split_artifact_section_id
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import OperationConfig, OperationKind, OperationMeta
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.primitives.sections.run_script."""


class RunScriptMissingGotoOnSuccess(ArtifactValidationError):
    code: str = "donna.workflows.run_script_missing_goto_on_success"
    message: str = "Run script operation `{error.section_id}` must define `goto_on_success`."
    ways_to_fix: list[str] = [
        'Add `goto_on_success = "<next_operation_id>"` to the operation config block.',
    ]


class RunScriptMissingGotoOnFailure(ArtifactValidationError):
    code: str = "donna.workflows.run_script_missing_goto_on_failure"
    message: str = "Run script operation `{error.section_id}` must define `goto_on_failure`."
    ways_to_fix: list[str] = [
        'Add `goto_on_failure = "<next_operation_id>"` to the operation config block.',
    ]


class RunScriptMissingScriptBlock(ArtifactValidationError):
    code: str = "donna.workflows.run_script_missing_script_block"
    message: str = "Run script operation `{error.section_id}` must include a single `donna script` code block."
    ways_to_fix: list[str] = [
        "Add exactly one fenced code block starting with ` ``` donna script ` in the operation body.",
    ]


class RunScriptGotoOnCodeIncludesZero(ArtifactValidationError):
    code: str = "donna.workflows.run_script_goto_on_code_includes_zero"
    message: str = "Run script operation `{error.section_id}` must not map exit code 0 in `goto_on_code`."
    ways_to_fix: list[str] = [
        "Remove the `0` entry from `goto_on_code` and use `goto_on_success` instead.",
    ]


class RunScriptInvalidExitCode(ArtifactValidationError):
    code: str = "donna.workflows.run_script_invalid_exit_code"
    message: str = "Run script operation `{error.section_id}` has invalid exit code `{error.exit_code}`."
    ways_to_fix: list[str] = [
        'Use nonzero decimal keys such as `"2"` without spaces, a plus sign or leading zeros.',
    ]
    exit_code: str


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


class RunScriptConfig(OperationConfig):
    save_stdout_to: VariableName | None = None
    save_stderr_to: VariableName | None = None
    goto_on_success: SectionId | None = None
    goto_on_failure: SectionId | None = None
    goto_on_code: dict[str, SectionId] = pydantic.Field(default_factory=dict)
    timeout: int = 60


class RunScriptMeta(OperationMeta):
    script: str | None = None
    save_stdout_to: VariableName | None = None
    save_stderr_to: VariableName | None = None
    goto_on_success: SectionId | None = None
    goto_on_failure: SectionId | None = None
    goto_on_code: dict[str, SectionId] = pydantic.Field(default_factory=dict)
    timeout: int = 60

    def select_next_operation(self, exit_code: int) -> SectionId:
        if exit_code == 0:
            next_operation = self.goto_on_success
        else:
            next_operation = self.goto_on_code.get(str(exit_code))
            if next_operation is None:
                next_operation = self.goto_on_failure

        assert next_operation is not None
        return next_operation


class RunScript(MarkdownTailSectionMixin, OperationKind):
    config_class: ClassVar[type[RunScriptConfig]] = RunScriptConfig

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
        allowed_transitions: set[SectionId] = set()

        if run_config.goto_on_success is not None:
            allowed_transitions.add(run_config.goto_on_success)

        if run_config.goto_on_failure is not None:
            allowed_transitions.add(run_config.goto_on_failure)

        if run_config.goto_on_code:
            allowed_transitions.update(run_config.goto_on_code.values())

        return Ok(
            RunScriptMeta(
                fsm_mode=run_config.fsm_mode,
                vars=run_config.vars,
                inputs=run_config.contract.inputs,
                allowed_transitions=allowed_transitions,
                script=script,
                save_stdout_to=run_config.save_stdout_to,
                save_stderr_to=run_config.save_stderr_to,
                goto_on_success=run_config.goto_on_success,
                goto_on_failure=run_config.goto_on_failure,
                goto_on_code=dict(run_config.goto_on_code),
                timeout=run_config.timeout,
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        from donna.machine.changes import ChangeAddWorkUnit, ChangeSetTaskContext

        self.validate_section(artifact, section_id).unwrap()
        operation = artifact.get_section(section_id).unwrap()
        meta = cast(RunScriptMeta, operation.meta)

        script = meta.script
        assert script is not None

        output.get().journal(f"Run script `{operation.title}`", actor_id="donna").unwrap()

        project_dir = project_config.get().project_dir
        try:
            stdout, stderr, exit_code = _run_script(
                script=script,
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

        changes: list["Change"] = []
        if meta.save_stdout_to is not None:
            changes.append(ChangeSetTaskContext(task_id=task.id, key=meta.save_stdout_to, value=stdout))

        if meta.save_stderr_to is not None:
            changes.append(ChangeSetTaskContext(task_id=task.id, key=meta.save_stderr_to, value=stderr))

        next_operation = meta.select_next_operation(exit_code)
        operation_parts = split_artifact_section_id(unit.operation_id)
        assert operation_parts is not None
        full_operation_id = artifact_section_id(operation_parts.artifact_id, next_operation)

        changes.append(ChangeAddWorkUnit(task_id=task.id, operation_id=full_operation_id))
        return Ok(changes)

    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:  # noqa: CCR001
        section = artifact.get_section(section_id).unwrap()

        meta = cast(RunScriptMeta, section.meta)

        errors: EnvironmentErrors = []

        if meta.goto_on_success is None:
            errors.append(RunScriptMissingGotoOnSuccess(artifact_id=artifact.id, section_id=section_id))

        if meta.goto_on_failure is None:
            errors.append(RunScriptMissingGotoOnFailure(artifact_id=artifact.id, section_id=section_id))

        for code in meta.goto_on_code:
            if code == "0":
                errors.append(RunScriptGotoOnCodeIncludesZero(artifact_id=artifact.id, section_id=section_id))
            elif not re.fullmatch(r"-?[1-9][0-9]*", code):
                errors.append(
                    RunScriptInvalidExitCode(
                        artifact_id=artifact.id,
                        section_id=section_id,
                        exit_code=code,
                    )
                )

        if errors:
            return Err(errors)

        return Ok(None)


def _run_script(script: str, timeout: int, project_dir: ProjectRootPath) -> tuple[str, str, int]:  # noqa: CCR001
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
                [temp_path],
                capture_output=True,
                text=True,
                cwd=project_dir,
                env=os.environ.copy(),
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = _coerce_output(exc.stdout)
            stderr = _coerce_output(exc.stderr)
            return stdout, stderr, 124

        return _coerce_output(result.stdout), _coerce_output(result.stderr), result.returncode
    finally:
        if temp_path is not None:
            try:
                os.remove(temp_path)
            except FileNotFoundError:
                pass


def _coerce_output(value: str | bytes | None) -> str:
    if value is None:
        return ""

    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")

    return value
