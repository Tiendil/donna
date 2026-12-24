import pytest
from pytest_mock import MockerFixture

from donna.context.primitives import PrimitivesCache
from donna.domain.python_path import PythonPath
from donna.machine import errors as machine_errors
from donna.machine.primitives import Primitive
from donna.machine.tests import make as machine_make
from donna.machine.tests.test_primitives import sample_primitive


def _python_path(value: str) -> PythonPath:
    normalized = PythonPath.normalize_raw_value(value)
    assert normalized is not None
    return PythonPath(normalized)


class TestPrimitivesCache:
    def test_resolve__keeps_the_resolved_instance_only_in_its_own_cache(self, mocker: MockerFixture) -> None:
        cache = PrimitivesCache()
        path = machine_make.PRIMITIVE_PATH
        assert cache.resolve(path).unwrap() is sample_primitive

        replacement = Primitive()
        mocker.patch(str(path), new=replacement)

        assert cache.resolve(path).unwrap() is sample_primitive
        assert PrimitivesCache().resolve(path).unwrap() is replacement

    def test_resolve__rejects_path_without_attribute_name(self) -> None:
        result = PrimitivesCache().resolve(_python_path("primitive"))

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.PrimitiveInvalidImportPath)
        assert error.import_path == "primitive"

    def test_resolve__reports_not_importable_module(self) -> None:
        result = PrimitivesCache().resolve(_python_path("donna.machine.tests.missing.sample_primitive"))

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.PrimitiveModuleNotImportable)
        assert error.module_path == "donna.machine.tests.missing"

    def test_resolve__reports_missing_primitive_attribute(self) -> None:
        result = PrimitivesCache().resolve(_python_path("donna.machine.tests.test_primitives.missing_primitive"))

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.PrimitiveNotAvailable)
        assert error.import_path == "donna.machine.tests.test_primitives.missing_primitive"
        assert error.module_path == "donna.machine.tests.test_primitives"

    @pytest.mark.parametrize("path", ["donna.machine.tests.test_primitives.sample_non_primitive", "donna.lib.goto"])
    def test_resolve__rejects_non_primitive_objects(self, path: str) -> None:
        [error] = PrimitivesCache().resolve(_python_path(path)).unwrap_err()

        assert isinstance(error, machine_errors.PrimitiveNotPrimitive)
        assert error.import_path == path
