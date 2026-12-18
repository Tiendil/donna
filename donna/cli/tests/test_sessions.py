import pathlib

import pytest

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
save_stdout_to = " output "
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
{{ donna.lib.task_variable(" output ") }}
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
