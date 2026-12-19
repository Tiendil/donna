from abc import ABC, abstractmethod
from typing import ClassVar

from llm_tool_cli.core.result import Result
from pydantic_core import core_schema


class VariableTypeName(str):
    __slots__ = ()

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: object, handler: object) -> core_schema.CoreSchema:
        return core_schema.no_info_after_validator_function(cls, core_schema.str_schema())


class VariableType[T](ABC):
    """Define a variable type by declaring its name and how it parses and formats values of type T."""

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
