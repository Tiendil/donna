from llm_tool_cli.core.entities import Identifier


class SectionId(Identifier):
    __slots__ = ()
    extra_chars = ".-"


class VariableName(Identifier):
    __slots__ = ()
    extra_chars = ".-"
