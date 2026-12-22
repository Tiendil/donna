import json
import pathlib

import pytest
from llm_tool_cli.protocol.tests.helpers import cell_payloads

from donna.cli.tests import helpers
from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId
from donna.domain.ids import SectionId, VariableName
from donna.machine.errors import UnassignedTaskVariable, UndeclaredTaskVariable
from donna.workspaces.errors import ArtifactNotFound


def _session_cells(stdout: str) -> list[dict[str, object]]:
    return cell_payloads([record for record in helpers.json_lines(stdout) if "content" in record])


class TestNewSession:
    @pytest.mark.parametrize("protocol", ["llm", "automation"])
    def test_creates_fresh_session_state(self, tmp_path: pathlib.Path, protocol: str) -> None:
        config_path = helpers.write_config(tmp_path)

        result = helpers.invoke(["--config", str(config_path), "-p", protocol, "new-session"])

        assert result.exit_code == 0
        assert not result.stderr
        if protocol == "automation":
            records = helpers.json_lines(result.stdout)
            success_records = [record for record in records if record.get("type") == "operation_succeeded"]
            assert len(success_records) == 1
            assert success_records[0]["content"] == "Created new session state."
        else:
            assert "kind=operation_succeeded" in result.stdout
            assert "type=operation_succeeded" in result.stdout
        assert (tmp_path / ".session" / "donna" / "state.json").is_file()


class TestStatus:
    def test_reports_new_session_status(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)

        result = helpers.invoke(["--config", str(config_path), "-p", "llm", "status"])

        assert result.exit_code == 0
        assert "kind=session_state_status" in result.output
        assert "tasks=0" in result.output
        assert "queued_work_units=0" in result.output
        assert "pending_action_requests=0" in result.output
        assert "This is a new session" in result.output


class TestContinue:
    def test_repairs_a_missing_script_input_before_the_first_launch(self, tmp_path: pathlib.Path) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        path = tmp_path / "workflows/script.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Script inputs
```toml donna
[vars.x]
type = "integer"
default = 42
[vars.y]
type = "string"
```

## Run
```toml donna
id = "start"
kind = "donna.lib.run_script"
arguments = ["$x", "--label", "$y"]
env = { LABEL = "y" }
on_success = "finish()"
on_failure = "finish()"
```
```sh donna script
#!/bin/sh
printf '[%s]' "$@" "$LABEL" >> attempts
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
Done.
""",
            encoding="utf-8",
        )
        attempts = tmp_path / "attempts"
        validated = helpers.invoke([*options, "validate", str(path)])
        assert validated.exit_code == 0, validated.exception

        failed = helpers.invoke([*options, "run", str(path)])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.run_script_unassigned_input"
        assert error["section_id"] == "start"
        assert error["field"] == "arguments[2]"
        assert error["variable_name"] == "y"
        assert not attempts.exists()

        resumed = helpers.invoke([*options, "continue", "--var", "y=hello world"])

        assert resumed.exit_code == 0, resumed.exception
        assert attempts.read_bytes() == b"[42][--label][hello world][hello world]"
        _, idle = _session_cells(resumed.stdout)
        assert idle["tasks"] == idle["queued_work_units"] == 0

    @pytest.fixture
    def failed_visit(self, tmp_path: pathlib.Path) -> tuple[list[str], pathlib.Path]:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        path = tmp_path / "workflows/retry.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Retry
```toml donna
start = "show(copy=label)"
[vars.label]
type = "string"
default = "original"
[vars.number]
type = "integer"
```

## Show
```toml donna
id = "show"
kind = "donna.lib.output"
next = "finish()"
[vars.copy]
type = "string"
[vars.count]
type = "integer"
default = 1
[contract]
inputs = ["copy"]
```
{{ donna.lib.task_variable("copy") }} {{ donna.lib.task_variable("label") }} {{ donna.lib.task_variable("count") }}

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
[contract]
inputs = ["number"]
```
Received {{ donna.lib.task_variable("number") }}.
""",
            encoding="utf-8",
        )
        failed = helpers.invoke([*options, "run", str(path)])
        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.unassigned_transition_source"
        assert "donna continue --var number=" in str(error["content"])
        return [*options, "continue"], tmp_path / ".session/donna/state.json"

    def test_keeps_accepted_assignments_across_failures_without_repeating_entry(
        self, failed_visit: tuple[list[str], pathlib.Path]
    ) -> None:
        command, state = failed_visit
        [visit] = json.loads(state.read_bytes())["work_units"]

        repeated = helpers.invoke([*command, "--var", "label=a=b", "--var", "count=+000"])

        assert repeated.exit_code == 3, repeated.exception
        [error] = _session_cells(repeated.stdout)
        assert error["code"] == "donna.workflows.unassigned_transition_source"
        saved = json.loads(state.read_bytes())
        assert saved["tasks"][0]["variables"] == {"label": {"type": "string", "value": "a=b"}}
        [retry] = saved["work_units"]
        assert retry["id"] == visit["id"]
        assert retry["awaiting_retry"]
        assert retry["visit"]["variables"] == {
            "copy": {"type": "string", "value": "original"},
            "count": {"type": "integer", "value": "0"},
        }

        resumed = helpers.invoke([*command, "--var", "number=+0042"])

        assert resumed.exit_code == 0, resumed.exception
        shown, finished, status = _session_cells(resumed.stdout)
        assert shown["content"] == "original a=b 0\n"
        assert finished["content"] == "Received 42.\n"
        assert status["tasks"] == status["queued_work_units"] == 0

    @pytest.mark.parametrize(
        ("invalid", "exit_code", "code"),
        [
            ("count", 1, "invalid_arguments"),
            ("label=again", 1, "invalid_arguments"),
            ("unknown=1", 3, "donna.workflows.undeclared_retry_variable"),
            ("number=", 3, "donna.workflows.invalid_operation_input_value"),
        ],
    )
    def test_rejects_the_whole_submission_without_running_the_visit(
        self, failed_visit: tuple[list[str], pathlib.Path], invalid: str, exit_code: int, code: str
    ) -> None:
        command, state = failed_visit
        before = state.read_bytes()

        result = helpers.invoke([*command, "--var", "label=changed", "--var", invalid])

        assert result.exit_code == exit_code, result.exception
        assert not result.stderr
        [error] = cell_payloads(helpers.json_lines(result.stdout))
        assert error["code"] == code
        assert "--var" in str(error["content"])
        if exit_code == 3:
            assert error["operation_id"] == "@/workflows/retry.donna.md:show"
            assert error["variable_name"] == invalid.partition("=")[0]
            assert "complete-action-request" not in str(error["content"])
        assert state.read_bytes() == before

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_rejects_assignments_without_creating_a_session(self, tmp_path: pathlib.Path, protocol: str) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", protocol]

        result = helpers.invoke([*options, "continue", "--var", "x=1"])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        if protocol == "automation":
            [error] = cell_payloads(helpers.json_lines(result.stdout))
            assert error["code"] == "donna.machine.no_pending_retry"
        assert "--var" in result.stdout
        assert not (tmp_path / ".session/donna/state.json").exists()

    @pytest.mark.parametrize("finish_via", ["run", "continue"])
    def test_finishing_a_nested_run_leaves_the_failed_parent_waiting(
        self, tmp_path: pathlib.Path, finish_via: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        path = tmp_path / "workflows/retry.donna.md"
        path.parent.mkdir()
        path.write_text(
            r"""# Retry
```toml donna
[vars.x]
type = "string"
```

