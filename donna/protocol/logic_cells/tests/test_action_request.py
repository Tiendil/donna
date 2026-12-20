import shlex
from pathlib import Path

import pydantic
import pytest
from llm_tool_cli.paths import ProjectConfigPath
from llm_tool_cli.protocol import Protocol
from llm_tool_cli.protocol.output_cells import AutomationOutputCell

from donna.domain.artifact_ids import ArtifactSectionId
from donna.domain.ids import VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.tests import make
from donna.protocol import ActionInput, ActionRequestCell, ActionTransition
from donna.protocol.logic_cells.tests.helpers import project


class TestActionInput:
    def test_placeholder__wraps_the_declared_type_in_angle_brackets(self) -> None:
        item = ActionInput(
            name=VariableName("count"), type=IntegerType.name, description=None, default="0", is_local=False
        )

        assert item.placeholder == "<integer>"

    @pytest.mark.parametrize(
        ("default", "argument"),
        [(None, "--var 'text=<string>'"), ("", "[--var 'text=<string>']")],
    )
    def test_argument__brackets_only_optional_assignments(self, default: str | None, argument: str) -> None:
        item = ActionInput(
            name=VariableName("text"), type=StringType.name, description=None, default=default, is_local=True
        )

        assert item.argument() == argument

    @pytest.mark.parametrize(
        ("default", "is_local", "annotation"),
        [(None, False, "[required]"), ("", True, '[default: ""]'), ('x\n"y"', False, r'[current: "x\n\"y\""]')],
    )
    def test_guidance__puts_the_description_in_one_indented_comment_after_the_annotation(
        self, default: str | None, is_local: bool, annotation: str
    ) -> None:
        item = ActionInput(
            name=VariableName("text"),
            type=StringType.name,
            description="First.\r\nLast.",
            default=default,
            is_local=is_local,
        )

        assert item.guidance().splitlines() == [annotation, "#       First. Last."]


class TestActionTransition:
    def test_render_command__no_inputs_needs_no_continuation_or_guidance(self) -> None:
        transition = ActionTransition(next_operation=make.SECONDARY_OPERATION_ID, inputs=[])

        rendered = transition.render_command("donna complete-action-request AR-3-d")

        assert rendered.splitlines() == [
            "### next",
            "",
            "donna complete-action-request AR-3-d @/workflows/test.donna.md:next",
        ]

    def test_render_command__keeps_the_argument_and_explanation_in_destination_order(self) -> None:
        inputs = [
            ActionInput(name=VariableName("z"), type=IntegerType.name, default="0", is_local=True, description=None),
            ActionInput(name=VariableName("a"), type=StringType.name, default=None, is_local=True, description=None),
        ]
        transition = ActionTransition(next_operation=make.SECONDARY_OPERATION_ID, inputs=inputs)

        rendered = transition.render_command("donna complete-action-request AR-3-d")

        assert rendered.index("[--var 'z=<integer>']") < rendered.index("--var 'a=<string>'")
        assert rendered.splitlines()[-4:] == [
            "",
            "# Inputs",
            "#   z  <integer>  [default: 0]",
            "#   a  <string>   [required]",
        ]


