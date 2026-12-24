from collections.abc import Iterator
from pathlib import Path

import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.paths import ProjectConfigPath
from pydantic import ValidationError

from donna.context.tests import make as context_make
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import Artifact, ArtifactSection
from donna.machine.caches import caches
from donna.machine.calls import ChildOutput
from donna.machine.changes import ChangeStartWorkflow
from donna.machine.errors import (
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    RunWorkflowInvalidInput,
    RunWorkflowInvalidOutput,
    RunWorkflowMissingInput,
    RunWorkflowUnassignedInput,
    UnassignedTransitionSource,
)
from donna.machine.operations import (
    FsmMode,
    OperationMeta,
    Transition,
    WorkflowCallMeta,
    WorkflowMeta,
    validate_artifacts,
    validate_operation_transitions,
)
from donna.machine.tasks import ReturnToCaller
from donna.machine.tests import make as machine_make
from donna.presentation import Shape
from donna.primitives.sections.run_workflow import RunWorkflow, RunWorkflowConfig, _workflow_inputs
from donna.primitives.tests import make
from donna.workspaces.errors import ArtifactNotFound, MarkdownInvalidSectionConfig
from donna.workspaces.tests import make as workspace_make
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config"]


@pytest.fixture
def call_config() -> dict[str, object]:
    return {
        "id": "call",
        "kind": "donna.lib.run_workflow",
        "child": "child.donna.md()",
        "next": "next()",
    }


def _caller(child: str, *, required_local: bool = False, **config: object) -> Artifact:
    call = (
        RunWorkflow()
        .markdown_construct_section(
            machine_make.ARTIFACT_ID,
            workspace_make.section_source(),
            {
                "id": "call",
                "kind": "donna.lib.run_workflow",
                "child": child,
                "next": "next()",
                **config,
            },
        )
        .unwrap()
    )
    workflow_vars = {VariableName("x"): machine_make.string_config()}
    local_vars = {VariableName("y"): machine_make.string_config(default=None if required_local else "ready")}
    next_meta = OperationMeta(
        fsm_mode=FsmMode.final, allowed_transitions=[], vars=local_vars, inputs=[VariableName("x"), VariableName("y")]
    )
    return machine_make.artifact(
        [
            machine_make.artifact_section(
                primary=True, kind=make.primitive_kind("donna.lib.workflow"), meta=WorkflowMeta(vars=workflow_vars)
            ),
            call,
            machine_make.artifact_section(
                id=machine_make.SECONDARY_SECTION_ID, kind=make.primitive_kind("donna.lib.finish"), meta=next_meta
            ),
        ]
    )


class TestRunWorkflowConfig:
    def test_resolve_diagram__note_preserves_call_shape(self, call_config: dict[str, object]) -> None:
        config = RunWorkflowConfig.model_validate({**call_config, "diagram": {"note": "Check the draft"}})

        diagram = config.resolve_diagram("Call")

        assert diagram.note == "Check the draft"
        assert diagram.shape == Shape.subroutine

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("child", "child.donna.md"),
            ("child", {"path": "child.donna.md", "inputs_from": {}}),
            ("child", "child.donna.md(x)"),
            ("child", "child.donna.md(x=y, x=z)"),
            ("child", "child.donna.md(x=other())"),
            ("child", "child.donna.md(x=y) trailing"),
            ("next", "next"),
            ("next", "next(x=child:)"),
            ("next", "next(x=child:y, x=z)"),
            ("next", "next(x=next:y)"),
            ("capture", {"x": "child:y"}),
            ("capture", ["child:y -> x"]),
        ],
    )
    def test_model_validate__rejects_invalid_calls_and_captures(
        self, call_config: dict[str, object], field: str, value: object
    ) -> None:
        with pytest.raises(ValidationError) as caught:
            RunWorkflowConfig.model_validate({**call_config, field: value})

        assert caught.value.errors()[0]["loc"][0] == field


class TestWorkflowInputs:
    @pytest.fixture
    def call(self) -> ArtifactSection:
        x, y = VariableName("x"), VariableName("y")
        meta = WorkflowCallMeta(
            workflow_id=machine_make.ARTIFACT_ID,
            inputs_from={x: y, y: x},
            outputs_from={},
            allowed_transitions=[Transition(destination_id=SectionId("next"), field="next", inputs_from={})],
        )
        return machine_make.artifact_section(id=SectionId("call"), meta=meta)

    def test_reads_all_bindings_from_the_original_values(self, call: ArtifactSection) -> None:
        sources = machine_make.variables(x=0, y=42, private=3)

        assert _workflow_inputs(call, sources).unwrap() == machine_make.variables(x=42, y=0)
        assert sources == machine_make.variables(x=0, y=42, private=3)

    def test_reports_an_unassigned_source_after_a_valid_binding(self, call: ArtifactSection) -> None:
        sources = machine_make.variables(y=42)

        [error] = _workflow_inputs(call, sources).unwrap_err()

        assert isinstance(error, RunWorkflowUnassignedInput)
        assert error.artifact_id == error.workflow_id == machine_make.ARTIFACT_ID
        assert error.section_id == call.id
        assert error.input_name == "y"
        assert error.variable_name == "x"
        assert sources == machine_make.variables(y=42)


