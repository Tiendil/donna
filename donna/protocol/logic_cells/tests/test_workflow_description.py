import shlex
from pathlib import Path

import pydantic
import pytest
from llm_tool_cli.paths import ProjectConfigPath
from llm_tool_cli.protocol import Protocol
from llm_tool_cli.protocol.output_cells import AutomationOutputCell

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.tests import make
from donna.protocol import InputDescription, VariableDescription, WorkflowDescriptionCell
from donna.protocol.logic_cells.tests.helpers import project


class TestWorkflowDescriptionCell:
    @pytest.fixture
    def cell(self) -> WorkflowDescriptionCell:
        return WorkflowDescriptionCell(
            artifact_id=ArtifactId("@/workflows/Sam's test.donna.md"),
            artifact_kind=make.PRIMITIVE_PATH,
            artifact_title="Workflow",
            description="  Summary.\n",
            config_path=ProjectConfigPath(Path("/Sam's project/custom.toml")),
            inputs=[
                InputDescription(
                    name=VariableName("x"), type=StringType.name, description="What to check.", default=None
                ),
                InputDescription(name=VariableName("count"), type=IntegerType.name, description=None, default="0"),
            ],
            outputs=[
                VariableDescription(name=VariableName("z"), type=StringType.name, description="Report."),
                VariableDescription(name=VariableName("count"), type=IntegerType.name, description=None),
            ],
        )

    def test_model_validate__rejects_journal_delivery(self, cell: WorkflowDescriptionCell) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            WorkflowDescriptionCell.model_validate({**cell.model_dump(), "is_journal": True})

        assert [error["loc"] for error in caught.value.errors()] == [("is_journal",)]

    def test_metadata__describes_the_selected_artifact(self, cell: WorkflowDescriptionCell) -> None:
        assert cell._metadata() == {
            "artifact_id": str(cell.artifact_id),
            "artifact_kind": str(make.PRIMITIVE_PATH),
            "artifact_title": "Workflow",
        }

    @pytest.mark.parametrize("protocol", list(Protocol))
    def test_render__preserves_artifact_metadata(self, cell: WorkflowDescriptionCell, protocol: Protocol) -> None:
        output = project(cell, protocol)

        assert output.kind == "workflow_description"
        assert output.media_type == "text/markdown"
        assert output.meta == cell._metadata()

    def test_render__automation_keeps_the_summary_separate_from_the_contract(
        self, cell: WorkflowDescriptionCell
    ) -> None:
        output = project(cell, Protocol.automation)

        assert isinstance(output, AutomationOutputCell)
        assert output.content == "  Summary.\n"
        assert output.record == {
            "inputs": [
                {"name": "x", "type": "string", "description": "What to check."},
                {"name": "count", "type": "integer", "default": "0"},
            ],
            "outputs": [
                {"name": "z", "type": "string", "description": "Report."},
                {"name": "count", "type": "integer"},
            ],
        }

    @pytest.mark.parametrize("protocol", [Protocol.human, Protocol.llm])
    def test_render__quotes_the_run_command_and_keeps_each_list_in_order(
        self, cell: WorkflowDescriptionCell, protocol: Protocol
    ) -> None:
        output = project(cell, protocol)

        assert isinstance(output.content, str)
        summary, block = output.content.split("```text\n")
        assert "Summary." in summary
        assert "## Run command" in summary
        assert "placeholder" in summary
        assert "brackets" in summary
        assert block.rstrip().endswith("```")
        invocation, guidance = block.split("# Inputs\n")
        assert shlex.split(invocation.replace("\\\n", "")) == [
            "donna",
            "-p",
            protocol.value,
            "--config",
            str(cell.config_path),
            "run",
            str(cell.artifact_id),
            "--var",
            "x=<string>",
            "[--var",
            "count=<integer>]",
        ]
        inputs, outputs = guidance.split("# Outputs\n")
        assert inputs.index("[required]") < inputs.index("[default: 0]")
        assert outputs.splitlines() == ["#   z      <string>", "#       Report.", "#   count  <integer>", "```"]

    @pytest.mark.parametrize("with_outputs", [True, False])
    def test_text__no_inputs_still_shows_a_complete_command(
        self, cell: WorkflowDescriptionCell, with_outputs: bool
    ) -> None:
        cell = cell.replace(description="", inputs=[], outputs=cell.outputs if with_outputs else [])

        content = cell._text(Protocol.llm)

        assert content.startswith("## Run command")
        assert "# Inputs" not in content
        assert ("# Outputs" in content) == with_outputs
        [command] = [line for line in content.splitlines() if line.startswith("donna ")]
        assert shlex.split(command) == [
            "donna",
            "-p",
            "llm",
            "--config",
            str(cell.config_path),
            "run",
            str(cell.artifact_id),
        ]