class TestActionRequestCell:
    @pytest.fixture
    def cell(self) -> ActionRequestCell:
        return ActionRequestCell(
            action_request_id=make.ACTION_REQUEST_ID,
            request="  Choose next or done.\n",
            config_path=ProjectConfigPath(Path("/Sam's project/donna.toml")),
            transitions=[
                ActionTransition(
                    next_operation=ArtifactSectionId("@/workflows/Sam's test.donna.md:next"),
                    inputs=[
                        ActionInput(
                            name=VariableName("text"),
                            type=StringType.name,
                            description="What happened?",
                            default=None,
                            is_local=False,
                        ),
                        ActionInput(
                            name=VariableName("count"),
                            type=IntegerType.name,
                            description=None,
                            default="0",
                            is_local=False,
                        ),
                        ActionInput(
                            name=VariableName("suffix"),
                            type=StringType.name,
                            description="Text to append.",
                            default="",
                            is_local=True,
                        ),
                    ],
                ),
                ActionTransition(next_operation=ArtifactSectionId("@/workflows/Sam's test.donna.md:done"), inputs=[]),
            ],
        )

    def test_model_validate__rejects_journal_delivery(self, cell: ActionRequestCell) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            ActionRequestCell.model_validate(
                {**cell.model_dump(), "transitions": cell.transitions, "is_journal": True}
            )

        assert [error["loc"] for error in caught.value.errors()] == [("is_journal",)]

    def test_instructions__preserves_whitespace_in_saved_text(self, cell: ActionRequestCell) -> None:
        assert cell._instructions().endswith("\n\n  Choose next or done.\n")

    @pytest.mark.parametrize("required", [False, True])
    def test_text__omits_optional_argument_help_when_no_input_can_be_omitted(
        self, cell: ActionRequestCell, required: bool
    ) -> None:
        first, last = cell.transitions
        transition = first.replace(inputs=first.inputs[:1]) if required else last

        content = cell.replace(transitions=[transition])._text(Protocol.llm)

        assert "brackets" not in content
        assert ("placeholder" in content) == required
        assert ("--var " in content) == required
        assert ("# Inputs" in content) == required

    def test_text__aligns_inputs_separately_for_each_destination(self, cell: ActionRequestCell) -> None:
        first, last = cell.transitions
        last = last.replace(inputs=first.inputs[:1])

        content = cell.replace(transitions=[first, last])._text(Protocol.llm)

        before, after = content.split("### done")
        assert "#   text    <string>   [required]" in before
        assert "#   text  <string>  [required]" in after

    def test_render__automation_keeps_request_text_and_adds_ordered_transitions(self, cell: ActionRequestCell) -> None:
        output = project(cell, Protocol.automation)

        assert output.kind == "action_request"
        assert output.media_type == "text/markdown"
        assert output.content == (
            "**This is an action request for the agent. You MUST follow the instructions below.**\n\n"
            "  Choose next or done.\n"
        )
        assert output.meta == {"action_request_id": str(make.ACTION_REQUEST_ID)}
        assert isinstance(output, AutomationOutputCell)
        assert output.record == {
            "transitions": [
                {
                    "next_operation": "@/workflows/Sam's test.donna.md:next",
                    "inputs": [
                        {"name": "text", "type": "string", "description": "What happened?"},
                        {"name": "count", "type": "integer", "default": "0"},
                        {"name": "suffix", "type": "string", "description": "Text to append.", "default": ""},
                    ],
                },
                {"next_operation": "@/workflows/Sam's test.donna.md:done", "inputs": []},
            ],
        }

    @pytest.mark.parametrize("protocol", [Protocol.human, Protocol.llm])
    def test_render__shows_one_completion_block_with_shell_quoted_commands(
        self, cell: ActionRequestCell, protocol: Protocol
    ) -> None:
        output = project(cell, protocol)

        assert output.kind == "action_request"
        assert output.media_type == "text/markdown"
        assert output.meta == {"action_request_id": str(make.ACTION_REQUEST_ID)}
        assert isinstance(output.content, str)
        instructions, block = output.content.split("```text\n")
        assert "  Choose next or done.\n" in instructions
        assert "## Complete the action request" in instructions
        assert "complete-action-request" not in instructions
        assert block.rstrip().endswith("```")
        assert block.index("### next") < block.index("### done")
        commands = [line for line in block.replace("\\\n", "").splitlines() if line.startswith("donna ")]
        first, second = commands
        common = [
            "donna",
            "-p",
            protocol.value,
            "--config",
            str(cell.config_path),
            "complete-action-request",
            str(make.ACTION_REQUEST_ID),
        ]
        assert shlex.split(first) == [
            *common,
            "@/workflows/Sam's test.donna.md:next",
            "--var",
            "text=<string>",
            "[--var",
            "count=<integer>]",
            "[--var",
            "suffix=<string>]",
        ]
        assert "--var 'text=<string>'" in first
        assert "[--var 'count=<integer>']" in first
        assert "[--var 'suffix=<string>']" in first
        assert shlex.split(second) == [*common, "@/workflows/Sam's test.donna.md:done"]
        _, inputs = block.split("# Inputs\n")
        assert inputs.split("### done")[0].splitlines() == [
            "#   text    <string>   [required]",
            "#       What happened?",
            "#   count   <integer>  [current: 0]",
            '#   suffix  <string>   [default: ""]',
            "#       Text to append.",
            "",
        ]