class TestRunWorkflow:
    def test_describe_control_flow__separates_child_bindings_from_the_continuation(self) -> None:
        call = machine_make.workflow_call(
            "call", inputs_from={"text": "label"}, outputs_from={"local": "summary"}, next_inputs_from={"x": "local"}
        )
        artifact = machine_make.artifact([call])

        flow = RunWorkflow().describe_control_flow(artifact, call.id).unwrap()

        assert flow.child == machine_make.CHILD_ID
        assert flow.inputs_from == {"text": "label"}
        assert flow.outputs_from == {"local": "summary"}
        [continuation] = flow.routes
        assert continuation.transition == Transition(
            destination_id=machine_make.SECONDARY_SECTION_ID,
            field="next",
            inputs_from={VariableName("x"): VariableName("local")},
        )

    @pytest.fixture(autouse=True)
    def workspace(self, tmp_path: Path, default_workspace_config: None) -> Iterator[None]:
        child = tmp_path / "workflows/child.donna.md"
        child.parent.mkdir()
        child.write_text(
            """# Child
```toml donna
id = "entry"
[vars.text]
type = "string"
default = "child"
[vars.summary]
type = "string"
default = "summary"
[contract]
outputs = ["text", "summary"]
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
""",
            encoding="utf-8",
        )
        project = ProjectConfig(config_path=ProjectConfigPath(tmp_path / "donna.toml"))
        with project_config.scope(project), caches.scope(context_make.caches()):
            yield

    @pytest.mark.parametrize("missing", ["child", "next"])
    def test_markdown_construct_section__requires_workflow_and_destination(
        self, call_config: dict[str, object], missing: str
    ) -> None:
        del call_config[missing]

        result = RunWorkflow().markdown_construct_section(
            machine_make.ARTIFACT_ID, workspace_make.section_source(), call_config
        )

        [error] = result.unwrap_err()
        assert isinstance(error, MarkdownInvalidSectionConfig)
        assert error.field == missing

    def test_markdown_construct_section__identifies_the_invalid_child_argument(
        self, call_config: dict[str, object]
    ) -> None:
        call_config["child"] = "child.donna.md(text=bad name)"

        result = RunWorkflow().markdown_construct_section(
            machine_make.ARTIFACT_ID, workspace_make.section_source(), call_config
        )

        [error] = result.unwrap_err()
        assert isinstance(error, MarkdownInvalidSectionConfig)
        assert error.field == "child"
        assert "`text`" in error.reason
        assert "`bad name`" in error.reason

    @pytest.mark.parametrize(
        ("name", "expected"),
        [("missing.donna.md", "@/workflows/missing.donna.md"), ("../hidden.donna.md", "@/hidden.donna.md")],
    )
    def test_execute_section__requires_a_visible_child(self, tmp_path: Path, name: str, expected: str) -> None:
        (tmp_path / "hidden.donna.md").write_text("# Hidden", encoding="utf-8")
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(task, unit, _caller(f"{name}()"), SectionId("call")).unwrap_err()

        assert isinstance(error, ArtifactNotFound)
        assert error.artifact_id == expected

    def test_execute_section__reports_required_child_input_at_the_call(self, tmp_path: Path) -> None:
        child = tmp_path / "workflows/child.donna.md"
        source = child.read_text(encoding="utf-8")
        child.write_text(
            source.replace("[contract]", '[vars.x]\ntype = "string"\n[contract]\ninputs = ["x"]'), encoding="utf-8"
        )
        caller = _caller("./child.donna.md()")
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(task, unit, caller, SectionId("call")).unwrap_err()

        assert isinstance(error, RunWorkflowMissingInput)
        assert error.artifact_id == caller.id
        assert error.section_id == "call"
        assert error.workflow_id == "@/workflows/child.donna.md"
        assert error.variable_name == "x"
        assert error.variable_type == "string"

    def test_execute_section__rejects_a_child_output_as_an_input_to_the_same_call(self, tmp_path: Path) -> None:
        child = tmp_path / "workflows/child.donna.md"
        source = child.read_text(encoding="utf-8")
        child.write_text(source.replace("[contract]", '[contract]\ninputs = ["text"]'), encoding="utf-8")
        caller = _caller("./child.donna.md(text=child:summary)")
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(task, unit, caller, SectionId("call")).unwrap_err()

        assert isinstance(error, RunWorkflowInvalidInput)
        assert error.section_id == SectionId("call")
        assert error.input_name == VariableName("text")
        assert error.variable_name == ChildOutput(name=VariableName("summary"))
        assert error.as_record()["variable_name"] == "child:summary"
        assert "child:summary" in error.reason

    def test_execute_section__passes_current_workflow_and_local_values_to_the_child(self, tmp_path: Path) -> None:
        child = tmp_path / "workflows/child.donna.md"
        source = child.read_text(encoding="utf-8")
        child.write_text(source.replace("[contract]", '[contract]\ninputs = ["text", "summary"]'), encoding="utf-8")
        caller = _caller(
            "child.donna.md(text=x, summary=label)",
            vars={"label": {"type": "string"}},
            contract={"inputs": ["label"]},
        )
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(
            operation_id=make.operation_id("call"), variables=machine_make.variables(label="")
        )

        [start] = RunWorkflow().execute_section(task, unit, caller, SectionId("call")).unwrap()

        assert isinstance(start, ChangeStartWorkflow)
        assert start.inputs == machine_make.variables(text="parent", summary="")
        assert task.variables == machine_make.variables(x="parent")
        assert unit.visit.variables == machine_make.variables(label="")

    @pytest.mark.parametrize(
        ("continuation", "argument"),
        [("next(y=child:missing)", "y"), ("next(y=missing)", "y"), ("next(unknown=child:text)", "unknown")],
    )
    def test_validate_artifacts__reports_each_bad_continuation_argument_once(
        self, continuation: str, argument: str
    ) -> None:
        caller = _caller("./child.donna.md()", next=continuation)

        [error] = validate_artifacts([caller]).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.artifact_id == caller.id
        assert error.section_id == SectionId("call")
        assert error.destination_id == machine_make.SECONDARY_SECTION_ID
        assert error.field == "next"
        assert error.input_name == VariableName(argument)

    def test_validate_artifacts__allows_an_uncaptured_output_in_the_continuation(self) -> None:
        caller = _caller("./child.donna.md()", next="next(x=child:text, y=child:text)", required_local=True)

        assert validate_artifacts([caller]).is_ok()

    def test_validate_operation_transitions__requires_destination_in_caller(self) -> None:
        caller = _caller("./child.donna.md()", next="finish()")

        [error] = validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.section_id == SectionId("call")
        assert error.destination_id == "finish"
        assert error.field == "next"

    def test_validate_operation_transitions__rejects_required_local_destination_input(self) -> None:
        caller = _caller("./child.donna.md()", required_local=True)

        [error] = validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == "y"
        assert error.field == "next"

    def test_execute_section__checks_unassigned_workflow_input_before_start(self) -> None:
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))
        caller = _caller("./child.donna.md()")
        assert validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).is_ok()

        result = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call"))

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTransitionSource)
        assert error.variable_name == "x"
        assert error.field == "next"

    def test_validate_operation_transitions__rejects_a_local_without_a_value_or_output_binding(self) -> None:
        caller = _caller(
            "./child.donna.md()",
            vars={"local": {"type": "string"}},
            next="next(y=local)",
        )

        [error] = validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == "y"
        assert error.field == "next"

    def test_execute_section__checks_the_child_output_contract_before_start(self) -> None:
        caller = _caller("./child.donna.md()", capture={"x": "missing"})
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call")).unwrap_err()

        assert isinstance(error, RunWorkflowInvalidOutput)
        assert error.output_name == "missing"
        assert error.variable_name == "x"

    def test_execute_section__allows_one_child_output_to_update_both_scopes(self) -> None:
        caller = _caller(
            "./child.donna.md()",
            vars={"local": {"type": "string"}},
            capture={"x": "text", "local": "text"},
            next="next(y=local)",
            required_local=True,
        )
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [start] = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call")).unwrap()

        assert isinstance(start, ChangeStartWorkflow)
        assert isinstance(start.return_to, ReturnToCaller)
        assert start.return_to.outputs_from == {"x": "text", "local": "text"}

    def test_execute_section__saves_the_output_targets_and_transition_on_the_child(self) -> None:
        caller = _caller(
            "./child.donna.md()",
            vars={"local": {"type": "string"}},
            capture={"local": "text", "x": "summary"},
            next="next(y=local)",
            required_local=True,
        )
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [start] = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call")).unwrap()

        assert isinstance(start, ChangeStartWorkflow)
        assert isinstance(start.return_to, ReturnToCaller)
        assert start.return_to.caller == unit.visit
        assert start.return_to.outputs_from == {"local": "text", "x": "summary"}
        assert start.return_to.next_operation_id.id == "next"
        assert start.return_to.next_operation_id.inputs_from == {"y": "local"}

    @pytest.mark.parametrize(
        "path", ["./child.donna.md", "@/workflows/child.donna.md", "~/workflows/child.donna.md", "absolute"]
    )
    def test_execute_section__starts_child_at_its_primary_section_and_defers_the_next_visit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        child = str(tmp_path / "workflows/child.donna.md") if path == "absolute" else path
        caller = _caller(f"{child}()")
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [start] = RunWorkflow().execute_section(task, unit, caller, SectionId("call")).unwrap()

        assert isinstance(start, ChangeStartWorkflow)
        assert start.primary_section_id == "@/workflows/child.donna.md:entry"
        assert start.inputs == {}
        assert isinstance(start.return_to, ReturnToCaller)
        assert start.return_to.caller == unit.visit
        assert start.return_to.outputs_from == {}
        assert start.return_to.next_operation_id.id == "next"
        assert start.return_to.next_operation_id.inputs_from == {}
