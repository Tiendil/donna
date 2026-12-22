import pytest

from donna.domain.ids import VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.protocol.logic_cells.variables import (
    InputDescription,
    VariableDescription,
    display_value,
    input_instructions,
    render_command,
)


class TestDisplayValue:
    @pytest.mark.parametrize(("text", "expected"), [("", '""'), ('  "π"\n', r'"  \"π\"\n"')])
    def test_quotes_strings_and_preserves_whitespace(self, text: str, expected: str) -> None:
        assert display_value(StringType.name, text) == expected

    def test_keeps_numeric_text_unquoted(self) -> None:
        assert display_value(IntegerType.name, "0") == "0"


class TestVariableDescription:
    def test_placeholder__wraps_the_declared_type_in_angle_brackets(self) -> None:
        item = VariableDescription(name=VariableName("count"), type=IntegerType.name, description=None)

        assert item.placeholder == "<integer>"

    @pytest.mark.parametrize(
        ("description", "comment"),
        [(None, ""), ("", ""), ("First.\r\nLast.", "\n#       First. Last.")],
    )
    def test_description_comment__uses_one_indented_line_when_present(
        self, description: str | None, comment: str
    ) -> None:
        item = VariableDescription(name=VariableName("x"), type=StringType.name, description=description)

        assert item.description_comment() == comment


class TestInputDescription:
    @pytest.mark.parametrize(
        ("default", "argument"),
        [(None, "--var 'text=<string>'"), ("", "[--var 'text=<string>']")],
    )
    def test_argument__brackets_only_optional_assignments(self, default: str | None, argument: str) -> None:
        item = InputDescription(name=VariableName("text"), type=StringType.name, description=None, default=default)

        assert item.argument() == argument

    @pytest.mark.parametrize(
        ("default", "annotation"),
        [(None, "[required]"), ("", '[default: ""]'), ('x\n"y"', r'[default: "x\n\"y\""]')],
    )
    def test_guidance__quotes_string_defaults(self, default: str | None, annotation: str) -> None:
        item = InputDescription(name=VariableName("text"), type=StringType.name, description=None, default=default)

        assert item.guidance() == annotation


class TestInputInstructions:
    def test_no_guidance_without_inputs(self) -> None:
        assert input_instructions([]) == []

    @pytest.mark.parametrize("with_optional", [False, True])
    def test_mentions_brackets_only_for_optional_inputs(self, with_optional: bool) -> None:
        inputs = [InputDescription(name=VariableName("x"), type=StringType.name, description=None, default=None)]
        if with_optional:
            inputs.append(InputDescription(name=VariableName("y"), type=StringType.name, description=None, default=""))

        guide = " ".join(input_instructions(inputs))

        assert "placeholder" in guide
        assert ("brackets" in guide) == with_optional


class TestRenderCommand:
    def test_no_inputs_leaves_the_command_unchanged(self) -> None:
        assert render_command("donna run example.donna.md", []) == "donna run example.donna.md"

    def test_preserves_order_and_aligns_the_input_guidance(self) -> None:
        inputs = [
            InputDescription(name=VariableName("z"), type=IntegerType.name, description=None, default="0"),
            InputDescription(
                name=VariableName("name"), type=StringType.name, description="What to check.", default=None
            ),
        ]

        command = render_command("donna run example.donna.md", inputs)

        assert command.splitlines() == [
            "donna run example.donna.md \\",
            "    [--var 'z=<integer>'] \\",
            "    --var 'name=<string>'",
            "",
            "# Inputs",
            "#   z     <integer>  [default: 0]",
            "#   name  <string>   [required]",
            "#       What to check.",
        ]
