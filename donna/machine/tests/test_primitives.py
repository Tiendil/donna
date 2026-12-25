import pytest

from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId
from donna.domain.python_path import PythonPath
from donna.machine import errors as machine_errors
from donna.machine.operations import FsmMode, OperationMeta
from donna.machine.primitives import Primitive, resolve_primitive
from donna.machine.tests import make

sample_primitive = Primitive()
sample_non_primitive = object()


class TestPrimitive:
    def test_supplementary_action_request_cells__defaults_to_no_extra_cells(self) -> None:
        result = sample_primitive.supplementary_action_request_cells(
            make.task(), make.artifact(), make.PRIMARY_SECTION_ID, make.ACTION_REQUEST_ID
        )

        assert result.unwrap() == []

    def test_validate_section__allows_section_by_default(self) -> None:
        result = sample_primitive.validate_section(make.artifact(), make.PRIMARY_SECTION_ID)

        assert result.is_ok()

    def test_execute_section__raises_unsupported_method(self) -> None:
        with pytest.raises(machine_errors.PrimitiveMethodUnsupported) as exception_info:
            sample_primitive.execute_section(make.task(), make.work_unit(), make.artifact(), make.PRIMARY_SECTION_ID)

        error = exception_info.value
        assert error.details == {"primitive_name": "Primitive", "method_name": "execute_section()"}

    def test_describe_control_flow__keeps_the_declared_transition_order(self) -> None:
        transitions = make.goto_transitions(SectionId("retry"), SectionId("done"))
        section = make.artifact_section(meta=OperationMeta(allowed_transitions=transitions))
        artifact = make.artifact([section])

        flow = sample_primitive.describe_control_flow(artifact, section.id).unwrap()

        assert flow is not None
        assert [route.transition for route in flow.routes] == transitions
        assert all(route.condition is None and not route.is_failure for route in flow.routes)

    def test_describe_control_flow__keeps_a_final_operation_without_routes(self) -> None:
        section = make.artifact_section(meta=OperationMeta(fsm_mode=FsmMode.final, allowed_transitions=[]))
        artifact = make.artifact([section])

        flow = sample_primitive.describe_control_flow(artifact, section.id).unwrap()

        assert flow is not None
        assert flow.routes == []


class TestResolvePrimitive:
    def test_success_from_python_path(self) -> None:
        result = resolve_primitive(make.PRIMITIVE_PATH)

        assert result.is_ok()
        assert result.unwrap() == sample_primitive

    def test_invalid_import_path_without_attribute_name(self) -> None:
        result = resolve_primitive(PythonPath(NormalizedRawIdPath("primitive")))

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.PrimitiveInvalidImportPath)
        assert error.import_path == "primitive"

    def test_module_not_importable(self) -> None:
        result = resolve_primitive(PythonPath(NormalizedRawIdPath("donna.machine.tests.missing.sample_primitive")))

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.PrimitiveModuleNotImportable)
        assert error.module_path == "donna.machine.tests.missing"

    def test_primitive_not_available(self) -> None:
        result = resolve_primitive(
            PythonPath(NormalizedRawIdPath("donna.machine.tests.test_primitives.missing_primitive"))
        )

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.PrimitiveNotAvailable)
        assert error.import_path == "donna.machine.tests.test_primitives.missing_primitive"
        assert error.module_path == "donna.machine.tests.test_primitives"

    @pytest.mark.parametrize("path", ["donna.machine.tests.test_primitives.sample_non_primitive", "donna.lib.goto"])
    def test_rejects_non_primitive_objects(self, path: str) -> None:
        [error] = resolve_primitive(PythonPath(NormalizedRawIdPath(path))).unwrap_err()

        assert isinstance(error, machine_errors.PrimitiveNotPrimitive)
        assert error.import_path == path
