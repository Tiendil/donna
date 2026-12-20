import json
import shlex
from collections.abc import Sequence

from llm_tool_cli.core.entities import BaseEntity

from donna.domain.entities import VariableTypeName
from donna.domain.ids import VariableName
from donna.domain.variable_types import StringType


def display_value(variable_type: VariableTypeName, text: str) -> str:
    """Quote strings so empty values, line breaks and surrounding spaces stay visible."""
    return json.dumps(text, ensure_ascii=False) if variable_type == StringType.name else text


class VariableDescription(BaseEntity):
    name: VariableName
    type: VariableTypeName
    description: str | None

    @property
    def placeholder(self) -> str:
        return f"<{self.type}>"

    def description_comment(self) -> str:
        if not self.description:
            return ""
        return f"\n#       {' '.join(self.description.splitlines())}"


class InputDescription(VariableDescription):
    """The text used on omission is absent only for a required input."""

    default: str | None

    @property
    def _value_label(self) -> str:
        return "default"

    def argument(self) -> str:
        assignment = shlex.quote(f"{self.name}={self.placeholder}")
        argument = f"--var {assignment}"
        return argument if self.default is None else f"[{argument}]"

    def guidance(self) -> str:
        if self.default is None:
            annotation = "[required]"
        else:
            value = display_value(self.type, self.default)
            annotation = f"[{self._value_label}: {value}]"
        return annotation + self.description_comment()


def input_instructions(inputs: Sequence[InputDescription]) -> list[str]:
    if not inputs:
        return []
    guide = ["Replace each typed placeholder with a value. Keep each assignment as one shell argument."]
    if any(item.default is not None for item in inputs):
        guide.append(
            "Remove the brackets around optional arguments you supply. "
            "Omit unused arguments and any trailing backslash."
        )
    return guide


def render_command(command: str, inputs: Sequence[InputDescription]) -> str:
    """Append typed assignments and aligned comments to a shell-quoted command."""
    if not inputs:
        return command

    template = " \\\n    ".join([command, *(item.argument() for item in inputs)])
    lines = [template, "", "# Inputs"]
    name_width = max(len(item.name) for item in inputs)
    type_width = max(len(item.placeholder) for item in inputs)
    for item in inputs:
        lines.append(f"#   {item.name:<{name_width}}  {item.placeholder:<{type_width}}  {item.guidance()}")
    return "\n".join(lines)