## Capture
```toml donna
id = "capture"
kind = "donna.lib.run_script"
capture.x = "stdout"
on_success = "finish()"
on_failure = "finish()"
```
```sh donna script
#!/bin/sh
printf x >> attempts
[ -f ready ] || printf '\377'
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
Done.
""",
            encoding="utf-8",
        )
        run = [*options, "run", str(path)]
        state = tmp_path / ".session/donna/state.json"
        attempts = tmp_path / "attempts"
        failed = helpers.invoke(run)
        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.run_script_output_decode_failed"
        [parent] = json.loads(state.read_bytes())["work_units"]
        if finish_via == "continue":
            child = helpers.invoke(run)
            assert child.exit_code == 3, child.exception
        (tmp_path / "ready").touch()
        previous = attempts.read_bytes()

        finished = helpers.invoke(run if finish_via == "run" else [*options, "continue"])

        assert finished.exit_code == 0, finished.exception
        assert attempts.read_bytes() == previous + b"x"
        assert parent["awaiting_retry"]
        assert json.loads(state.read_bytes())["work_units"] == [parent]
        message, status = _session_cells(finished.stdout)
        assert message["content"] == "Done.\n"
        assert status["can_continue"]
        assert status["failed_operation_id"] == "@/workflows/retry.donna.md:capture"

        resumed = helpers.invoke([*options, "continue"])

        assert resumed.exit_code == 0, resumed.exception
        assert attempts.read_bytes() == previous + b"xx"
        _, idle = _session_cells(resumed.stdout)
        assert idle["tasks"] == idle["queued_work_units"] == 0
        assert "failed_operation_id" not in idle


class TestRun:
    @pytest.fixture
    def caller(self, tmp_path: pathlib.Path) -> pathlib.Path:
        path = tmp_path / "workflows/nested/parent.donna.md"
        path.parent.mkdir(parents=True)
        path.write_text(
            """# Parent
```toml donna
[vars.x]
type = "string"
default = "parent"
[contract]
outputs = ["x"]
```

## Call
```toml donna
id = "call"
kind = "donna.lib.run_workflow"
child = "../child.donna.md()"
next = "after()"
```

## After
```toml donna
id = "after"
kind = "donna.lib.finish"
```
Finished {{ donna.lib.task_variable("x") }}.
""",
            encoding="utf-8",
        )
        return path

    @pytest.fixture
    def action_child(self, tmp_path: pathlib.Path) -> None:
        (tmp_path / "workflows").mkdir(exist_ok=True)
        (tmp_path / "workflows/child.donna.md").write_text(
            """# Child
```toml donna
[vars.x]
type = "string"
default = "child"
[vars.count]
type = "integer"
default = 0
[contract]
inputs = ["x"]
outputs = ["x", "count"]
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
```
Choose {{ donna.lib.goto("finish") }}.

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
Finished {{ donna.lib.task_variable("x") }}.
""",
            encoding="utf-8",
        )

    @pytest.mark.usefixtures("action_child")
    def test_reference_title_offers_a_completion_before_the_next_inline_choice(self, tmp_path: pathlib.Path) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        path = tmp_path / "workflows/child.donna.md"
        source = path.read_text(encoding="utf-8")
        choices = """Use [the guide][route] or {{ donna.lib.goto("ask") }}.

[route]: https://example.com "Choose {{ donna.lib.goto('finish') }}"
"""
        path.write_text(source.replace('Choose {{ donna.lib.goto("finish") }}.', choices), encoding="utf-8")

        started = helpers.invoke([*options, "run", str(path)])

        assert started.exit_code == 0, started.exception
        _, request = _session_cells(started.stdout)
        finish = "@/workflows/child.donna.md:finish"
        assert request["transitions"] == [
            {"next_operation": finish, "inputs": []},
            {"next_operation": "@/workflows/child.donna.md:ask", "inputs": []},
        ]

        completed = helpers.invoke([*options, "complete-action-request", str(request["action_request_id"]), finish])

        assert completed.exit_code == 0, completed.exception
        message, _, status = _session_cells(completed.stdout)
        assert message["content"] == "Finished child.\n"
        assert status["tasks"] == status["pending_action_requests"] == 0

    @pytest.mark.usefixtures("action_child")
    def test_run_workflow_waits_for_child_action_and_returns_only_parent_outputs(
        self, tmp_path: pathlib.Path, caller: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]

        started = helpers.invoke([*options, "run", str(caller)])

        assert started.exit_code == 0, started.exception
        status, request = _session_cells(started.stdout)
        assert status["tasks"] == 2
        assert status["queued_work_units"] == 0
        assert status["pending_action_requests"] == 1
        assert not status["can_continue"]
        finish = "@/workflows/child.donna.md:finish"
        assert request["transitions"] == [{"next_operation": finish, "inputs": []}]

        resumed = helpers.invoke([*options, "complete-action-request", str(request["action_request_id"]), finish])

        assert resumed.exit_code == 0, resumed.exception
        child, parent, result, idle = _session_cells(resumed.stdout)
        assert [child["content"], parent["content"]] == ["Finished child.\n", "Finished parent.\n"]
        assert result["type"] == "workflow_result"
        assert result["outputs"] == {"x": {"type": "string", "value": "parent"}}
        assert idle["tasks"] == idle["queued_work_units"] == idle["pending_action_requests"] == 0

    def test_run_workflow_passes_the_current_value_to_the_child_and_the_returned_value_to_the_next_visit(
        self, tmp_path: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        caller = tmp_path / "workflows/parent.donna.md"
        caller.parent.mkdir()
        caller.write_text(
            """# Parent
```toml donna
[vars.y]
type = "integer"
[contract]
inputs = ["y"]
outputs = ["y"]
```

## Call
```toml donna
id = "call"
kind = "donna.lib.run_workflow"
child = "./child.donna.md(x=y)"
capture.y = "x"
next = '''after(
    z = y,
    direct = child:x,
)'''
```

## After
```toml donna
id = "after"
kind = "donna.lib.finish"
[vars.z]
type = "integer"
[vars.direct]
type = "integer"
[contract]
inputs = ["z", "direct"]
```
Received {{ donna.lib.task_variable("z") }} and {{ donna.lib.task_variable("direct") }}.
""",
            encoding="utf-8",
        )
        caller.with_name("child.donna.md").write_text(
            """# Child
```toml donna
[vars.x]
type = "integer"
[vars.label]
type = "string"
default = "Original"
[contract]
inputs = ["x", "label"]
outputs = ["x"]
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
```
{{ donna.lib.task_variable("label") }} {{ donna.lib.task_variable("x") }}. Choose {{ donna.lib.goto("finish") }}.

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
[contract]
inputs = ["x"]
```
Done.
""",
            encoding="utf-8",
        )

        started = helpers.invoke([*options, "run", str(caller), "--var", "y=+000"])

        assert started.exit_code == 0, started.exception
        _, request = _session_cells(started.stdout)
        assert "Original 0." in str(request["content"])
        finish = "@/workflows/child.donna.md:finish"
        assert request["transitions"] == [
            {"next_operation": finish, "inputs": [{"name": "x", "type": "integer", "default": "0"}]}
        ]

        resumed = helpers.invoke(
            [*options, "complete-action-request", str(request["action_request_id"]), finish, "--var", "x=7"]
        )

        assert resumed.exit_code == 0, resumed.exception
        _, parent, result, idle = _session_cells(resumed.stdout)
        assert parent["content"] == "Received 7 and 7.\n"
        assert result["outputs"] == {"y": {"type": "integer", "value": "7"}}
        assert idle["tasks"] == idle["queued_work_units"] == 0

    @pytest.mark.usefixtures("action_child")
    def test_run_workflow_retries_an_unassigned_source_even_when_the_child_has_a_default(
        self, tmp_path: pathlib.Path, caller: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = caller.read_text(encoding="utf-8").replace("[vars.x]", '[vars.y]\ntype = "string"\n[vars.x]')
        source = source.replace('child.donna.md()"', 'child.donna.md(x=y)"\ncapture.y = "x"')
        caller.write_text(source, encoding="utf-8")
        validated = helpers.invoke([*options, "validate", str(caller)])
        assert validated.exit_code == 0, validated.exception

        failed = helpers.invoke([*options, "run", str(caller)])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.run_workflow_unassigned_input"
        assert error["section_id"] == "call"
        assert error["workflow_id"] == "@/workflows/child.donna.md"
        assert error["input_name"] == "x"
        assert error["variable_name"] == "y"
        state = tmp_path / ".session/donna/state.json"
        saved = json.loads(state.read_bytes())
        [parent] = saved["tasks"]
        assert parent["variables"] == {"x": {"type": "string", "value": "parent"}}
        [call] = saved["work_units"]
        assert call["visit"]["operation_id"] == "@/workflows/nested/parent.donna.md:call"
        assert call["awaiting_retry"]

        retried = helpers.invoke([*options, "continue", "--var", "y=repaired"])

        assert retried.exit_code == 0, retried.exception
        status, _ = _session_cells(retried.stdout)
        assert status["tasks"] == 2
        assert status["pending_action_requests"] == 1
        parent, child = json.loads(state.read_bytes())["tasks"]
        assert parent["variables"]["y"] == child["variables"]["x"] == {"type": "string", "value": "repaired"}

    @pytest.mark.usefixtures("action_child")
    def test_run_workflow_retry_of_the_next_visit_keeps_the_returned_values_and_local_copies(
        self, tmp_path: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        caller = tmp_path / "workflows/parent.donna.md"
        caller.write_text(
            """# Parent
```toml donna
start = "call(saved=label)"
[vars.label]
type = "string"
default = "before"
[vars.summary]
type = "string"
[vars.pending]
type = "string"
[contract]
outputs = ["summary", "pending"]
```

## Call
```toml donna
id = "call"
kind = "donna.lib.run_workflow"
child = "child.donna.md()"
capture = { summary = "x", local = "count" }
next = "after(copy=summary, number=local, prior=saved)"
[vars.local]
type = "integer"
[vars.saved]
type = "string"
default = "reset"
[contract]
inputs = ["saved"]
```

## After
```toml donna
id = "after"
kind = "donna.lib.finish"
[vars.copy]
type = "string"
[vars.number]
type = "integer"
[vars.prior]
type = "string"
[contract]
inputs = ["summary", "copy", "number", "prior"]
```
{{ donna.lib.task_variable("prior") }} {{ donna.lib.task_variable("number") }} {{ donna.lib.task_variable("copy") }}
""",
            encoding="utf-8",
        )
        started = helpers.invoke([*options, "run", str(caller)])
        assert started.exit_code == 0, started.exception
        _, request = _session_cells(started.stdout)
        state = tmp_path / ".session/donna/state.json"
        waiting = json.loads(state.read_bytes())
        parent, child = waiting["tasks"]
        assert parent["variables"] == {"label": {"type": "string", "value": "before"}}
        assert waiting["work_units"] == []
        call = child["return_to"]["caller"]
        assert call["task_id"] == parent["id"]
        assert call["operation_id"] == "@/workflows/parent.donna.md:call"
        assert call["variables"] == {"saved": {"type": "string", "value": "before"}}

        finish = "@/workflows/child.donna.md:finish"
        failed = helpers.invoke([*options, "complete-action-request", str(request["action_request_id"]), finish])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.missing_output"
        assert error["workflow_id"] == "@/workflows/parent.donna.md:primary"
        saved = json.loads(state.read_bytes())
        [parent] = saved["tasks"]
        assert parent["variables"] == {
            "label": {"type": "string", "value": "before"},
            "summary": {"type": "string", "value": "child"},
        }
        [after] = saved["work_units"]
        assert after["visit"]["task_id"] == parent["id"]
        assert after["visit"]["operation_id"] == "@/workflows/parent.donna.md:after"
        assert after["awaiting_retry"]
        assert after["visit"]["variables"] == {
            "copy": {"type": "string", "value": "child"},
            "number": {"type": "integer", "value": "0"},
            "prior": {"type": "string", "value": "before"},
        }

        resumed = helpers.invoke([*options, "continue", "--var", "summary=changed", "--var", "pending=ok"])

        assert resumed.exit_code == 0, resumed.exception
        message, result, idle = _session_cells(resumed.stdout)
        assert message["content"] == "before 0 child\n"
        assert result["outputs"] == {
            "summary": {"type": "string", "value": "changed"},
            "pending": {"type": "string", "value": "ok"},
        }
        assert idle["tasks"] == idle["queued_work_units"] == idle["pending_action_requests"] == 0

    def test_run_workflow_retries_missing_ignored_child_output_before_assigning_mapped_results(
        self, tmp_path: pathlib.Path, caller: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = caller.read_text(encoding="utf-8")
        caller.write_text(source.replace("next =", 'capture.x = "y"\nnext ='), encoding="utf-8")
        (tmp_path / "workflows/child.donna.md").write_text(
            """# Child
