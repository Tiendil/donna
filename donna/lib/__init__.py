"""Shared instances for standard library kind definitions."""

from donna.primitives.artifacts import Workflow
from donna.primitives.directives import GoTo, Include, Path, TaskVariable
from donna.primitives.sections import FinishWorkflow, Output, RequestAction, RunScript, RunWorkflow, Text

workflow = Workflow()
text = Text()
request_action = RequestAction()
finish = FinishWorkflow()
output = Output()
run_script = RunScript()
run_workflow = RunWorkflow()

goto = GoTo(analyze_id="goto")
include = Include(analyze_id="include")
path = Path(analyze_id="path")
task_variable = TaskVariable(analyze_id="task_variable")
