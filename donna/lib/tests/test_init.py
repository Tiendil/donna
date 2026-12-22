import donna.lib as lib
from donna.primitives.artifacts import Workflow
from donna.primitives.directives import GoTo, Include, Path, TaskVariable
from donna.primitives.sections import FinishWorkflow, Hint, Output, RequestAction, RunScript, RunWorkflow, Text


class TestPrimitiveInitialization:
    def test_section_and_artifact_primitives_are_initialized(self) -> None:
        assert isinstance(lib.workflow, Workflow)
        assert isinstance(lib.text, Text)
        assert isinstance(lib.hint, Hint)
        assert isinstance(lib.request_action, RequestAction)
        assert isinstance(lib.finish, FinishWorkflow)
        assert isinstance(lib.output, Output)
        assert isinstance(lib.run_script, RunScript)
        assert isinstance(lib.run_workflow, RunWorkflow)

    def test_directive_primitives_are_initialized(self) -> None:
        assert isinstance(lib.goto, GoTo)
        assert isinstance(lib.include, Include)
        assert isinstance(lib.path, Path)
        assert isinstance(lib.task_variable, TaskVariable)
