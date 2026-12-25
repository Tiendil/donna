import pytest
from llm_tool_cli.config.tests.fixtures import project_settings

from donna.context.tests import make as context_make
from donna.diagram.entities import Diagram, Edge, EdgeKind, Endpoint, WorkflowDiagramOptions
from donna.diagram.workflow import workflow_diagram
from donna.machine.caches import caches
from donna.machine.templates import RENDER_CONTEXT_VIEW
from donna.workspaces.artifacts import render_markdown_artifact
from donna.workspaces.tests import make
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config", "project_settings"]


@pytest.mark.usefixtures("project_settings", "default_workspace_config")
class TestWorkflowDiagram:
    @pytest.fixture
    def diagram(self) -> Diagram:
        source = b"""# Publish
```toml donna
vars.report.type = "string"
```

## Review
```toml donna
id = "review"
kind = "donna.lib.request_action"
vars.problem = { type = "string", default = "" }
contract.inputs = ["problem"]
diagram.choices.check = "Run checks"
```
{{ donna.lib.goto("check") }} {{ donna.lib.goto("done") }}

## Check
```toml donna
id = "check"
kind = "donna.lib.run_script"
capture.report = "stdout"
on_success = "done()"
on_failure = "review(problem=stderr)"
on_exit."-2" = "review()"
```
```sh donna script
true
```

## Done
```toml donna
id = "done"
kind = "donna.lib.finish"
```
"""
        options = WorkflowDiagramOptions(depth=0, ids=False, bindings=True, hints=False, notes=False)
        with caches.scope(context_make.caches()):
            artifact = render_markdown_artifact(make.ARTIFACT_ID, source, RENDER_CONTEXT_VIEW).unwrap()
            return workflow_diagram(artifact, options).unwrap()

    def test_marks_only_the_workflow_entry_and_final_operation_as_endpoints(self, diagram: Diagram) -> None:
        assert [node.endpoint for node in diagram.nodes] == [Endpoint.start, None, None, Endpoint.finish]

    def test_labels_only_the_named_choice(self, diagram: Diagram) -> None:
        _, review, check, done = diagram.nodes

        assert [edge for edge in diagram.edges if edge.source == review.id] == [
            Edge(source=review.id, target=check.id, kind=EdgeKind.sequence, label="Run checks"),
            Edge(source=review.id, target=done.id, kind=EdgeKind.sequence, label=""),
        ]

    def test_distinguishes_script_outcomes_that_share_a_destination(self, diagram: Diagram) -> None:
        _, review, check, done = diagram.nodes
        capture = "stdout → report"

        assert [edge for edge in diagram.edges if edge.source == check.id] == [
            Edge(source=check.id, target=done.id, kind=EdgeKind.sequence, label="Success", bindings=(capture,)),
            Edge(
                source=check.id,
                target=review.id,
                kind=EdgeKind.failure,
                label="Failure",
                bindings=(capture, "stderr → problem"),
            ),
            Edge(source=check.id, target=review.id, kind=EdgeKind.failure, label="Exit -2", bindings=(capture,)),
        ]
