"""Typed operation and workflow calls and their quoted configuration syntax."""

from collections.abc import Mapping
from typing import Annotated

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import FieldValidationError

from donna.domain.entities import VariableTypeName, VariableValue
from donna.domain.ids import SectionId, VariableName


class ChildOutput(BaseEntity):
    """A returned value, distinct from a variable with the same name in the caller."""

    name: VariableName

    def __str__(self) -> str:
        return f"child:{self.name}"


# VariableName serializes via str(), so the structured child output must be matched first.
type BindingSource = ChildOutput | VariableName
type InputBindings = Mapping[VariableName, BindingSource]
type SourceTypes = Mapping[BindingSource, VariableTypeName]
type SourceValues = Mapping[BindingSource, VariableValue[object]]


class OperationCall(BaseEntity):
    id: SectionId
    inputs_from: InputBindings


class WorkflowCall(BaseEntity):
    """The calling artifact supplies the base directory for a relative path."""

    path: str
    inputs_from: InputBindings


def _parse_source(argument: VariableName, source: str) -> BindingSource:
    name = source.removeprefix("child:")
    if not VariableName.validate(name):
        raise ValueError(f"Argument `{argument}` requires a variable name. Invalid source `{source}`.")
    if source.startswith("child:"):
        return ChildOutput(name=VariableName(name))
    return VariableName(name)


def _parse_arguments(arguments: str) -> InputBindings:
    if not arguments:
        return {}
    inputs: dict[VariableName, BindingSource] = {}
    for argument in arguments.removesuffix(",").split(","):
        name, _, source = argument.partition("=")
        if not VariableName.validate(name.strip()) or not source.strip():
            raise ValueError("Use named arguments such as `input=source`.")
        variable = VariableName(name.strip())
        if variable in inputs:
            raise ValueError(f"Argument `{variable}` appears more than once in this call.")
        inputs[variable] = _parse_source(variable, source.strip())
    return inputs


def _parse_call(value: object) -> tuple[str, InputBindings]:
    """Split the final argument list so workflow paths may contain parentheses and commas."""
    if not isinstance(value, str):
        raise ValueError("Use a quoted call such as `name()` or `name(input=source)`.")
    target, _, arguments = value.strip().rpartition("(")
    if not target.strip() or not arguments.endswith(")"):
        raise ValueError("Use a call such as `name()` or `name(input=source)`. Include both parentheses.")
    return target.strip(), _parse_arguments(arguments[:-1].strip())


def _parse_operation_call(value: object) -> OperationCall:
    target, inputs = _parse_call(value)
    section_id = SectionId.parse(target)
    if section_id.is_err():
        raise FieldValidationError(section_id.unwrap_err()[0])
    return OperationCall(id=section_id.unwrap(), inputs_from=inputs)


def _parse_workflow_call(value: object) -> WorkflowCall:
    path, inputs = _parse_call(value)
    if "\x00" in path:
        raise ValueError("A workflow path cannot contain a NUL character.")
    return WorkflowCall(path=path, inputs_from=inputs)


# Only configuration fields require quoted calls. Saved transitions use the structured model.
type QuotedOperationCall = Annotated[OperationCall, pydantic.BeforeValidator(_parse_operation_call)]
type QuotedWorkflowCall = Annotated[WorkflowCall, pydantic.BeforeValidator(_parse_workflow_call)]
