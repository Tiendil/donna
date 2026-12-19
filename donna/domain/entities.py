from abc import ABC, abstractmethod
from typing import ClassVar

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import FieldValidationError
from llm_tool_cli.core.result import Result
from pydantic_core import InitErrorDetails, core_schema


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
