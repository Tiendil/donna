from collections.abc import Iterator
from pathlib import Path

import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.paths import ProjectConfigPath
from pydantic import ValidationError

from donna.context.tests import make as context_make
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import Artifact, ArtifactSection, VariableConfig
from donna.machine.caches import caches
from donna.machine.changes import ChangeStartWorkflow
from donna.machine.errors import (
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    RunWorkflowInvalidOutput,
    RunWorkflowMissingInput,
    RunWorkflowUnassignedInput,
    UnassignedTransitionSource,
)
from donna.machine.operations import (
    OperationMeta,
    Transition,
    WorkflowCallMeta,
    WorkflowMeta,
    validate_operation_transitions,
)
from donna.machine.tasks import ReturnToCaller
from donna.machine.tests import make as machine_make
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
        "workflow": "child.donna.md",
        "next_operation_id": "next",
    }


def _caller(workflow: str, *, required_local: bool = False, **config: object) -> Artifact:
    call = (
        RunWorkflow()
        .markdown_construct_section(
            machine_make.ARTIFACT_ID,
            workspace_make.section_source(),
            {
                "id": "call",
                "kind": "donna.lib.run_workflow",
                "workflow": workflow,
                "next_operation_id": "next",
                **config,
            },
        )
        .unwrap()
    )
    workflow_vars = {VariableName("x"): VariableConfig()}
    local_vars = {VariableName("y"): VariableConfig() if required_local else VariableConfig(default="ready")}
    next_meta = OperationMeta(allowed_transitions=[], vars=local_vars, inputs=[VariableName("x"), VariableName("y")])
    return machine_make.artifact(
        [
            machine_make.artifact_section(primary=True, meta=WorkflowMeta(vars=workflow_vars)),
            call,
            machine_make.artifact_section(id=machine_make.SECONDARY_SECTION_ID, meta=next_meta),
        ]
    )


class TestRunWorkflowConfig:
    def test_validate_workflow_path__rejects_embedded_nul(self, call_config: dict[str, object]) -> None:
        call_config["workflow"] = "child\x00.donna.md"

        with pytest.raises(ValidationError) as caught:
            RunWorkflowConfig.model_validate(call_config)

        [error] = caught.value.errors()
        assert error["loc"] == ("workflow",)
        assert "NUL" in error["msg"]

    @pytest.mark.parametrize("field", ["inputs_from", "outputs_to"])
    @pytest.mark.parametrize("bindings", [[], {" x": "name"}, {"x": "name "}, {"x": {"name": "variable"}}])
    def test_model_validate__rejects_invalid_bindings(
        self, call_config: dict[str, object], field: str, bindings: object
    ) -> None:
        with pytest.raises(ValidationError) as caught:
            RunWorkflowConfig.model_validate({**call_config, field: bindings})

        assert caught.value.errors()[0]["loc"][0] == field


