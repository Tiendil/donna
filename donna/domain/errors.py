from typing import ClassVar

from donna.core import errors as core_errors
from donna.domain.entities import VariableTypeName


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.domain."""


class EnvironmentError(core_errors.EnvironmentError):
    """Base class for environment errors in donna.domain."""


class InvalidInternalId(InternalError):
    message_template: ClassVar[str] = "Invalid InternalId: '{value}'."


class InvalidIdentifier(InternalError):
    message_template: ClassVar[str] = "Invalid identifier: '{value}'."


class InvalidIdPath(InternalError):
    message_template: ClassVar[str] = "Invalid {id_type}: '{value}'."


class InvalidIdentifierFormat(EnvironmentError):
    code: str = "donna.domain.invalid_identifier_format"
    message: str = "Invalid {error.id_type} '{error.value}'."
    ways_to_fix: list[str] = [
        "Start with an ASCII letter or underscore. "
        "Use only ASCII letters, digits, underscores, dots or hyphens after that.",
    ]
    id_type: str
    value: str


class InvalidIdFormat(EnvironmentError):
    code: str = "donna.domain.invalid_id_format"
    message: str = "Invalid {error.id_type}: '{error.value}'."
    ways_to_fix: list[str] = [
        "Ensure the value uses the expected format for {error.id_type}.",
    ]
    id_type: str
    value: str


class InvalidVariableDefault(EnvironmentError):
    code: str = "donna.domain.invalid_variable_default"
    message: str = "Invalid default for a variable of type `{error.variable_type}`."
    ways_to_fix: list[str] = ["Use {error.expected} as the default."]
    variable_type: VariableTypeName
    expected: str


class InvalidVariableText(EnvironmentError):
    code: str = "donna.domain.invalid_variable_text"
    message: str = "Invalid text for a variable of type `{error.variable_type}`."
    ways_to_fix: list[str] = ["Supply {error.expected}."]
    variable_type: VariableTypeName
    expected: str
