from llm_tool_cli.core.result import Ok, Result, unwrap_to_error

from donna.domain.python_path import PythonPath
from donna.machine.primitives import Primitive, resolve_primitive


class PrimitivesCache:
    __slots__ = ("_cache",)

    def __init__(self) -> None:
        self._cache: dict[PythonPath, Primitive] = {}

    @unwrap_to_error
    def resolve(self, primitive_id: PythonPath) -> Result[Primitive]:
        kind = self._cache.get(primitive_id)
        if kind is None:
            kind = resolve_primitive(primitive_id).unwrap()
            self._cache[primitive_id] = kind
        return Ok(kind)