class TestWorkflowInputs:
    @pytest.fixture
    def call(self) -> ArtifactSection:
        x, y = VariableName("x"), VariableName("y")
        meta = WorkflowCallMeta(
            workflow_id=machine_make.ARTIFACT_ID,
            inputs_from={x: y, y: x},
            outputs_to={},
            allowed_transitions=[
                Transition(destination_id=SectionId("next"), field="next_operation_id", inputs_from={})
            ],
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
    @pytest.fixture(autouse=True)
    def workspace(self, tmp_path: Path, default_workspace_config: None) -> Iterator[None]:
        child = tmp_path / "workflows/child.donna.md"
        child.parent.mkdir()
        child.write_text(
            """# Child
```toml donna
id = "entry"
[vars.text]
default = "child"
[vars.summary]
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

    @pytest.mark.parametrize("missing", ["workflow", "next_operation_id"])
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

    @pytest.mark.parametrize(
        ("name", "expected"),
        [("missing.donna.md", "@/workflows/missing.donna.md"), ("../hidden.donna.md", "@/hidden.donna.md")],
    )
    def test_execute_section__requires_a_visible_child(self, tmp_path: Path, name: str, expected: str) -> None:
        (tmp_path / "hidden.donna.md").write_text("# Hidden", encoding="utf-8")
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(task, unit, _caller(name), SectionId("call")).unwrap_err()

        assert isinstance(error, ArtifactNotFound)
        assert error.artifact_id == expected

    def test_execute_section__reports_required_child_input_at_the_call(self, tmp_path: Path) -> None:
        child = tmp_path / "workflows/child.donna.md"
        source = child.read_text(encoding="utf-8")
        child.write_text(source.replace("[contract]", '[vars.x]\n[contract]\ninputs = ["x"]'), encoding="utf-8")
        caller = _caller("./child.donna.md")
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(task, unit, caller, SectionId("call")).unwrap_err()

        assert isinstance(error, RunWorkflowMissingInput)
        assert error.artifact_id == caller.id
        assert error.section_id == "call"
        assert error.workflow_id == "@/workflows/child.donna.md"
        assert error.variable_name == "x"
        assert error.variable_type == "string"

    def test_execute_section__passes_current_workflow_and_local_values_to_the_child(self, tmp_path: Path) -> None:
        child = tmp_path / "workflows/child.donna.md"
        source = child.read_text(encoding="utf-8")
        child.write_text(source.replace("[contract]", '[contract]\ninputs = ["text", "summary"]'), encoding="utf-8")
        caller = _caller(
            "child.donna.md",
            inputs_from={"text": "x", "summary": "label"},
            vars={"label": {}},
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

    def test_validate_operation_transitions__requires_destination_in_caller(self) -> None:
        caller = _caller("./child.donna.md", next_operation_id="finish")

        [error] = validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.section_id == SectionId("call")
        assert error.destination_id == "finish"
        assert error.field == "next_operation_id"

    def test_validate_operation_transitions__rejects_required_local_destination_input(self) -> None:
        caller = _caller("./child.donna.md", required_local=True)

        [error] = validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == "y"
        assert error.field == "next_operation_id"

    def test_execute_section__checks_unassigned_workflow_input_before_start(self) -> None:
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))
        caller = _caller("./child.donna.md")
        assert validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).is_ok()

        result = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call"))

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTransitionSource)
        assert error.variable_name == "x"
        assert error.field == "next_operation_id"

    def test_validate_operation_transitions__rejects_a_local_without_a_value_or_output_binding(self) -> None:
        caller = _caller(
            "./child.donna.md",
            vars={"local": {}},
            next_operation_id={"id": "next", "inputs_from": {"y": "local"}},
        )

        [error] = validate_operation_transitions(caller, caller.get_section(SectionId("call")).unwrap()).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == "y"
        assert error.field == "next_operation_id"

    def test_execute_section__checks_the_child_output_contract_before_start(self) -> None:
        caller = _caller("./child.donna.md", outputs_to={"missing": "x"})
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [error] = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call")).unwrap_err()

        assert isinstance(error, RunWorkflowInvalidOutput)
        assert error.output_name == "missing"
        assert error.variable_name == "x"

    def test_execute_section__saves_the_output_targets_and_transition_on_the_child(self) -> None:
        caller = _caller(
            "./child.donna.md",
            vars={"local": {}},
            outputs_to={"text": "local", "summary": "x"},
            next_operation_id={"id": "next", "inputs_from": {"y": "local"}},
            required_local=True,
        )
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [start] = RunWorkflow().execute_section(machine_make.task(), unit, caller, SectionId("call")).unwrap()

        assert isinstance(start, ChangeStartWorkflow)
        assert isinstance(start.return_to, ReturnToCaller)
        assert start.return_to.caller == unit.visit
        assert start.return_to.outputs_to == {"text": "local", "summary": "x"}
        assert start.return_to.next_operation_id.id == "next"
        assert start.return_to.next_operation_id.inputs_from == {"y": "local"}

    @pytest.mark.parametrize(
        "path", ["./child.donna.md", "@/workflows/child.donna.md", "~/workflows/child.donna.md", "absolute"]
    )
    def test_execute_section__starts_child_at_its_primary_section_and_defers_the_next_visit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        caller = _caller(str(tmp_path / "workflows/child.donna.md") if path == "absolute" else path)
        task = machine_make.task().replace(variables=machine_make.variables(x="parent"))
        unit = machine_make.work_unit(operation_id=make.operation_id("call"))

        [start] = RunWorkflow().execute_section(task, unit, caller, SectionId("call")).unwrap()

        assert isinstance(start, ChangeStartWorkflow)
        assert start.primary_section_id == "@/workflows/child.donna.md:entry"
        assert start.inputs == {}
        assert isinstance(start.return_to, ReturnToCaller)
        assert start.return_to.caller == unit.visit
        assert start.return_to.outputs_to == {}
        assert start.return_to.next_operation_id.id == "next"
        assert start.return_to.next_operation_id.inputs_from == {}