```toml donna
[vars.x]
type = "string"
[vars.y]
type = "string"
default = "ready"
[contract]
outputs = ["y", "x"]
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
Child finished.
""",
            encoding="utf-8",
        )

        failed = helpers.invoke([*options, "run", str(caller)])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.missing_output"
        assert error["workflow_id"] == "@/workflows/child.donna.md:primary"
        assert error["variable_name"] == "x"
        saved = json.loads((tmp_path / ".session/donna/state.json").read_bytes())
        assert saved["tasks"][0]["variables"] == {"x": {"type": "string", "value": "parent"}}
        assert saved["tasks"][1]["return_to"]["caller"]["operation_id"] == "@/workflows/nested/parent.donna.md:call"
        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        [status] = _session_cells(details.stdout)
        assert status["tasks"] == 2
        assert status["queued_work_units"] == 1
        assert status["failed_operation_id"] == "@/workflows/child.donna.md:finish"

        retried = helpers.invoke([*options, "continue", "--var", "x=fixed"])

        assert retried.exit_code == 0, retried.exception
        child, parent, result, idle = _session_cells(retried.stdout)
        assert [child["content"], parent["content"]] == ["Child finished.\n", "Finished ready.\n"]
        assert result["outputs"] == {"x": {"type": "string", "value": "ready"}}
        assert idle["tasks"] == idle["queued_work_units"] == 0

    @pytest.mark.usefixtures("action_child")
    @pytest.mark.parametrize("change", ["removed-output", "changed-type"])
    def test_run_workflow_retries_only_the_child_finish_when_a_saved_output_binding_becomes_invalid(
        self, tmp_path: pathlib.Path, caller: pathlib.Path, change: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = caller.read_text(encoding="utf-8")
        source = source.replace("[contract]", '[vars.number]\ntype = "integer"\n[contract]')
        source = source.replace('outputs = ["x"]', 'outputs = ["x", "number"]')
        source = source.replace("next =", 'capture = { x = "x", number = "count" }\nnext =')
        caller.write_text(source, encoding="utf-8")
        started = helpers.invoke([*options, "run", str(caller)])
        assert started.exit_code == 0, started.exception
        _, request = _session_cells(started.stdout)
        state = tmp_path / ".session/donna/state.json"
        before = json.loads(state.read_bytes())
        child = tmp_path / "workflows/child.donna.md"
        original = child.read_text(encoding="utf-8")
        args = [
            *options,
            "complete-action-request",
            str(request["action_request_id"]),
            "@/workflows/child.donna.md:finish",
        ]
        if change == "removed-output":
            changed = original.replace('outputs = ["x", "count"]', 'outputs = ["x"]')
        else:
            changed = original.replace('type = "integer"\ndefault = 0', 'type = "string"')
            changed = changed.replace(
                'kind = "donna.lib.finish"', 'kind = "donna.lib.finish"\n[contract]\ninputs = ["count"]'
            )
            args.extend(["--var", "count=text"])
        child.write_text(changed, encoding="utf-8")

        rejected = helpers.invoke(args)

        assert rejected.exit_code == 3, rejected.exception
        [error] = _session_cells(rejected.stdout)
        assert error["code"] == "donna.workflows.run_workflow_invalid_output"
        assert error["output_name"] == "count"
        assert error["variable_name"] == "number"
        after = json.loads(state.read_bytes())
        parent, active = after["tasks"]
        assert parent == before["tasks"][0]
        assert after["action_requests"] == []
        assert active["return_to"] == before["tasks"][1]["return_to"]
        [finish] = after["work_units"]
        assert finish["visit"]["task_id"] == active["id"]
        assert finish["visit"]["operation_id"] == "@/workflows/child.donna.md:finish"
        assert finish["awaiting_retry"]

        child.write_text(original, encoding="utf-8")
        retried = helpers.invoke([*options, "continue", "--var", "count=7"])

        assert retried.exit_code == 0, retried.exception
        _, _, result, idle = _session_cells(retried.stdout)
        assert result["outputs"] == {
            "x": {"type": "string", "value": "child"},
            "number": {"type": "integer", "value": "7"},
        }
        assert idle["tasks"] == idle["queued_work_units"] == idle["pending_action_requests"] == 0

    @pytest.mark.usefixtures("action_child")
    @pytest.mark.parametrize("command", ["validate", "run"])
    @pytest.mark.parametrize(
        ("call", "direction"),
        [
            ('child = "../child.donna.md(count=x)"', "input"),
            ('child = "../child.donna.md()"\ncapture.x = "count"', "output"),
        ],
    )
    def test_run_workflow_rejects_invalid_bindings_before_starting_the_caller(
        self, tmp_path: pathlib.Path, caller: pathlib.Path, command: str, call: str, direction: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = caller.read_text(encoding="utf-8")
        caller.write_text(source.replace('child = "../child.donna.md()"', call), encoding="utf-8")

        rejected = helpers.invoke([*options, command, str(caller)])

        assert rejected.exit_code == 3, rejected.exception
        [error] = _session_cells(rejected.stdout)
        assert error["code"] == f"donna.workflows.run_workflow_invalid_{direction}"
        assert error["artifact_id"] == "@/workflows/nested/parent.donna.md"
        assert error["section_id"] == "call"
        assert error["workflow_id"] == "@/workflows/child.donna.md"
        assert error[f"{direction}_name"] == "count"
        assert error["variable_name"] == "x"
        assert not (tmp_path / ".session/donna/state.json").exists()

    @pytest.mark.usefixtures("action_child")
    @pytest.mark.parametrize("output", ["count", "missing"])
    def test_run_workflow_checks_direct_child_output_against_the_next_input_before_start(
        self, tmp_path: pathlib.Path, caller: pathlib.Path, output: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = caller.read_text(encoding="utf-8")
        source = source.replace("after()", f"after(x=child:{output})")
        source = source.replace('kind = "donna.lib.finish"', 'kind = "donna.lib.finish"\n[contract]\ninputs = ["x"]')
        caller.write_text(source, encoding="utf-8")

        rejected = helpers.invoke([*options, "run", str(caller)])

        assert rejected.exit_code == 3, rejected.exception
        [error] = _session_cells(rejected.stdout)
        assert error["code"] == "donna.workflows.invalid_transition_binding"
        assert error["field"] == "next"
        assert error["section_id"] == "call"
        assert error["destination_id"] == "after"
        assert error["input_name"] == "x"
        assert not (tmp_path / ".session/donna/state.json").exists()

    def test_run_workflow_depth_failure_leaves_only_the_call_queued_for_retry(
        self, tmp_path: pathlib.Path, caller: pathlib.Path
    ) -> None:
        config = tmp_path / "donna.toml"
        config.write_text("version = 2\nmax_workflow_depth = 1\n", encoding="utf-8")
        options = ["--config", str(config), "-p", "automation"]
        helpers.write_workflow(tmp_path, path="workflows/child.donna.md")

        failed = helpers.invoke([*options, "run", str(caller)])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.machine.workflow_depth_exceeded"
        assert error["attempted_depth"] == 2
        state = json.loads((tmp_path / ".session/donna/state.json").read_bytes())
        [parent] = state["tasks"]
        [queued] = state["work_units"]
        assert queued["visit"]["task_id"] == parent["id"]
        assert queued["visit"]["operation_id"] == "@/workflows/nested/parent.donna.md:call"
        assert queued["awaiting_retry"]

        config.write_text("version = 2\nmax_workflow_depth = 2\n", encoding="utf-8")
        retried = helpers.invoke([*options, "continue"])

        assert retried.exit_code == 0, retried.exception
        child, finished, _, idle = _session_cells(retried.stdout)
        assert [child["content"], finished["content"]] == ["Done.\n", "Finished parent.\n"]
        assert idle["tasks"] == idle["queued_work_units"] == 0

    @pytest.mark.usefixtures("action_child")
    def test_run_workflow_self_call_returns_only_mapped_outputs_after_a_child_action(
        self, tmp_path: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        path = tmp_path / "workflows/child.donna.md"
        source = path.read_text(encoding="utf-8").replace("Choose", 'Choose {{ donna.lib.goto("call") }} or')
        source = source.replace(
            'kind = "donna.lib.finish"', 'kind = "donna.lib.finish"\n[contract]\ninputs = ["count"]'
        )
        source += """
## Call
```toml donna
id = "call"
kind = "donna.lib.run_workflow"
child = "child.donna.md()"
capture.count = "count"
next = "finish()"
```
"""
        path.write_text(source, encoding="utf-8")
        started = helpers.invoke([*options, "run", str(path), "--var", "x=parent"])
        assert started.exit_code == 0, started.exception
        _, parent = _session_cells(started.stdout)
        complete = [*options, "complete-action-request"]

        waiting = helpers.invoke([*complete, str(parent["action_request_id"]), "@/workflows/child.donna.md:call"])

        assert waiting.exit_code == 0, waiting.exception
        status, child = _session_cells(waiting.stdout)
        assert status["tasks"] == 2
        assert status["pending_action_requests"] == 1
        assert child["action_request_id"] != parent["action_request_id"]
        finish = "@/workflows/child.donna.md:finish"

        resumed = helpers.invoke([*complete, str(child["action_request_id"]), finish, "--var", "count=7"])

        assert resumed.exit_code == 0, resumed.exception
        first, second, result, idle = _session_cells(resumed.stdout)
        assert [first["content"], second["content"]] == ["Finished child.\n", "Finished parent.\n"]
        assert result["outputs"] == {
            "x": {"type": "string", "value": "parent"},
            "count": {"type": "integer", "value": "7"},
        }
        assert idle["tasks"] == idle["queued_work_units"] == idle["pending_action_requests"] == 0

    @pytest.mark.parametrize("target", ["child.donna.md", "nested/parent.donna.md"])
    def test_run_workflow_recursive_calls_validate_and_stop_at_execution_depth(
        self, tmp_path: pathlib.Path, caller: pathlib.Path, target: str
    ) -> None:
        config = tmp_path / "donna.toml"
        config.write_text("version = 2\nmax_workflow_depth = 2\n", encoding="utf-8")
        options = ["--config", str(config), "-p", "automation"]
        source = caller.read_text(encoding="utf-8").replace("../child.donna.md", target)
        (tmp_path / "workflows/child.donna.md").write_text(source, encoding="utf-8")

        validated = helpers.invoke([*options, "validate", str(caller)])
        assert validated.exit_code == 0, validated.exception
        failed = helpers.invoke([*options, "run", str(caller)])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.machine.workflow_depth_exceeded"
        assert error["attempted_depth"] == 3
        assert error["workflow_id"] == f"@/workflows/{target}:primary"

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_run_workflow_checks_required_inputs_on_a_call_back_to_an_ancestor_before_starting(
        self, tmp_path: pathlib.Path, caller: pathlib.Path, command: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = caller.read_text(encoding="utf-8")
        child = tmp_path / "workflows/child.donna.md"
        child.write_text(source.replace("../child.donna.md", "nested/parent.donna.md"), encoding="utf-8")
        caller.write_text(
            source.replace('default = "parent"\n[contract]', '[contract]\ninputs = ["x"]'), encoding="utf-8"
        )
        args = ["--var", "x=provided"] if command == "run" else []

        rejected = helpers.invoke([*options, command, str(caller), *args])

        assert rejected.exit_code == 3, rejected.exception
        [error] = _session_cells(rejected.stdout)
        assert error["code"] == "donna.workflows.run_workflow_missing_input"
        assert error["artifact_id"] == "@/workflows/child.donna.md"
        assert error["section_id"] == "call"
        assert error["variable_name"] == "x"
        assert not (tmp_path / ".session/donna/state.json").exists()

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_returns_outputs_separately_from_finish_text(self, tmp_path: pathlib.Path, protocol: str) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", protocol]
        path = tmp_path / "workflows/results.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Results
```toml donna
[contract]
inputs = ["amount"]
outputs = ["report", "amount"]
[vars.amount]
type = "decimal"
[vars.report]
type = "string"
default = "ready"
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
Done.
""",
            encoding="utf-8",
        )

        result = helpers.invoke([*options, "run", str(path), "--var", "amount=+012.3400"])

        assert result.exit_code == 0, result.exception
        assert not result.stderr
        if protocol == "automation":
            message, returned, status = _session_cells(result.stdout)
            assert message["content"] == "Done.\n"
            assert returned["type"] == "workflow_result"
            assert returned["content"] is None
            assert returned["output_order"] == ["report", "amount"]
            assert returned["outputs"] == {
                "report": {"type": "string", "value": "ready"},
                "amount": {"type": "decimal", "value": "12.3400"},
            }
            assert status["tasks"] == 0
        else:
            report = result.stdout.index('report (string) = "ready"')
            assert result.stdout.index("Done.") < report < result.stdout.index("amount (decimal) = 12.3400")
            if protocol == "llm":
                assert result.stdout.count("kind=workflow_result") == 1

    @pytest.fixture
    def input_workflow(self, tmp_path: pathlib.Path) -> pathlib.Path:
        path = tmp_path / "workflows/inputs.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Inputs
```toml donna
start = "ask(z=y)"
[contract]
inputs = ["x", "y"]
[vars.x]
type = "string"
[vars.y]
type = "integer"
default = 10
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
[vars.z]
type = "integer"
[contract]
inputs = ["z"]
```
Received {{ donna.lib.task_variable("z") }}.
{{ donna.lib.goto("finish") }}

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
""",
            encoding="utf-8",
        )
        return path

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_counts_each_run_of_the_same_workflow_and_preserves_the_session_at_the_limit(
        self, tmp_path: pathlib.Path, input_workflow: pathlib.Path, protocol: str
    ) -> None:
        config = tmp_path / "donna.toml"
        config.write_text("version = 2\nmax_workflow_depth = 2\n", encoding="utf-8")
        options = ["--config", str(config), "-p", protocol]
        run = [*options, "run", str(input_workflow), "--var", "x=example"]
        for _ in range(2):
            started = helpers.invoke(run)
            assert started.exit_code == 0, started.exception
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()
        assert len(json.loads(before)["action_requests"]) == 2

        rejected = helpers.invoke(run)

        assert rejected.exit_code == 3, rejected.exception
        assert not rejected.stderr
        if protocol == "automation":
            [error] = cell_payloads(helpers.json_lines(rejected.stdout))
            assert error["code"] == "donna.machine.workflow_depth_exceeded"
            assert error["workflow_id"] == "@/workflows/inputs.donna.md:primary"
            assert error["attempted_depth"] == 3
            assert error["max_workflow_depth"] == 2
        assert "max_workflow_depth" in rejected.stdout
        assert state.read_bytes() == before

    def test_saves_typed_inputs_and_copies_overrides_to_the_first_visit(
        self, tmp_path: pathlib.Path, input_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]

        result = helpers.invoke([*options, "run", str(input_workflow), "--var", "x= a=b ", "--var", "y=+0051"])

        assert result.exit_code == 0, result.exception
        [request] = [r for r in helpers.json_lines(result.stdout) if "action_request_id" in r]
        assert "Received 51." in str(request["content"])
        state = json.loads((tmp_path / ".session/donna/state.json").read_bytes())
        [task] = state["tasks"]
        assert task["variables"] == {
            "x": {"type": "string", "value": " a=b "},
            "y": {"type": "integer", "value": "51"},
        }

    @pytest.mark.parametrize("declared", [False, True])
    def test_checks_action_variables_in_markdown_link_definitions(
        self, tmp_path: pathlib.Path, input_workflow: pathlib.Path, declared: bool
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = input_workflow.read_text(encoding="utf-8")
        if declared:
            source = source.replace("[vars.z]", '[vars.url]\ntype = "string"\n[vars.z]')
        link = '[report][link]\n\n[link]: <{{ donna.lib.task_variable("url") }}>\n\n'
        input_workflow.write_text(source.replace("## Finish", link + "## Finish"), encoding="utf-8")

        failed = helpers.invoke([*options, "run", str(input_workflow), "--var", "x=example"])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["variable_name"] == "url"
        if not declared:
            expected = UndeclaredTaskVariable(
                artifact_id=ArtifactId("@/workflows/inputs.donna.md"),
                section_id=SectionId("ask"),
                variable_name=VariableName("url"),
            )
            assert error["code"] == expected.code
            assert error["section_id"] == expected.section_id
            assert not (tmp_path / ".session/donna/state.json").exists()
            return

        missing = UnassignedTaskVariable(
            operation_id=ArtifactSectionId("@/workflows/inputs.donna.md:ask"), variable_name=VariableName("url")
        )
        assert error["code"] == missing.code
        assert error["operation_id"] == missing.operation_id

        resumed = helpers.invoke([*options, "continue", "--var", "url=https://example.com/report"])

        assert resumed.exit_code == 0, resumed.exception
        status, request = _session_cells(resumed.stdout)
        assert status["pending_action_requests"] == 1
        assert "https://example.com/report" in str(request["content"])

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_requires_unused_workflow_inputs_before_creating_session_state(
        self, tmp_path: pathlib.Path, input_workflow: pathlib.Path, protocol: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", protocol]

        result = helpers.invoke([*options, "run", str(input_workflow)])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        if protocol == "automation":
            [error] = cell_payloads(helpers.json_lines(result.stdout))
            assert error["type"] == "error"
            assert error["code"] == "donna.workflows.missing_input"
            assert error["variable_name"] == "x"
            assert error["variable_type"] == "string"
        assert "--var x=" in result.stdout
        assert not (tmp_path / ".session/donna/state.json").exists()

    @pytest.fixture
    def pending_run(self, tmp_path: pathlib.Path, input_workflow: pathlib.Path) -> tuple[list[str], pathlib.Path]:
        command = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation", "run", str(input_workflow)]
        started = helpers.invoke([*command, "--var", "x="])
        assert started.exit_code == 0, started.exception
        assert any("action_request_id" in record for record in helpers.json_lines(started.stdout))
        return command, tmp_path / ".session/donna/state.json"

    @pytest.mark.parametrize(
        ("args", "detail"),
        [
            (["--var", "x"], "--var"),
            (["--var", "bad name=1"], "_.-"),
            (["--var", "x=1", "--var", "x=1"], "`x`"),
        ],
    )
    def test_rejects_bad_inputs_without_starting_or_disturbing_a_pending_request(
        self, pending_run: tuple[list[str], pathlib.Path], args: list[str], detail: str
    ) -> None:
        command, state_path = pending_run
        previous = state_path.read_bytes()

        result = helpers.invoke([*command, *args])

        assert result.exit_code == 1, result.exception
        assert not result.stderr
        [error] = cell_payloads(helpers.json_lines(result.stdout))
        assert error["type"] == "error"
        assert error["code"] == "invalid_arguments"
        assert detail in str(error["content"])
        assert state_path.read_bytes() == previous

    def test_reports_unexpected_and_missing_workflow_inputs_without_disturbing_a_pending_request(
        self, pending_run: tuple[list[str], pathlib.Path]
    ) -> None:
        command, state_path = pending_run
        previous = state_path.read_bytes()

        result = helpers.invoke([*command, "--var", "z=2"])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        unexpected, missing = cell_payloads(helpers.json_lines(result.stdout))
        assert unexpected["type"] == missing["type"] == "error"
        assert unexpected["code"] == "donna.workflows.unexpected_input"
        assert unexpected["variable_name"] == "z"
        assert "--var z=" in str(unexpected["content"])
        assert missing["code"] == "donna.workflows.missing_input"
        assert missing["variable_name"] == "x"
        assert missing["variable_type"] == "string"
        assert "--var x=" in str(missing["content"])
        assert state_path.read_bytes() == previous

    def test_reports_invalid_workflow_input_value_without_disturbing_a_pending_request(
        self, pending_run: tuple[list[str], pathlib.Path]
    ) -> None:
        command, state_path = pending_run
        previous = state_path.read_bytes()

        result = helpers.invoke([*command, "--var", "x=1", "--var", "y="])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        [error] = cell_payloads(helpers.json_lines(result.stdout))
        assert error["type"] == "error"
        assert error["code"] == "donna.workflows.invalid_input_value"
        assert error["variable_name"] == "y"
        assert error["variable_type"] == "integer"
        assert error["expected"]
        assert "--var y=" in str(error["content"])
        assert state_path.read_bytes() == previous

    def test_workflow_entry_renders_workflow_defaults_and_first_visit_values(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        path = tmp_path / "workflows/review.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Review
```toml donna
start = "finish(number=pr)"
[vars.pr]
type = "integer"
default = 42
[vars.repository]
type = "string"
default = "team/project"
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
[vars.number]
type = "integer"
[vars.attempt]
type = "integer"
default = 0
[contract]
inputs = ["number", "attempt"]
```
{{ donna.lib.task_variable("repository") }} #{{ donna.lib.task_variable("number") }}
Attempt {{ donna.lib.task_variable("attempt") }}
""",
            encoding="utf-8",
        )

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "run", str(path)])

        assert result.exit_code == 0, result.exception
        message, status = [record for record in helpers.json_lines(result.stdout) if "content" in record]
        assert message["content"] == "team/project #42\nAttempt 0\n"
        assert status["tasks"] == 0

    @pytest.fixture
    def report_workflow(self, tmp_path: pathlib.Path) -> pathlib.Path:
        path = tmp_path / "workflows/report.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Check results

```toml donna
[vars.pending]
type = "string"
```

## Check
```toml donna
id = "check"
kind = "donna.lib.run_script"
on_success = "show(report=stdout)"
on_failure = "show(report=stderr)"
```
```sh donna script
#!/bin/sh
printf 'Tests passed'
```

## Show
```toml donna
id = "show"
kind = "donna.lib.output"
next = "finish(summary=report)"
[vars.report]
type = "string"
[contract]
inputs = ["report"]
```
Report: {{ donna.lib.task_variable("report") }}

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
[vars.summary]
type = "string"
[contract]
inputs = ["summary"]
```
Summary: {{ donna.lib.task_variable("summary") }}
""",
            encoding="utf-8",
        )
        return path

    def test_output_forwards_a_local_script_result_to_finish(
        self, tmp_path: pathlib.Path, report_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]

        result = helpers.invoke([*options, "run", str(report_workflow)])

        assert result.exit_code == 0, result.exception
        records = helpers.json_lines(result.stdout)
        report, summary, status = [record for record in records if "content" in record]
        assert report["content"] == "Report: Tests passed\n"
        assert summary["content"] == "Summary: Tests passed\n"
        assert status["tasks"] == 0

    def test_failed_output_transition_keeps_the_visit_and_its_local_values_queued(
        self, tmp_path: pathlib.Path, report_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = report_workflow.read_text(encoding="utf-8")
        report_workflow.write_text(source.replace("summary=report", "summary=pending"), encoding="utf-8")

        result = helpers.invoke([*options, "run", str(report_workflow)])

        assert result.exit_code == 3, result.exception
        records = helpers.json_lines(result.stdout)
        [error] = [record for record in records if "content" in record]
        assert error["type"] == "error"
        assert error["code"] == "donna.workflows.unassigned_transition_source"
        assert error["field"] == "next"
        assert error["variable_name"] == "pending"
        state = json.loads((tmp_path / ".session/donna/state.json").read_bytes())
        [unit] = state["work_units"]
        assert unit["visit"]["operation_id"] == "@/workflows/report.donna.md:show"
        assert unit["visit"]["variables"] == {"report": {"type": "string", "value": "Tests passed"}}
        assert state["tasks"][0]["variables"] == {}

    @pytest.fixture
    def script_workflow(self, tmp_path: pathlib.Path) -> pathlib.Path:
        path = tmp_path / "workflows" / "script.donna.md"
        path.parent.mkdir()
        path.write_text(
            r"""# Workflow

```toml donna
[vars."output-1.0"]
type = "string"
```

## Capture
```toml donna
id = "capture"
kind = "donna.lib.run_script"
capture."output-1.0" = "stdout"
on_success = "ask()"
on_failure = "finish()"
on_exit.2 = "finish()"
```
```sh donna script

  #!/bin/sh
printf '    answer  \n'
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
```
```text
{{ donna.lib.task_variable("output-1.0") }}
```
{{ donna.lib.goto("finish") }}

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
""",
            encoding="utf-8",
        )
        return path

    @pytest.fixture
    def stream_workflow(self, tmp_path: pathlib.Path) -> pathlib.Path:
        path = tmp_path / "workflows" / "checks.donna.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            r"""# Checks

## Check
```toml donna
id = "check"
kind = "donna.lib.run_script"
on_success = "review(message=success)"
on_failure = "review(message=stdout)"
on_exit.2 = "review(message=stderr)"
[vars.success]
type = "string"
default = "passed"
```
```sh donna script
#!/bin/sh
: > script_started
printf '  fix this  \n'
printf '  exception  \n' >&2
exit 0
```

## Review
```toml donna
id = "review"
kind = "donna.lib.request_action"
[vars.message]
type = "string"
[vars.attempt]
type = "integer"
default = 0
[contract]
inputs = ["message", "attempt"]
```
```text
{{ donna.lib.task_variable("message") }}
```
{{ donna.lib.goto("check") }}
""",
            encoding="utf-8",
        )
        return path

    @pytest.mark.usefixtures("action_child")
    def test_missing_pending_workflow_blocks_a_new_run_before_the_script_starts(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        pending = tmp_path / "workflows/child.donna.md"
        started = helpers.invoke([*options, "run", str(pending)])
        assert started.exit_code == 0, started.exception
        _, original = _session_cells(started.stdout)
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()
        moved = pending.rename(tmp_path / "unavailable")
        command = [*options, "run", str(stream_workflow)]

        expected = ArtifactNotFound(artifact_id=ArtifactId("@/workflows/child.donna.md"))
        for args in (command, [*options, "status"], [*options, "details"]):
            rejected = helpers.invoke(args)

            assert rejected.exit_code == 3, rejected.exception
            [error] = cell_payloads(helpers.json_lines(rejected.stdout))
            assert error["code"] == expected.code
            assert error["artifact_id"] == expected.artifact_id
            assert str(original["action_request_id"]) in str(error["content"])
            assert state.read_bytes() == before
        assert not (tmp_path / "script_started").exists()

        moved.rename(pending)
        resumed = helpers.invoke(command)

        assert resumed.exit_code == 0, resumed.exception
        assert (tmp_path / "script_started").exists()
        summary, previous, current = _session_cells(resumed.stdout)
        assert summary["tasks"] == summary["pending_action_requests"] == 2
        assert previous == original
        assert current["action_request_id"] != original["action_request_id"]

    @pytest.mark.parametrize(("exit_code", "expected"), [(0, "passed"), (1, "  fix this  \n"), (2, "  exception  \n")])
    def test_passes_only_the_selected_script_binding_to_the_action(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path, exit_code: int, expected: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = stream_workflow.read_text(encoding="utf-8")
        stream_workflow.write_text(source.replace("exit 0", f"exit {exit_code}"), encoding="utf-8")

        result = helpers.invoke([*options, "run", str(stream_workflow)])

        assert result.exit_code == 0, result.exception
        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        for response in (result, details):
            status, request = _session_cells(response.stdout)
            assert "failed_operation_id" not in status
            assert f"```text\n{expected}\n```" in str(request["content"])
        state = json.loads((tmp_path / ".session/donna/state.json").read_bytes())
        assert state["tasks"][0]["variables"] == {}

    @pytest.mark.parametrize(
        ("code", "expected"),
        [(0, "Edit draft with notes."), (1, "Repair notes using draft."), (124, "Retry draft after notes.")],
    )
    def test_passes_both_streams_to_distinct_inputs_on_each_route(
        self, tmp_path: pathlib.Path, code: int, expected: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        path = tmp_path / "workflows/routes.donna.md"
        path.parent.mkdir()
        source = """# Routes
```toml donna
[vars.log]
type = "string"
[vars.copy]
type = "string"
[contract]
outputs = ["log", "copy"]
```

## Generate
```toml donna
id = "generate"
kind = "donna.lib.run_script"
capture = { log = "stdout", copy = "stdout" }
on_success = "edit(draft=stdout, notes=stderr)"
on_failure = "repair(partial=stdout, problem=stderr)"
on_exit.124 = "retry(saved=stdout, reason=stderr)"
```
```sh donna script
#!/bin/sh
printf draft
printf notes >&2
exit 0
```

## Edit
```toml donna
id = "edit"
kind = "donna.lib.finish"
[vars.draft]
type = "string"
[vars.notes]
type = "string"
[contract]
inputs = ["draft", "notes"]
```
Edit {{ donna.lib.task_variable("draft") }} with {{ donna.lib.task_variable("notes") }}.

## Repair
```toml donna
id = "repair"
kind = "donna.lib.finish"
[vars.partial]
type = "string"
[vars.problem]
type = "string"
[contract]
inputs = ["partial", "problem"]
```
Repair {{ donna.lib.task_variable("problem") }} using {{ donna.lib.task_variable("partial") }}.

## Retry
```toml donna
id = "retry"
kind = "donna.lib.finish"
[vars.saved]
type = "string"
[vars.reason]
type = "string"
[contract]
inputs = ["saved", "reason"]
```
Retry {{ donna.lib.task_variable("saved") }} after {{ donna.lib.task_variable("reason") }}.
"""
        path.write_text(source.replace("exit 0", f"exit {code}"), encoding="utf-8")

        result = helpers.invoke([*options, "run", str(path)])

        assert result.exit_code == 0, result.exception
        message, returned, _ = _session_cells(result.stdout)
        assert message["content"] == expected + "\n"
        assert returned["outputs"] == {
            "log": {"type": "string", "value": "draft"},
            "copy": {"type": "string", "value": "draft"},
        }

    def test_failed_stream_decoding_keeps_script_queued_without_publishing_outputs(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = stream_workflow.read_text(encoding="utf-8")
        source = source.replace("# Checks", '# Checks\n\n```toml donna\n[vars.log]\ntype = "string"\n```')
        source = source.replace("on_success =", 'capture.log = "stdout"\non_success =')
        source = source.replace("exit 0", "exit 2")
        stream_workflow.write_text(source.replace("  exception  ", r"\377"), encoding="utf-8")

        result = helpers.invoke([*options, "run", str(stream_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_output_decode_failed"
        assert error["section_id"] == "check"
        assert error["stream"] == "stderr"
        state_path = tmp_path / ".session/donna/state.json"
        saved = json.loads(state_path.read_bytes())
        assert saved["tasks"][0]["variables"] == {}
        [failed] = saved["work_units"]
        assert failed["awaiting_retry"]

        repeated = helpers.invoke([*options, "continue", "--var", "log=retry"])

        assert repeated.exit_code == 3, repeated.exception
        [retry_error] = _session_cells(repeated.stdout)
        assert retry_error["code"] == error["code"]
        assert retry_error["stream"] == "stderr"
        retried = json.loads(state_path.read_bytes())
        assert retried["work_units"] == [failed]
        assert retried["tasks"][0]["variables"] == {"log": {"type": "string", "value": "retry"}}

        stream_workflow.write_text(source, encoding="utf-8")
        continued = helpers.invoke([*options, "continue"])

        assert continued.exit_code == 0, continued.exception
        [request] = [r for r in helpers.json_lines(continued.stdout) if "action_request_id" in r]
        assert "  exception  \n" in str(request["content"])
        assert json.loads(state_path.read_bytes())["tasks"][0]["variables"] == {
            "log": {"type": "string", "value": "  fix this  \n"}
        }

    def test_unassigned_body_reference_stops_the_script_before_launch(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = stream_workflow.read_text(encoding="utf-8")
        source = source.replace("# Checks", '# Checks\n```toml donna\n[vars.x]\ntype = "string"\n```')
        source = source.replace("```sh donna script", '{{ donna.lib.task_variable("x") }}\n```sh donna script')
        stream_workflow.write_text(source, encoding="utf-8")

        failed = helpers.invoke([*options, "run", str(stream_workflow)])

        assert failed.exit_code == 3, failed.exception
        expected = UnassignedTaskVariable(
            operation_id=ArtifactSectionId("@/workflows/checks.donna.md:check"), variable_name=VariableName("x")
        )
        [error] = _session_cells(failed.stdout)
        assert error["code"] == expected.code
        assert error["operation_id"] == expected.operation_id
        assert error["variable_name"] == expected.variable_name
        assert not (tmp_path / "script_started").exists()

    def test_unassigned_script_reference_waits_for_retry_before_launch(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = stream_workflow.read_text(encoding="utf-8")
        source = source.replace("[vars.success]", '[vars.label]\ntype = "string"\n[vars.success]')
        source = source.replace(
            ": > script_started",
            """printf '[%s]' {{ donna.lib.task_variable("label") | quote("shell") }} >> script_started""",
        )
        stream_workflow.write_text(source, encoding="utf-8")
        validated = helpers.invoke([*options, "validate", str(stream_workflow)])
        assert validated.exit_code == 0, validated.exception

        failed = helpers.invoke([*options, "run", str(stream_workflow)])

        assert failed.exit_code == 3, failed.exception
        expected = UnassignedTaskVariable(
            operation_id=ArtifactSectionId("@/workflows/checks.donna.md:check"), variable_name=VariableName("label")
        )
        [error] = _session_cells(failed.stdout)
        assert error["code"] == expected.code
        assert error["operation_id"] == expected.operation_id
        assert error["variable_name"] == expected.variable_name
        assert not (tmp_path / "script_started").exists()

        resumed = helpers.invoke([*options, "continue", "--var", "label=two words"])

        assert resumed.exit_code == 0, resumed.exception
        assert (tmp_path / "script_started").read_bytes() == b"[two words]"
        status, _ = _session_cells(resumed.stdout)
        assert status["pending_action_requests"] == 1
        assert "failed_operation_id" not in status

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_unassigned_body_reference_blocks_only_the_current_action_until_retry(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path, protocol: str
    ) -> None:
        config = helpers.write_config(tmp_path)
        options = ["--config", str(config), "-p", "automation"]
        source = stream_workflow.read_text(encoding="utf-8")
        source = source.replace(": > script_started", "printf x >> script_started")
        source = source.replace("[vars.message]", '[vars.detail]\ntype = "string"\n[vars.message]')
        source = source.replace("```text\n", '```text\n{{ donna.lib.task_variable("detail") }}\n')
        stream_workflow.write_text(source, encoding="utf-8")
        validated = helpers.invoke([*options, "validate", str(stream_workflow)])
        assert validated.exit_code == 0, validated.exception

        failed = helpers.invoke(["--config", str(config), "-p", protocol, "run", str(stream_workflow)])

        assert failed.exit_code == 3, failed.exception
        assert not failed.stderr
        review = ArtifactSectionId("@/workflows/checks.donna.md:review")
        if protocol == "automation":
            expected = UnassignedTaskVariable(operation_id=review, variable_name=VariableName("detail"))
            [error] = _session_cells(failed.stdout)
            assert error["code"] == expected.code
            assert error["operation_id"] == review
            assert error["variable_name"] == expected.variable_name
        assert "donna continue --var" in failed.stdout
        assert "detail=" in failed.stdout
        assert (tmp_path / "script_started").read_bytes() == b"x"
        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        [status] = _session_cells(details.stdout)
        assert status["failed_operation_id"] == review
        assert status["pending_action_requests"] == 0

        resumed = helpers.invoke([*options, "continue", "--var", "detail=ready"])

        assert resumed.exit_code == 0, resumed.exception
        status, request = _session_cells(resumed.stdout)
        assert status["pending_action_requests"] == 1
        assert "failed_operation_id" not in status
        assert "ready\npassed\n" in str(request["content"])
        assert (tmp_path / "script_started").read_bytes() == b"x"

    @pytest.mark.parametrize("command", ["validate", "run"])
    @pytest.mark.parametrize(("section", "name"), [("review", "missing"), ("review", "success"), ("check", "missing")])
    def test_rejects_out_of_scope_task_variable_before_script_execution(
        self, tmp_path: pathlib.Path, stream_workflow: pathlib.Path, command: str, section: str, name: str
    ) -> None:
        config = helpers.write_config(tmp_path)
        source = stream_workflow.read_text(encoding="utf-8")
        if section == "check":
            source = source.replace("exit 0", 'echo {{ donna.lib.task_variable("' + name + '") }}\nexit 0')
        else:
            # Only the script declares success. The action receives its value as message.
            source = source.replace('task_variable("message")', f'task_variable("{name}")')
        stream_workflow.write_text(source, encoding="utf-8")

        result = helpers.invoke(["--config", str(config), "-p", "automation", command, str(stream_workflow)])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        expected = UndeclaredTaskVariable(
            artifact_id=ArtifactId("@/workflows/checks.donna.md"),
            section_id=SectionId(section),
            variable_name=VariableName(name),
        )
        [error] = _session_cells(result.stdout)
        assert error["type"] == "error"
        assert error["code"] == expected.code
        assert error["artifact_id"] == expected.artifact_id
        assert error["section_id"] == expected.section_id
        assert error["variable_name"] == expected.variable_name
        assert expected.format_message() in str(error["content"])
        assert not (tmp_path / "script_started").exists()
        assert not (tmp_path / ".session/donna/state.json").exists()

    @pytest.mark.parametrize("command", ["validate", "run"])
    @pytest.mark.parametrize(
        ("call", "input_name"),
        [("review()", "message"), ("review(message=stdout, attempt=stderr)", "attempt")],
    )
    def test_rejects_invalid_bindings_on_an_unselected_script_route_before_execution(
        self,
        tmp_path: pathlib.Path,
        stream_workflow: pathlib.Path,
        command: str,
        call: str,
        input_name: str,
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        source = stream_workflow.read_text(encoding="utf-8")
        source = source.replace("review(message=stderr)", call)
        stream_workflow.write_text(source, encoding="utf-8")

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(stream_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.invalid_transition_binding"
        assert error["section_id"] == "check"
        assert error["destination_id"] == "review"
        assert error["field"] == "on_exit.2"
        assert error["input_name"] == input_name
        assert not (tmp_path / "script_started").exists()

    def test_continue_renders_native_workflow_and_local_values_in_a_queued_script(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        source = script_workflow.read_text(encoding="utf-8")
        source = source.replace(
            '[vars."output-1.0"]', '[vars.price]\ntype = "decimal"\ndefault = "12.3400"\n[vars."output-1.0"]'
        )
        source = source.replace('on_success = "ask()"', 'on_success = "calculate()"')
        source += """
## Calculate
```toml donna
id = "calculate"
kind = "donna.lib.run_script"
on_success = "ask()"
on_failure = "finish()"
capture."output-1.0" = "stdout"
[contract]
inputs = ["price"]
[vars.due]
type = "date"
default = "2024-02-29"
[vars.started]
type = "datetime"
default = "2024-02-29T23:59:59+01:00"
```
```sh donna script
#!./missing-interpreter
printf 'Total {{ donna.lib.task_variable("price") * 2 }}'
printf ' day {{ donna.lib.task_variable("due").day }} hour {{ donna.lib.task_variable("started").hour }}'
```
"""
        script_workflow.write_text(source, encoding="utf-8")
        started = helpers.invoke([*options, "run", str(script_workflow)])
        assert started.exit_code == 3, started.exception
        [error] = [r for r in helpers.json_lines(started.stdout) if r.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_execution_failed"
        assert error["section_id"] == "calculate"

        script_workflow.write_text(source.replace("#!./missing-interpreter", "#!/bin/sh"), encoding="utf-8")
        continued = helpers.invoke([*options, "continue"])

        assert continued.exit_code == 0, continued.exception
        [request] = [r for r in helpers.json_lines(continued.stdout) if "action_request_id" in r]
        assert "Total 24.6800 day 29 hour 23" in str(request["content"])

    def test_preserves_script_output_in_saved_action_request(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]

        result = helpers.invoke([*options, "run", str(script_workflow)])
        assert result.exit_code == 0, result.exception
        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception

        for response in (result, details):
            [request] = [r for r in helpers.json_lines(response.stdout) if "action_request_id" in r]
            assert "    answer  \n\n```" in str(request["content"])
            assert str(request["content"]).endswith("finish\n")
            assert request["transitions"] == [{"next_operation": "@/workflows/script.donna.md:finish", "inputs": []}]

    @pytest.mark.parametrize("command", ["validate", "run"])
    @pytest.mark.parametrize("stream", ["stdout", "stderr"])
    def test_rejects_invalid_output_name_before_execution(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path, command: str, stream: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        source = script_workflow.read_text(encoding="utf-8")
        script_workflow.write_text(
            source.replace('capture."output-1.0" = "stdout"', f'capture."output 1.0" = "{stream}"'), encoding="utf-8"
        )

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(script_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "invalid_identifier_format"
        assert error["id_type"] == "VariableName"
        assert error["value"] == "output 1.0"
        assert "capture.output 1.0.[key]" in str(error["content"])
        assert "Run script `Capture`" not in result.stdout

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_rejects_undeclared_output_target_before_execution(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path, command: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        source = script_workflow.read_text(encoding="utf-8")
        source = source.replace("on_success =", 'capture.missing = "stderr"\non_success =')
        source = source.replace("#!/bin/sh", "#!/bin/sh\n: > script_started")
        script_workflow.write_text(source, encoding="utf-8")

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(script_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_invalid_output"
        assert error["section_id"] == "capture"
        assert error["stream"] == "stderr"
        assert error["variable_name"] == "missing"
        assert not (tmp_path / "script_started").exists()

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_rejects_padded_exit_code_alongside_valid_key(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path, command: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        source = script_workflow.read_text(encoding="utf-8")
        script_workflow.write_text(
            source.replace('on_exit.2 = "finish()"', 'on_exit.2 = "finish()"\non_exit." 2 " = "ask()"'),
            encoding="utf-8",
        )

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(script_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_invalid_exit_code"
        assert error["exit_code"] == " 2 "
        assert "Run script `Capture`" not in result.stdout

    def test_reports_a_comment_before_the_shebang(self, tmp_path: pathlib.Path, script_workflow: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        source = script_workflow.read_text(encoding="utf-8")
        script_workflow.write_text(source.replace("#!/bin/sh", "# comment\n#!/bin/sh"), encoding="utf-8")

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "run", str(script_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_execution_failed"
        assert error["section_id"] == "capture"

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_rejects_undeclared_input_in_later_operation_before_starting(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path, command: str
    ) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        parent = helpers.invoke([*options, "run", str(script_workflow)])
        assert parent.exit_code == 0, parent.exception
        assert any("action_request_id" in record for record in helpers.json_lines(parent.stdout))
        state_path = tmp_path / ".session/donna/state.json"
        previous_state = state_path.read_bytes()

        invalid = script_workflow.with_name("invalid.donna.md")
        source = script_workflow.read_text(encoding="utf-8")
        source = source.replace("#!/bin/sh", "#!/bin/sh\n: > script_started")
        source = source.replace(
            'kind = "donna.lib.finish"', 'kind = "donna.lib.finish"\n[contract]\ninputs = ["missing"]'
        )
        invalid.write_text(source, encoding="utf-8")

        result = helpers.invoke([*options, command, str(invalid)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.undeclared_operation_input"
        assert error["section_id"] == "finish"
        assert error["variable_name"] == "missing"
        assert not (tmp_path / "script_started").exists()
        assert state_path.read_bytes() == previous_state


class TestCompleteActionRequest:
    @pytest.fixture
    def options(self, tmp_path: pathlib.Path) -> list[str]:
        return ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]

    @pytest.fixture
    def pending_request(self, tmp_path: pathlib.Path, options: list[str]) -> dict[str, object]:
        path = tmp_path / "workflows/retry.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Workflow

```toml donna
[vars.result]
type = "string"
default = "parent"
description = "Text for the report."
[contract]
inputs = ["result"]
outputs = ["result"]
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
```
Choose {{ donna.lib.goto("script") }} or {{ donna.lib.goto("finish") }}.
Try {{ donna.lib.goto("script") }} again if necessary.

## Script
```toml donna
id = "script"
kind = "donna.lib.run_script"
on_success = "finish()"
on_failure = "ask()"
capture.result = "stdout"
[vars.attempt]
type = "integer"
description = "Number of previous failed attempts."
[contract]
inputs = ["result", "attempt"]
```
```sh donna script
#!./missing-interpreter
printf 'Script retried {{ donna.lib.task_variable("result") }} {{ donna.lib.task_variable("attempt") }}'
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
[vars.suffix]
type = "string"
default = "!"
[contract]
inputs = ["result", "suffix"]
```
{{ donna.lib.task_variable("result") }}{{ donna.lib.task_variable("suffix") }}
""",
            encoding="utf-8",
        )
        result = helpers.invoke([*options, "run", str(path)])
        assert result.exit_code == 0, result.exception
        [request] = [r for r in helpers.json_lines(result.stdout) if "action_request_id" in r]
        return request

    def test_orders_unique_destinations_and_describes_their_inputs_on_run_and_details(
        self, tmp_path: pathlib.Path, options: list[str], pending_request: dict[str, object]
    ) -> None:
        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        _, request = _session_cells(details.stdout)
        assert request == cell_payloads([pending_request])[0]
        result = {"name": "result", "type": "string", "description": "Text for the report.", "default": "parent"}
        assert request["transitions"] == [
            {
                "next_operation": "@/workflows/retry.donna.md:script",
                "inputs": [
                    result,
                    {"name": "attempt", "type": "integer", "description": "Number of previous failed attempts."},
                ],
            },
            {
                "next_operation": "@/workflows/retry.donna.md:finish",
                "inputs": [result, {"name": "suffix", "type": "string", "default": "!"}],
            },
        ]
        [saved] = json.loads((tmp_path / ".session/donna/state.json").read_bytes())["action_requests"]
        assert set(saved) == {"id", "task_id", "title", "operation_id", "request"}
        assert saved["request"] == "Choose script or finish.\nTry script again if necessary.\n"
        assert str(request["content"]).endswith(saved["request"])

    @pytest.mark.parametrize("protocol", ["human", "llm"])
    def test_details_renders_one_block_in_the_requested_protocol_with_the_saved_id(
        self, tmp_path: pathlib.Path, pending_request: dict[str, object], protocol: str
    ) -> None:
        config = tmp_path / "donna.toml"
        details = helpers.invoke(["--config", str(config), "-p", protocol, "details"])

        assert details.exit_code == 0, details.exception
        before, block = details.stdout.split("```text\n")
        assert "Choose script or finish." in before
        assert "complete-action-request" not in before
        prefix = (
            f"donna -p {protocol} --config {config} complete-action-request {pending_request['action_request_id']}"
        )
        assert block.count(prefix) == 2
        assert block.index(f"{prefix} @/workflows/retry.donna.md:script") < block.index(
            f"{prefix} @/workflows/retry.donna.md:finish"
        )
        assert block.count("[--var 'result=<string>']") == 2
        assert "--var 'attempt=<integer>'" in block
        assert "[--var 'suffix=<string>']" in block
        assert block.count("Text for the report.") == 2
        script, finish = block.split("### finish")
        assert "Number of previous failed attempts." in script
        assert "Number of previous failed attempts." not in finish

    def test_details_still_shows_pending_request_after_an_invalid_destination_body_edit(
        self, tmp_path: pathlib.Path, options: list[str], pending_request: dict[str, object]
    ) -> None:
        path = tmp_path / "workflows/retry.donna.md"
        with path.open("a", encoding="utf-8") as workflow:
            workflow.write('\n{{ donna.lib.task_variable("missing") }}\n')

        details = helpers.invoke([*options, "details"])

        assert details.exit_code == 0, details.exception
        _, request = _session_cells(details.stdout)
        assert request == cell_payloads([pending_request])[0]

    def test_details_reads_current_contract_without_replacing_saved_instructions(
        self, tmp_path: pathlib.Path, options: list[str], pending_request: dict[str, object]
    ) -> None:
        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8").replace("Choose", "New instructions")
        path.write_text(source.replace('default = "!"', 'default = ""'), encoding="utf-8")
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()

        details = helpers.invoke([*options, "details"])

        assert details.exit_code == 0, details.exception
        _, request = _session_cells(details.stdout)
        assert request["content"] == pending_request["content"]
        assert request["action_request_id"] == pending_request["action_request_id"]
        transitions = request["transitions"]
        assert isinstance(transitions, list)
        assert transitions[1]["inputs"][1] == {"name": "suffix", "type": "string", "default": ""}
        assert state.read_bytes() == before

    @pytest.fixture
    def nested_requests(self, options: list[str], pending_request: dict[str, object]) -> tuple[str, str]:
        started = helpers.invoke([*options, "run", "@/workflows/retry.donna.md", "--var", "result=child"])
        assert started.exit_code == 0, started.exception
        parent, child = [r for r in helpers.json_lines(started.stdout) if "action_request_id" in r]
        assert parent["action_request_id"] == pending_request["action_request_id"]
        return str(parent["action_request_id"]), str(child["action_request_id"])

    def test_lowering_the_depth_limit_allows_existing_workflows_to_finish(
        self, tmp_path: pathlib.Path, options: list[str], nested_requests: tuple[str, str]
    ) -> None:
        parent, child = nested_requests
        (tmp_path / "donna.toml").write_text("version = 2\nmax_workflow_depth = 1\n", encoding="utf-8")
        finish = "@/workflows/retry.donna.md:finish"

        for request_id, remaining in ((child, 1), (parent, 0)):
            result = helpers.invoke([*options, "complete-action-request", request_id, finish])

            assert result.exit_code == 0, result.exception
            _, _, status, *requests = _session_cells(result.stdout)
            assert status["tasks"] == status["pending_action_requests"] == len(requests) == remaining

    def test_details_resolves_the_omitted_value_for_each_request_owner(
        self, options: list[str], nested_requests: tuple[str, str]
    ) -> None:
        details = helpers.invoke([*options, "details"])

        assert details.exit_code == 0, details.exception
        _, parent, child = _session_cells(details.stdout)
        assert (parent["action_request_id"], child["action_request_id"]) == nested_requests
        for request, expected in ((parent, "parent"), (child, "child")):
            transitions = request["transitions"]
            assert isinstance(transitions, list)
            assert [choice["inputs"][0]["default"] for choice in transitions] == [expected, expected]

    @pytest.mark.parametrize(
        ("assignments", "expected_parent", "expected_value"),
        [([], "parent!\n", "parent"), (["--var", "result=a=b", "--var", "suffix="], "a=b\n", "a=b")],
    )
    def test_suspended_destination_runs_once_after_the_active_workflow_finishes(
        self,
        options: list[str],
        nested_requests: tuple[str, str],
        assignments: list[str],
        expected_parent: str,
        expected_value: str,
    ) -> None:
        parent, child = nested_requests
        finish = "@/workflows/retry.donna.md:finish"
        deferred = helpers.invoke([*options, "complete-action-request", parent, finish, *assignments])
        assert deferred.exit_code == 0, deferred.exception
        expected = _session_cells(deferred.stdout)
        status, request = expected
        assert status["queued_work_units"] == 1
        assert not status["can_continue"]
        assert status["pending_action_requests"] == 1
        assert request["action_request_id"] == child

        for command in ("details", "continue"):
            result = helpers.invoke([*options, command])
            assert result.exit_code == 0, result.exception
            assert _session_cells(result.stdout) == expected

        resumed = helpers.invoke([*options, "complete-action-request", child, finish])
        assert resumed.exit_code == 0, resumed.exception
        first, child_result, second, parent_result, idle = _session_cells(resumed.stdout)
        assert [first["content"], second["content"]] == ["child!\n", expected_parent]
        assert child_result["type"] == parent_result["type"] == "workflow_result"
        assert child_result["outputs"] == {"result": {"type": "string", "value": "child"}}
        assert parent_result["outputs"] == {"result": {"type": "string", "value": expected_value}}
        assert idle["tasks"] == idle["queued_work_units"] == idle["pending_action_requests"] == 0

    def test_resumed_parent_failure_discards_the_finished_child_result(
        self, tmp_path: pathlib.Path, options: list[str], nested_requests: tuple[str, str]
    ) -> None:
        parent, child = nested_requests
        script = "@/workflows/retry.donna.md:script"
        deferred = helpers.invoke([*options, "complete-action-request", parent, script, "--var", "attempt=1"])
        assert deferred.exit_code == 0, deferred.exception

        failed = helpers.invoke([*options, "complete-action-request", child, "@/workflows/retry.donna.md:finish"])

        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.run_script_execution_failed"
        assert error["section_id"] == "script"
        saved = json.loads((tmp_path / ".session/donna/state.json").read_bytes())
        assert saved["action_requests"] == []
        [remaining] = saved["tasks"]
        assert remaining["variables"] == {"result": {"type": "string", "value": "parent"}}
        [queued] = saved["work_units"]
        assert queued["visit"]["task_id"] == remaining["id"]
        assert queued["visit"]["operation_id"] == script
        assert queued["awaiting_retry"]

    def test_missing_output_retries_only_finish_with_the_accepted_inputs(
        self, tmp_path: pathlib.Path, options: list[str]
    ) -> None:
        path = tmp_path / "workflows/results.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Results
```toml donna
[contract]
outputs = ["x", "y"]
[vars.x]
type = "string"
[vars.y]
type = "integer"
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
```
Choose {{ donna.lib.goto("finish") }}.

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
[contract]
inputs = ["x"]
```
Done.
""",
            encoding="utf-8",
        )
        started = helpers.invoke([*options, "run", str(path)])
        assert started.exit_code == 0, started.exception
        _, request = _session_cells(started.stdout)
        request_id = str(request["action_request_id"])
        finish = "@/workflows/results.donna.md:finish"

        failed = helpers.invoke([*options, "complete-action-request", request_id, finish, "--var", "x="])

        assert failed.exit_code == 3, failed.exception
        assert not failed.stderr
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.missing_output"
        assert error["variable_name"] == "y"
        assert error["variable_type"] == "integer"
        assert "donna continue --var y=" in str(error["content"])
        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        [status] = _session_cells(details.stdout)
        assert status["pending_action_requests"] == 0
        assert status["failed_operation_id"] == finish

        resumed = helpers.invoke([*options, "continue", "--var", "y=+000"])

        assert resumed.exit_code == 0, resumed.exception
        message, returned, idle = _session_cells(resumed.stdout)
        assert message["content"] == "Done.\n"
        assert returned["type"] == "workflow_result"
        assert returned["outputs"] == {"x": {"type": "string", "value": ""}, "y": {"type": "integer", "value": "0"}}
        assert idle["tasks"] == idle["queued_work_units"] == idle["pending_action_requests"] == 0

    def test_suspended_completion_leaves_failed_child_script_queued_without_retrying(
        self, tmp_path: pathlib.Path, options: list[str], nested_requests: tuple[str, str]
    ) -> None:
        parent, child = nested_requests
        failed = helpers.invoke(
            [*options, "complete-action-request", child, "@/workflows/retry.donna.md:script", "--var", "attempt=0"]
        )
        assert failed.exit_code == 3, failed.exception
        [error] = _session_cells(failed.stdout)
        assert error["code"] == "donna.workflows.run_script_execution_failed"
        state_path = tmp_path / ".session/donna/state.json"
        before = json.loads(state_path.read_bytes())
        [failed_unit] = before["work_units"]

        deferred = helpers.invoke([*options, "complete-action-request", parent, "@/workflows/retry.donna.md:finish"])

        assert deferred.exit_code == 0, deferred.exception
        [status] = _session_cells(deferred.stdout)
        assert status["queued_work_units"] == 2
        assert status["can_continue"]
        after = json.loads(state_path.read_bytes())
        assert after["tasks"] == before["tasks"]
        assert after["action_requests"] == []
        script, finish = after["work_units"]
        assert script == failed_unit
        assert finish["visit"]["task_id"] == before["tasks"][0]["id"]
        assert finish["visit"]["operation_id"] == "@/workflows/retry.donna.md:finish"

    @pytest.fixture
    def pending_completion(
        self, tmp_path: pathlib.Path, options: list[str], pending_request: dict[str, object]
    ) -> tuple[list[str], pathlib.Path]:
        command = [*options, "complete-action-request", str(pending_request["action_request_id"])]
        return command, tmp_path / ".session/donna/state.json"

    def test_rejects_task_id_in_place_of_request_id(self, pending_completion: tuple[list[str], pathlib.Path]) -> None:
        command, state = pending_completion
        before = state.read_bytes()
        [request] = json.loads(before)["action_requests"]

        result = helpers.invoke([*command[:-1], request["task_id"], "@/workflows/retry.donna.md:finish"])

        assert result.exit_code == 2, result.exception
        assert "AR-" in result.output
        assert state.read_bytes() == before

    @pytest.mark.parametrize("args", [["--var", "result"], ["--var", "result=a", "--var", "result=b"]])
    def test_bad_assignments_leave_the_request_pending(
        self, pending_completion: tuple[list[str], pathlib.Path], args: list[str]
    ) -> None:
        command, state_path = pending_completion
        before = state_path.read_bytes()

        result = helpers.invoke([*command, "@/workflows/retry.donna.md:finish", *args])

        assert result.exit_code == 1, result.exception
        assert not result.stderr
        [error] = _session_cells(result.stdout)
        assert error["code"] == "invalid_arguments"
        assert "--var" in str(error["content"])
        assert "donna run" not in str(error["content"])
        assert state_path.read_bytes() == before

    @pytest.mark.parametrize(
        ("section", "args", "code"),
        [
            ("finish", ["--var", "attempt=1"], "donna.workflows.unexpected_operation_input"),
            ("script", [], "donna.workflows.missing_operation_input"),
            ("script", ["--var", "attempt="], "donna.workflows.invalid_operation_input_value"),
        ],
    )
    def test_rejects_inputs_against_only_the_chosen_destination_before_applying_any_assignment(
        self, pending_completion: tuple[list[str], pathlib.Path], section: str, args: list[str], code: str
    ) -> None:
        command, state_path = pending_completion
        destination = f"@/workflows/retry.donna.md:{section}"
        before = state_path.read_bytes()

        result = helpers.invoke([*command, destination, "--var", "result=changed", *args])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        [error] = _session_cells(result.stdout)
        assert error["code"] == code
        assert error["operation_id"] == destination
        assert error["variable_name"] == "attempt"
        assert state_path.read_bytes() == before

    @pytest.mark.parametrize("args", [[], ["--var", "attempt=1"]])
    def test_rejects_a_destination_whose_input_declaration_was_removed(
        self, tmp_path: pathlib.Path, pending_completion: tuple[list[str], pathlib.Path], args: list[str]
    ) -> None:
        command, state_path = pending_completion
        before = state_path.read_bytes()
        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8")
        path.write_text(source.replace("[vars.attempt]", "[vars.renamed]"), encoding="utf-8")

        result = helpers.invoke([*command, "@/workflows/retry.donna.md:script", *args])

        assert result.exit_code == 3, result.exception
        [error] = _session_cells(result.stdout)
        assert error["code"] == "donna.workflows.undeclared_operation_input"
        assert error["section_id"] == "script"
        assert error["variable_name"] == "attempt"
        assert state_path.read_bytes() == before

    @pytest.mark.parametrize("selected", ["finish", "script"])
    def test_rejects_completion_when_any_listed_destination_is_missing(
        self, tmp_path: pathlib.Path, pending_completion: tuple[list[str], pathlib.Path], selected: str
    ) -> None:
        command, state = pending_completion
        before = state.read_bytes()
        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8")
        path.write_text(source.replace('id = "script"', 'id = "renamed"'), encoding="utf-8")

        rejected = helpers.invoke([*command, f"@/workflows/retry.donna.md:{selected}"])

        assert rejected.exit_code == 3, rejected.exception
        [error] = cell_payloads(helpers.json_lines(rejected.stdout))
        assert error["code"] == "donna.workflows.invalid_transition_destination"
        assert error["section_id"] == "ask"
        assert error["destination_id"] == "script"
        assert command[-1] in str(error["content"])
        assert state.read_bytes() == before

        path.write_text(source, encoding="utf-8")
        result = helpers.invoke([*command, "@/workflows/retry.donna.md:finish"])

        assert result.exit_code == 0, result.exception
        message, _, status = _session_cells(result.stdout)
        assert message["content"] == "parent!\n"
        assert status["tasks"] == status["pending_action_requests"] == 0
        assert json.loads(state.read_bytes())["action_requests"] == []

    def test_details_reports_removal_of_all_choices_and_leaves_request_pending(
        self, tmp_path: pathlib.Path, options: list[str], pending_completion: tuple[list[str], pathlib.Path]
    ) -> None:
        _, state_path = pending_completion
        before = state_path.read_bytes()
        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8")
        for target in ("script", "finish"):
            source = source.replace('{{ donna.lib.goto("' + target + '") }}', target)
        path.write_text(source, encoding="utf-8")

        result = helpers.invoke([*options, "details"])

        assert result.exit_code == 3, result.exception
        [error] = _session_cells(result.stdout)
        assert error["code"] == "donna.workflows.no_action_destinations"
        assert error["section_id"] == "ask"
        assert error["artifact_id"] == "@/workflows/retry.donna.md"
        assert state_path.read_bytes() == before

    def test_details_reports_invalid_destination_and_leaves_request_pending(
        self, tmp_path: pathlib.Path, options: list[str], pending_completion: tuple[list[str], pathlib.Path]
    ) -> None:
        _, state_path = pending_completion
        before = state_path.read_bytes()
        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8")
        path.write_text(source.replace('[vars.suffix]\ntype = "string"\ndefault = "!"\n', ""), encoding="utf-8")

        result = helpers.invoke([*options, "details"])

        assert result.exit_code == 3, result.exception
        [error] = _session_cells(result.stdout)
        assert error["code"] == "donna.workflows.undeclared_operation_input"
        assert error["variable_name"] == "suffix"
        assert error["section_id"] == "finish"
        assert state_path.read_bytes() == before

    def test_self_transition_requires_a_fresh_local_input(self, tmp_path: pathlib.Path, options: list[str]) -> None:
        path = tmp_path / "workflows/loop.donna.md"
        path.parent.mkdir()
        path.write_text(
            """# Loop
```toml donna
start = "ask(x=y)"
[vars.y]
type = "string"
default = "first"
```

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
[vars.x]
type = "string"
[contract]
inputs = ["x"]
```
Received {{ donna.lib.task_variable("x") }}.
{{ donna.lib.goto("ask") }}
""",
            encoding="utf-8",
        )
        started = helpers.invoke([*options, "run", str(path)])
        assert started.exit_code == 0, started.exception
        _, request = _session_cells(started.stdout)
        assert "Received first." in str(request["content"])
        assert request["transitions"] == [
            {"next_operation": "@/workflows/loop.donna.md:ask", "inputs": [{"name": "x", "type": "string"}]}
        ]
        request_id = str(request["action_request_id"])
        command = [*options, "complete-action-request", request_id, "@/workflows/loop.donna.md:ask"]
        state_path = tmp_path / ".session/donna/state.json"
        before = state_path.read_bytes()

        rejected = helpers.invoke(command)

        assert rejected.exit_code == 3, rejected.exception
        [error] = _session_cells(rejected.stdout)
        assert error["code"] == "donna.workflows.missing_operation_input"
        assert error["variable_name"] == "x"
        assert state_path.read_bytes() == before
        accepted = helpers.invoke([*command, "--var", "x=second"])
        assert accepted.exit_code == 0, accepted.exception
        _, next_request = _session_cells(accepted.stdout)
        assert "Received second." in str(next_request["content"])

    @pytest.mark.parametrize("destination", ["@/workflows/retry.donna.md:ask", "@/workflows/other.donna.md:script"])
    def test_rejected_transition_preserves_pending_request(
        self, options: list[str], pending_request: dict[str, object], destination: str
    ) -> None:
        request_id = str(pending_request["action_request_id"])
        result = helpers.invoke([*options, "complete-action-request", request_id, destination])

        assert result.exit_code == 3, result.exception
        [error] = [r for r in helpers.json_lines(result.stdout) if r.get("type") == "error"]
        assert error["code"] == "donna.machine.invalid_operation_transition"
        assert error["operation_id"] == "@/workflows/retry.donna.md:ask"
        assert error["next_operation_id"] == destination

        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        [status, request] = helpers.json_lines(details.stdout)
        assert status["pending_action_requests"] == 1
        assert status["queued_work_units"] == 0
        assert cell_payloads([request]) == cell_payloads([pending_request])

    def test_continue_retries_failed_script_without_repeating_request(
        self, tmp_path: pathlib.Path, options: list[str], pending_request: dict[str, object]
    ) -> None:
        request_id = str(pending_request["action_request_id"])
        command = [*options, "complete-action-request", request_id, "@/workflows//retry.donna.md:script"]
        result = helpers.invoke([*command, "--var", "result=changed", "--var", "attempt=+0051"])

        assert result.exit_code == 3, result.exception
        [error] = [r for r in helpers.json_lines(result.stdout) if r.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_execution_failed"
        assert error["section_id"] == "script"

        repeated = helpers.invoke([*options, "continue"])
        assert repeated.exit_code == 3, repeated.exception
        for inspection in ("status", "details"):
            details = helpers.invoke([*options, inspection])
            assert details.exit_code == 0, details.exception
            [status] = _session_cells(details.stdout)
            assert status["pending_action_requests"] == 0
            assert status["queued_work_units"] == 1
            assert status["can_continue"]
            assert status["failed_operation_id"] == "@/workflows/retry.donna.md:script"

        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8")
        path.write_text(source.replace("#!./missing-interpreter", "#!/bin/sh"), encoding="utf-8")
        continued = helpers.invoke([*options, "continue"])

        assert continued.exit_code == 0, continued.exception
        records = helpers.json_lines(continued.stdout)
        assert any(r.get("content") == "Script retried changed 51!\n" for r in records)
        assert not any("action_request_id" in r for r in records)
        assert records[-1]["tasks"] == 0
        assert records[-1]["queued_work_units"] == 0
        assert records[-1]["pending_action_requests"] == 0
