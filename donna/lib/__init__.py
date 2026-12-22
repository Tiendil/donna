"""Shared instances for standard library kind definitions."""

from donna.primitives.artifacts import Workflow
from donna.primitives.directives import GoTo, Include, Path, TaskVariable
from donna.primitives.sections import FinishWorkflow, Hint, Output, RequestAction, RunScript, RunWorkflow, Text

workflow = Workflow()
text = Text()
hint = Hint()
request_action = RequestAction()
finish = FinishWorkflow()
output = Output()
run_script = RunScript()
run_workflow = RunWorkflow()

goto = GoTo()
include = Include()
path = Path()
task_variable = TaskVariable()
