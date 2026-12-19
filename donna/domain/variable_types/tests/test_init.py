import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.variable_types import (
    BUILTIN_TYPES,
    DateTimeType,
    DateType,
    DecimalType,
    FloatType,
    IntegerType,
    StringType,
)


class TestBuiltinTypes:
    @pytest.mark.parametrize(
        ("name", "implementation"),
        [
            ("string", StringType),
            ("integer", IntegerType),
            ("float", FloatType),
            ("decimal", DecimalType),
            ("date", DateType),
            ("datetime", DateTimeType),
        ],
    )
    def test_selects_shared_instance_by_name(self, name: str, implementation: type[object]) -> None:
        key = VariableTypeName(name)
        selected = BUILTIN_TYPES[key]

        assert isinstance(selected, implementation)
        assert selected.name == key
        assert BUILTIN_TYPES[key] is selected

    def test_rejects_item_assignment(self) -> None:
        key = VariableTypeName("integer")

        with pytest.raises(TypeError):
            BUILTIN_TYPES[key] = BUILTIN_TYPES[key]  # type: ignore[index]
