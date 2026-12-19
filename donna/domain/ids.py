import re
from typing import TypeVar

from llm_tool_cli.core.errors import FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result
from pydantic_core import core_schema

from donna.domain import errors as domain_errors
from donna.domain.id_paths import _pydantic_type_error, _stringify_value

TIdentifier = TypeVar("TIdentifier", bound="Identifier")


class Identifier(str):
    __slots__ = ()

    def __new__(cls, value: str) -> "Identifier":
        if not cls.validate(value):
            raise domain_errors.InvalidIdentifier(details={"value": value})

        return super().__new__(cls, value)

    @classmethod
    def validate(cls, value: object) -> bool:
        return isinstance(value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9._-]*", value) is not None

    @classmethod
    def parse(cls: type[TIdentifier], text: str) -> Result[TIdentifier]:
        if not cls.validate(text):
            error = domain_errors.InvalidIdentifierFormat(id_type=cls.__name__, value=_stringify_value(text))
            return Err([error])

        return Ok(cls(text))

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: object, handler: object
    ) -> core_schema.CoreSchema:  # noqa: CCR001

        def validate(v: object) -> "Identifier":
            if isinstance(v, cls):
                return v

            if not isinstance(v, str):
                raise _pydantic_type_error(cls.__name__, v)

            if not cls.validate(v):
                error = domain_errors.InvalidIdentifierFormat(id_type=cls.__name__, value=v)
                raise FieldValidationError(error)

            return cls(v)

        return core_schema.json_or_python_schema(
            json_schema=core_schema.no_info_after_validator_function(validate, core_schema.str_schema()),
            python_schema=core_schema.no_info_plain_validator_function(validate),
            serialization=core_schema.to_string_ser_schema(),
        )


class SectionId(Identifier):
    __slots__ = ()


class VariableName(Identifier):
    __slots__ = ()
