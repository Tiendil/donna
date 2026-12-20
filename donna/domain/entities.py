import builtins
from abc import ABC, abstractmethod
from typing import Annotated, ClassVar, NewType, Self

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import FieldValidationError
from llm_tool_cli.core.result import Result
from pydantic_core import InitErrorDetails, core_schema

WorkflowDepth = NewType("WorkflowDepth", Annotated[int, pydantic.Field(strict=True, gt=0)])


class VariableTypeName(str):
    __slots__ = ()

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: object, handler: object) -> core_schema.CoreSchema:
        return core_schema.no_info_after_validator_function(cls, core_schema.str_schema())


class VariableType[T](ABC):
    """Define a variable type by declaring its name and how it parses and formats values of type T.

    Implementations must reject None and boolean defaults. Both parsers must
    produce values of type T on success. None and booleans are never valid
    variable values.
    """

    __slots__ = ()
    name: ClassVar[VariableTypeName]

    @abstractmethod
    def parse_default(self, value: object) -> Result[T]:
        """Check the default's input type and convert it to the declared variable type."""

    @abstractmethod
    def parse_text(self, text: str) -> Result[T]:
        """Parse external text supplied by a caller or captured from a script."""

    @abstractmethod
    def format_text(self, value: T) -> str:
        """Return the external text representation of an already valid value."""

    def serialize(self, value: T) -> str:
        """Encode a parsed value for storage. Override when external text would lose information."""
        return self.format_text(value)

    def deserialize(self, text: str) -> Result[T]:
        """Recover the original value from serialize(), including its type and precision."""
        return self.parse_text(text)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, VariableType):
            return NotImplemented
        return self.name == other.name

    def __hash__(self) -> int:
        return hash(self.name)

    def __deepcopy__(self, memo: dict[int, object]) -> Self:
        # A variable type is a shared definition, even when copying the values of a visit.
        return self


class VariableValue[T](BaseEntity):
    """Pair a resolved variable type with a value already parsed by that type.

    Python callers supply the native value. JSON stores the type name and its
    serialized text so a session can be restored without loading the workflow.
    Session variables must use a type registered in BUILTIN_TYPES.
    """

    model_config = pydantic.ConfigDict(arbitrary_types_allowed=True, strict=True)

    type: VariableType[T]
    value: T

    @staticmethod
    def from_builtin[U](variable_type: builtins.type[VariableType[U]], value: U) -> "VariableValue[object]":
        """Pair a native value with its registered type for a mapping of mixed variables."""
        from donna.domain.variable_types import BUILTIN_TYPES

        return VariableValue[object].model_validate({"type": BUILTIN_TYPES[variable_type.name], "value": value})

    @pydantic.model_serializer(when_used="json")
    def serialize(self) -> dict[str, str]:
        return {"type": self.type.name, "value": self.type.serialize(self.value)}

    @pydantic.model_validator(mode="before")
    @classmethod
    def deserialize(cls, data: object) -> object:
        if not isinstance(data, dict) or not isinstance(data.get("type"), str):
            return data

        from donna.domain.variable_types import BUILTIN_TYPES

        name = VariableTypeName(data["type"])
        variable_type = BUILTIN_TYPES.get(name)
        if variable_type is None:
            raise ValueError(f"Unknown variable type `{name}`.")

        text = data.get("value")
        if not isinstance(text, str):
            raise ValueError("A serialized variable value must be a string.")
        result = variable_type.deserialize(text)
        if result.is_err():
            raise FieldValidationError(result.unwrap_err()[0])
        return {**data, "type": variable_type, "value": result.unwrap()}


class VariableDeclaration[T](BaseEntity):
    """Keep the resolved type and the default it parsed, if one was supplied.

    Match T to the resolved VariableType[T]. The declaration stores the
    parser's result without further conversion.

    Supply defaults in the form accepted by the variable type. Use model_validate
    when the raw default and the parsed value have different Python types.

        rule = BUILTIN_TYPES[DecimalType.name]
        amount = VariableDeclaration[Decimal].model_validate({"type": rule, "default": "12.3400"})
    """

    model_config = pydantic.ConfigDict(arbitrary_types_allowed=True)

    type: VariableType[T]
    description: str | None = None
    # Omission means no default. An explicit None must still go through the type's parser.
    default: T | None = pydantic.Field(default=None, validate_default=False)

    @pydantic.field_validator("default", mode="plain")
    @classmethod
    def parse_default(cls, value: object, info: pydantic.ValidationInfo[object]) -> T | None:
        variable_type: VariableType[T] | None = info.data.get("type")
        if variable_type is None:
            # The type field already has a validation error.
            return None

        result = variable_type.parse_default(value)
        if result.is_err():
            raise pydantic.ValidationError.from_exception_data(
                cls.__name__,
                [
                    InitErrorDetails(type="value_error", input=value, ctx={"error": FieldValidationError(error)})
                    for error in result.unwrap_err()
                ],
            )
        return result.unwrap()
