from llm_tool_cli.core.entities import CheckedId


class WorkUnitId(CheckedId):
    __slots__ = ()
    prefix = "WU"


class ActionRequestId(CheckedId):
    __slots__ = ()
    prefix = "AR"


class TaskId(CheckedId):
    __slots__ = ()
    prefix = "T"
