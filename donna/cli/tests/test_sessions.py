import pathlib

import pytest
from llm_tool_cli.protocol.tests.helpers import cell_payloads

from donna.cli.tests import helpers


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


class TestRun:
    @pytest.fixture
    def script_workflow(self, tmp_path: pathlib.Path) -> pathlib.Path:
        path = tmp_path / "workflows" / "script.donna.md"
        path.parent.mkdir()
        path.write_text(
            r"""# Workflow

## Capture
```toml donna
id = "capture"
kind = "donna.lib.run_script"
save_stdout_to = "output-1.0"
goto_on_success = "ask"
goto_on_failure = "finish"
goto_on_code = {"2" = "finish"}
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
            assert str(request["content"]).endswith(" @/workflows/script.donna.md:finish\n")

    @pytest.mark.parametrize("command", ["validate", "run"])
    @pytest.mark.parametrize("field", ["save_stdout_to", "save_stderr_to"])
    def test_rejects_padded_capture_name_before_execution(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path, command: str, field: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        source = script_workflow.read_text(encoding="utf-8")
        script_workflow.write_text(
            source.replace('save_stdout_to = "output-1.0"', f'{field} = " output-1.0 "'), encoding="utf-8"
        )

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(script_workflow)])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.domain.invalid_identifier_format"
        assert error["id_type"] == "VariableName"
        assert error["value"] == " output-1.0 "
        assert f"@/workflows/script.donna.md > Capture > {field}" in str(error["content"])
        assert "Run script `Capture`" not in result.stdout

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_rejects_padded_exit_code_alongside_valid_key(
        self, tmp_path: pathlib.Path, script_workflow: pathlib.Path, command: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        source = script_workflow.read_text(encoding="utf-8")
        script_workflow.write_text(
            source.replace('{"2" = "finish"}', '{"2" = "finish", " 2 " = "ask"}'), encoding="utf-8"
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

## Ask
```toml donna
id = "ask"
kind = "donna.lib.request_action"
```
{{ donna.lib.goto("script") }}

## Script
```toml donna
id = "script"
kind = "donna.lib.run_script"
goto_on_success = "finish"
goto_on_failure = "ask"
save_stdout_to = "result"
```
```sh donna script
#!./missing-interpreter
printf 'Script retried'
```

## Finish
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
{{ donna.lib.task_variable("result") }}
""",
            encoding="utf-8",
        )
        result = helpers.invoke([*options, "run", str(path)])
        assert result.exit_code == 0, result.exception
        [request] = [r for r in helpers.json_lines(result.stdout) if "action_request_id" in r]
        return request

    @pytest.mark.parametrize("destination", ["@/workflows/retry.donna.md:finish", "@/workflows/other.donna.md:script"])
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
        result = helpers.invoke(
            [*options, "complete-action-request", request_id, "@/workflows//retry.donna.md:script"]
        )

        assert result.exit_code == 3, result.exception
        [error] = [r for r in helpers.json_lines(result.stdout) if r.get("type") == "error"]
        assert error["code"] == "donna.workflows.run_script_execution_failed"
        assert error["section_id"] == "script"

        details = helpers.invoke([*options, "details"])
        assert details.exit_code == 0, details.exception
        [status] = helpers.json_lines(details.stdout)
        assert status["pending_action_requests"] == 0
        assert status["queued_work_units"] == 1

        path = tmp_path / "workflows/retry.donna.md"
        source = path.read_text(encoding="utf-8")
        path.write_text(source.replace("#!./missing-interpreter", "#!/bin/sh"), encoding="utf-8")
        continued = helpers.invoke([*options, "continue"])

        assert continued.exit_code == 0, continued.exception
        records = helpers.json_lines(continued.stdout)
        assert any("Script retried" in str(r.get("content")) for r in records)
        assert not any("action_request_id" in r for r in records)
        assert records[-1]["tasks"] == 0
        assert records[-1]["queued_work_units"] == 0
        assert records[-1]["pending_action_requests"] == 0
