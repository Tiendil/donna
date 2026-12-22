import json
import pathlib
import shlex

import pytest
from llm_tool_cli.core.errors import InvalidIdentifierFormat
from llm_tool_cli.output.journal import NoopJournalProcessor
from llm_tool_cli.paths import resolve_project_root
from llm_tool_cli.paths.errors import InvalidProjectPath
from llm_tool_cli.protocol.tests.helpers import assert_error_cells, cell_payloads
from pytest_mock import MockerFixture

from donna.cli.tests import helpers
from donna.context.state import StateCache
from donna.domain.artifact_ids import ArtifactId
from donna.domain.internal_ids import ActionRequestId
from donna.workspaces.errors import ArtifactNotFound


def _write_contract_workflow(project: pathlib.Path) -> pathlib.Path:
    path = project / "workflows/test.donna.md"
    path.parent.mkdir()
    path.write_text(
        """# Example

```toml donna
[vars.internal]
type = "string"
default = "private"
[vars.count]
type = "integer"
default = 0
[vars.result]
type = "string"
description = "Final report."
[vars.name]
type = "string"
description = "Name to check."
[vars.note]
type = "string"
default = ""
[contract]
inputs = ["name", "note", "count"]
outputs = ["result", "count"]
```

{{ 'Rendered summary.' }}

## Ask

```toml donna
id = "ask"
kind = "donna.lib.request_action"
```

Check {{ donna.lib.task_variable("name") }}, then {{ donna.lib.goto("finish") }}.

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
[vars.local]
type = "string"
[contract]
inputs = ["result", "local"]
```

Done.
""",
        encoding="utf-8",
    )
    return path


class TestList:
    def test_skips_linked_workflows(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)
        (tmp_path / "workflows/linked.donna.md").symlink_to(tmp_path / "workflows/test.donna.md")
        (tmp_path / "workflows/cycle").symlink_to(tmp_path / "workflows")

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "list"])

        assert result.exit_code == 0
        assert [r["artifact_id"] for r in helpers.json_lines(result.stdout) if "artifact_id" in r] == [
            "@/workflows/test.donna.md"
        ]

    def test_rejects_linked_workflow_directory(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        (tmp_path / "workflows").symlink_to(tmp_path)

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "list"])

        assert result.exit_code == 3
        assert any(r.get("code") == "invalid_project_path" for r in helpers.json_lines(result.stdout))

    def test_config_home_marker__loads_project_in_home(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)
        mocker.patch.dict("os.environ", {"HOME": str(tmp_path)})

        result = helpers.invoke(["--config", "~/donna.toml", "-p", "automation", "list"])

        assert result.exit_code == 0
        records = helpers.json_lines(result.stdout)
        assert any(record.get("artifact_id") == "@/workflows/test.donna.md" for record in records)

    def test_lists_discovered_artifacts_with_selected_protocol(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)

        result = helpers.invoke(["--config", str(config_path), "-p", "llm", "list"])

        assert result.exit_code == 0
        assert "kind=artifact_status" in result.output
        assert "artifact_id=@/workflows/test.donna.md" in result.output
        assert "artifact_title=Test Workflow" in result.output

    def test_automation_returns_the_rendered_description_without_config(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path, description="First paragraph.\n\n\nSecond paragraph.")

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "list"])

        assert result.exit_code == 0
        [artifact] = [record for record in helpers.json_lines(result.stdout) if "artifact_id" in record]
        assert artifact["content"] == "First paragraph.\n\nSecond paragraph.\n"

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_workflow_with_inputs_still_has_a_compact_summary(self, tmp_path: pathlib.Path, protocol: str) -> None:
        config_path = helpers.write_config(tmp_path)
        _write_contract_workflow(tmp_path)

        result = helpers.invoke(["--config", str(config_path), "-p", protocol, "list"])

        assert result.exit_code == 0, result.exception
        assert "Rendered summary." in result.stdout
        assert "Name to check." not in result.stdout
        assert "Final report." not in result.stdout
        assert "--var" not in result.stdout
        if protocol == "automation":
            [artifact] = [record for record in helpers.json_lines(result.stdout) if "artifact_id" in record]
            assert "inputs" not in artifact
            assert "outputs" not in artifact


class TestDescribe:
    @pytest.mark.parametrize("protocol", ["human", "llm"])
    def test_run_template_and_guidance_for_workflow_variables(self, tmp_path: pathlib.Path, protocol: str) -> None:
        config = helpers.write_config(tmp_path)
        workflow = _write_contract_workflow(tmp_path)

        result = helpers.invoke(["--config", str(config), "-p", protocol, "describe", str(workflow)])

        assert result.exit_code == 0, result.exception
        assert not result.stderr
        assert "Rendered summary." in result.stdout
        assert f"donna -p {protocol} --config {config} run @/workflows/test.donna.md" in result.stdout
        assert "--var 'name=<string>'" in result.stdout
        assert "[--var 'note=<string>']" in result.stdout
        assert "[--var 'count=<integer>']" in result.stdout
        assert result.stdout.count("--var '") == 3
        assert "Name to check." in result.stdout
        assert "Final report." in result.stdout
        assert "private" not in result.stdout
        assert "Done." not in result.stdout
        assert not (tmp_path / ".session/donna").exists()

    @pytest.mark.parametrize("protocol", ["human", "llm"])
    def test_no_inputs__runnable_command_uses_selected_config_and_normalized_workflow(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, protocol: str
    ) -> None:
        config = helpers.write_config(tmp_path).rename(tmp_path / "custom config.toml")
        path = helpers.write_workflow(tmp_path, path="workflows/user's workflow: draft.donna.md")
        monkeypatch.chdir(path.parent)

        result = helpers.invoke(["--config", str(config), "-p", protocol, "describe", path.name])

        assert result.exit_code == 0, result.exception
        [command] = [line for line in result.stdout.splitlines() if line.startswith("donna ")]
        assert shlex.split(command) == [
            "donna",
            "-p",
            protocol,
            "--config",
            str(config),
            "run",
            "@/workflows/user's workflow: draft.donna.md",
        ]
        assert "--var" not in result.stdout

    def test_automation_uses_declared_contract_even_when_the_workflow_is_running(self, tmp_path: pathlib.Path) -> None:
        options = ["--config", str(helpers.write_config(tmp_path)), "-p", "automation"]
        workflow = str(_write_contract_workflow(tmp_path))
        started = helpers.invoke([*options, "run", workflow, "--var", "name=active", "--var", "count=42"])
        assert started.exit_code == 0, started.exception
        assert any("action_request_id" in record for record in helpers.json_lines(started.stdout))

        result = helpers.invoke([*options, "describe", workflow])

        assert result.exit_code == 0, result.exception
        assert not result.stderr
        [artifact] = [record for record in helpers.json_lines(result.stdout) if "artifact_id" in record]
        assert artifact["artifact_id"] == "@/workflows/test.donna.md"
        assert artifact["artifact_title"] == "Example"
        assert artifact["artifact_kind"] == "donna.lib.workflow"
        assert artifact["content"] == "Rendered summary.\n"
        assert artifact["inputs"] == [
            {"name": "name", "type": "string", "description": "Name to check."},
            {"name": "note", "type": "string", "default": ""},
            {"name": "count", "type": "integer", "default": "0"},
        ]
        assert artifact["outputs"] == [
            {"name": "result", "type": "string", "description": "Final report."},
            {"name": "count", "type": "integer"},
        ]

    def test_automation_returns_empty_arrays_for_omitted_contract(self, tmp_path: pathlib.Path) -> None:
        config = helpers.write_config(tmp_path)
        workflow = helpers.write_workflow(tmp_path)

        result = helpers.invoke(["--config", str(config), "-p", "automation", "describe", str(workflow)])

        assert result.exit_code == 0, result.exception
        [artifact] = [record for record in helpers.json_lines(result.stdout) if "artifact_id" in record]
        assert artifact["inputs"] == []
        assert artifact["outputs"] == []

    @pytest.mark.parametrize("path", ["workflows/missing.donna.md", "hidden/other.donna.md"])
    def test_rejects_missing_or_invisible_workflows(self, tmp_path: pathlib.Path, path: str) -> None:
        config = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path, path="hidden/other.donna.md")
        artifact_id = ArtifactId(f"@/{path}")

        result = helpers.invoke(["--config", str(config), "-p", "automation", "describe", artifact_id])

        assert result.exit_code == 3, result.exception
        assert not result.stderr
        [error] = cell_payloads([record for record in helpers.json_lines(result.stdout) if "message" not in record])
        expected = ArtifactNotFound(artifact_id=artifact_id)
        assert error["type"] == "error"
        assert error["code"] == expected.code
        assert error["artifact_id"] == artifact_id
        assert expected.format_message() in str(error["content"])
        assert all(hint in str(error["content"]) for hint in expected.ways_to_fix)
        assert not (tmp_path / ".session/donna").exists()


class TestRender:
    def test_analysis_exposes_directive_data_without_their_runtime_values(self, tmp_path: pathlib.Path) -> None:
        config = helpers.write_config(tmp_path)
        workflow = _write_contract_workflow(tmp_path)

        result = helpers.invoke(
            ["--config", str(config), "-p", "automation", "render", "--mode", "analysis", str(workflow)]
        )

        assert result.exit_code == 0, result.exception
        [content] = [
            cell["content"] for cell in helpers.json_lines(result.stdout) if cell.get("type") == "rendered_artifact"
        ]
        assert isinstance(content, str)
        assert '$$donna {"variable_references":["name"]} donna$$' in content
        assert '$$donna {"transitions":["finish"]} donna$$' in content

    def test_leading_space_selects_the_exact_filename(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path, path="workflows/draft.donna.md")
        selected = helpers.write_workflow(tmp_path, path="workflows/ draft.donna.md", title="Draft")
        monkeypatch.chdir(selected.parent)

        result = helpers.invoke(
            ["--config", str(config_path), "-p", "automation", "render", "--mode", "view", selected.name]
        )

        assert result.exit_code == 0, result.exception
        assert str(helpers.json_lines(result.stdout)[-1]["content"]).startswith("# Draft\n")

    def test_home_relative_artifact_argument(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)
        monkeypatch.setenv("HOME", str(tmp_path))

        result = helpers.invoke(
            ["--config", str(config_path), "render", "--mode", "view", "~/workflows/test.donna.md"]
        )

        assert result.exit_code == 0
        assert "# Test Workflow" in result.stdout

    def test_config_home_marker__uses_resolved_project_for_artifact_paths(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)
        mocker.patch.dict("os.environ", {"HOME": str(tmp_path)})

        result = helpers.invoke(["--config", "~/donna.toml", "render", "--mode", "view", "@/workflows/test.donna.md"])

        assert result.exit_code == 0
        assert "# Test Workflow" in result.stdout

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    @pytest.mark.parametrize("mode", ["view", "execute", "analysis"])
    @pytest.mark.parametrize("with_session", [False, True])
    def test_renders_markdown_as_protocol_cell(  # noqa: CCR001
        self, tmp_path: pathlib.Path, protocol: str, mode: str, with_session: bool
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        template = "{{ 'Expanded café 日本語' }}"
        workflow_path = helpers.write_workflow(tmp_path, description=template)
        source = "    " + workflow_path.read_text(encoding="utf-8") + "\t  "
        workflow_path.write_text(source + "\n", encoding="utf-8")
        expected = source.replace(template, "Expanded café 日本語")
        if with_session:
            initialized = helpers.invoke(["--config", str(config_path), "-p", "automation", "new-session"])
            assert initialized.exit_code == 0, initialized.exception

        result = helpers.invoke(
            ["--config", str(config_path), "-p", protocol, "render", "--mode", mode, "@/workflows/test.donna.md"]
        )

        assert result.exit_code == 0, result.exception
        assert not result.stderr
        if protocol == "automation":
            records = [json.loads(line) for line in result.stdout.splitlines()]
            assert len(records) == 2
            assert cell_payloads(records[-1:]) == [{"type": "rendered_artifact", "content": expected}]
            assert records[0]["message"] == f"Render artifact `@/workflows/test.donna.md` in `{mode}` mode"
            assert records[0]["current_task_id"] is None
        elif protocol == "human":
            assert result.stdout.endswith(expected.strip() + "\n\n")
        else:
            assert "--DONNA-CELL " in result.stdout
            assert "kind=rendered_artifact\n" in result.stdout
            assert "media_type=text/markdown\n" in result.stdout
            assert "type=rendered_artifact\n" in result.stdout
            assert expected.strip() in result.stdout
        assert (tmp_path / ".session" / "donna" / "state.json").is_file() == with_session


class TestValidate:
    @pytest.mark.parametrize(
        ("expression", "id_type"),
        [('{{ donna.lib.task_variable("42") }}', "VariableName"), ('{{ donna.lib.goto("42") }}', "SectionId")],
    )
    def test_invalid_directive_identifier(self, tmp_path: pathlib.Path, expression: str, id_type: str) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path, description=expression)

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "validate", "--all"])

        assert result.exit_code == 3, result.exception
        expected = InvalidIdentifierFormat(id_type=id_type, value="42", extra_chars=".-")
        records = helpers.json_lines(result.stdout)
        [error] = cell_payloads([record for record in records if record.get("type") == "error"])
        assert error["code"] == expected.code
        assert error["id_type"] == expected.id_type
        assert error["value"] == expected.value
        assert error["extra_chars"] == expected.extra_chars
        content = str(error["content"])
        assert expected.format_message() in content
        assert all(hint.format(error=expected) in content for hint in expected.ways_to_fix)

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_invalid_goto_reports_the_action_section(self, tmp_path: pathlib.Path, command: str) -> None:
        config_path = helpers.write_config(tmp_path)
        path = _write_contract_workflow(tmp_path)
        path.write_text(
            path.read_text(encoding="utf-8").replace('donna.lib.goto("finish")', 'donna.lib.goto("absent")'),
            encoding="utf-8",
        )
        inputs = ["--var", "name=active"] if command == "run" else []

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(path), *inputs])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.workflows.invalid_transition_destination"
        assert error["artifact_id"] == "@/workflows/test.donna.md"
        assert error["section_id"] == "ask"
        assert error["field"] == "transitions"
        assert error["destination_id"] == "absent"

    @pytest.mark.parametrize("command", ["validate", "run"])
    @pytest.mark.parametrize("section_id", ["primary", "ask"])
    def test_rejects_text_section_reusing_workflow_or_action_id(
        self, tmp_path: pathlib.Path, command: str, section_id: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        path = _write_contract_workflow(tmp_path)
        with path.open("a", encoding="utf-8") as workflow:
            workflow.write(f'\n## Notes\n\n```toml donna\nid = "{section_id}"\n```\n')
        inputs = ["--var", "name=active"] if command == "run" else []

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(path), *inputs])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "donna.artifacts.duplicate_section_id"
        assert error["artifact_id"] == "@/workflows/test.donna.md"
        assert error["section_id"] == section_id
        assert not (tmp_path / ".session/donna/state.json").exists()

    @pytest.mark.parametrize("command", ["validate", "run"])
    def test_reports_each_invalid_automatic_transition_once_in_document_order(
        self, tmp_path: pathlib.Path, command: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        path = helpers.write_workflow(tmp_path)
        routes = [("publish", "send"), ("archive", "backup")]
        with path.open("a", encoding="utf-8") as workflow:
            for section_id, destination in routes:
                workflow.write(
                    f'\n## {section_id}\n\n```toml donna\nid = "{section_id}"\nkind = "donna.lib.output"\n'
                    f'next = "{destination}()"\n```\n'
                )

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", command, str(path)])

        assert result.exit_code == 3, result.exception
        errors = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert [(error["section_id"], error["destination_id"]) for error in errors] == routes
        for error in errors:
            assert error["code"] == "donna.workflows.invalid_transition_destination"
            assert error["artifact_id"] == "@/workflows/test.donna.md"
            assert error["field"] == "next"
        assert not (tmp_path / ".session/donna/state.json").exists()

    def test_reports_padded_section_ids_in_workflow_config(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        path = helpers.write_workflow(tmp_path)
        path.write_text(
            path.read_text(encoding="utf-8").replace('\nid = "finish"', '\nid = " finish "'), encoding="utf-8"
        )

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "validate", "--all"])

        assert result.exit_code == 3, result.exception
        [error] = [record for record in helpers.json_lines(result.stdout) if record.get("type") == "error"]
        assert error["code"] == "invalid_identifier_format"
        assert error["id_type"] == "SectionId"
        assert error["value"] == " finish "
        assert "@/workflows/test.donna.md > Finish > id" in str(error["content"])

    @pytest.mark.parametrize("all_artifacts", [False, True])
    def test_collected_errors__are_reported_once_without_journaling(
        self, tmp_path: pathlib.Path, all_artifacts: bool, mocker: MockerFixture
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        artifact_ids = ["@/workflows/first.donna.md", "@/workflows/second.donna.md"]
        for artifact_id in artifact_ids:
            workflow_path = helpers.write_workflow(tmp_path, path=artifact_id.removeprefix("@/"))
            workflow_path.write_text(
                workflow_path.read_text(encoding="utf-8").replace('start = "finish()"', 'start = "missing()"'),
                encoding="utf-8",
            )
        initialized = helpers.invoke(["--config", str(config_path), "-p", "automation", "new-session"])
        assert initialized.exit_code == 0
        selection = ["--all"] if all_artifacts else artifact_ids
        process = mocker.spy(NoopJournalProcessor, "process")

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "validate", *selection])

        assert result.exit_code == 3
        assert not result.stderr
        records = helpers.json_lines(result.stdout)
        diagnostics = [record for record in records if record.get("type") == "error"]
        assert [record["artifact_id"] for record in diagnostics] == artifact_ids
        for error in diagnostics:
            assert error["code"] == "donna.workflows.invalid_transition_destination"
            assert error["section_id"] == "workflow"
            assert error["field"] == "start"
            assert error["destination_id"] == "missing"
        process.assert_called_once()
        assert process.call_args.args[1].message == records[0]["message"]
        assert "type" not in process.call_args.args[1].attributes
        assert len(records) == len(diagnostics) + 1
        assert records[0]["actor_id"] == "automation"
        assert not any(record.get("type") == "operation_succeeded" for record in records)

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    @pytest.mark.parametrize("selection", [["--all"], ["@/workflows/test.donna.md"]])
    def test_invalid_workflow__uses_shared_error_exit_code(
        self, tmp_path: pathlib.Path, protocol: str, selection: list[str]
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        workflow_path = helpers.write_workflow(tmp_path)
        workflow_path.write_text(
            workflow_path.read_text(encoding="utf-8").replace('start = "finish()"', 'start = "missing()"'),
            encoding="utf-8",
        )

        result = helpers.invoke(["--config", str(config_path), "-p", protocol, "validate", *selection])

        assert result.exit_code == 3
        if protocol == "automation":
            assert not result.stderr
            records = helpers.json_lines(result.stdout)
            assert any(record.get("type") == "error" for record in records)
            assert not any(record.get("type") == "operation_succeeded" for record in records)
        else:
            assert ("Error: " if protocol == "human" else "kind=error\n") in result.stdout
            assert not result.stderr
            assert "All artifacts are valid" not in result.stdout

    def test_all_option_validates_every_discovered_artifact(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "validate", "--all"])

        assert result.exit_code == 0
        records = helpers.json_lines(result.output)
        assert records[-1]["content"] == "All artifacts are valid"
        assert records[-1]["type"] == "operation_succeeded"

    @pytest.mark.parametrize("value", ["@/workflows/test.donna.md", "@/workflows//test.donna.md"])
    def test_explicit_artifact_argument_is_normalized(self, tmp_path: pathlib.Path, value: str) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)

        result = helpers.invoke(
            [
                "--config",
                str(config_path),
                "-p",
                "llm",
                "validate",
                value,
            ]
        )

        assert result.exit_code == 0
        assert "`@/workflows/test.donna.md`" in result.stdout
        assert "kind=operation_succeeded" in result.output
        assert "type=operation_succeeded" in result.output

    def test_rejects_all_option_combined_with_artifact_argument(
        self, tmp_path: pathlib.Path, mocker: MockerFixture
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)
        load = mocker.spy(StateCache, "load")

        result = helpers.invoke(["--config", str(config_path), "validate", "--all", "@/workflows/test.donna.md"])

        assert result.exit_code == 2
        assert "Pass artifact ids or --all, not both." in result.output
        load.assert_not_called()

    def test_rejects_missing_selection(self, tmp_path: pathlib.Path, mocker: MockerFixture) -> None:
        config_path = helpers.write_config(tmp_path)
        load = mocker.spy(StateCache, "load")

        result = helpers.invoke(["--config", str(config_path), "validate"])

        assert result.exit_code == 2
        assert "Pass artifact ids or --all." in result.output
        load.assert_not_called()


class TestParseArtifactIdArgument:
    @pytest.mark.parametrize("spelling", ["identifier", "absolute", "relative"])
    def test_rejects_internal_link_for_all_input_spellings(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, spelling: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        helpers.write_workflow(tmp_path)
        link = tmp_path / "workflows/linked.donna.md"
        link.symlink_to(tmp_path / "workflows/test.donna.md")
        monkeypatch.chdir(tmp_path)
        value = {
            "identifier": "@/workflows/linked.donna.md",
            "relative": "workflows/linked.donna.md",
            "absolute": str(link),
        }[spelling]

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", "validate", value])

        assert result.exit_code == 3
        assert_error_cells(
            [r for r in helpers.json_lines(result.stdout) if r.get("type") == "error"],
            [InvalidProjectPath(path=str(link))],
        )

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_target_symlink_loop_uses_invalid_path_diagnostic(self, tmp_path: pathlib.Path, protocol: str) -> None:
        config_path = helpers.write_config(tmp_path)
        link = tmp_path / "loop"
        link.symlink_to(link)
        target = link / "workflow.donna.md"

        result = helpers.invoke(["--config", str(config_path), "-p", protocol, "validate", str(target)])

        assert result.exit_code == 3
        if protocol == "automation":
            records = helpers.json_lines(result.stdout)
            diagnostics = [record for record in records if record.get("code") == "invalid_project_path"]
            assert len(diagnostics) == 1
            assert diagnostics[0]["path"] == str(target)
            assert "cause" not in diagnostics[0]
            assert not result.stderr
        else:
            assert str(target) in result.stdout

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    def test_root_resolution_failure_uses_shared_diagnostic(
        self, tmp_path: pathlib.Path, mocker: MockerFixture, protocol: str
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        root = tmp_path / "loop"
        root.symlink_to(root)
        failure = resolve_project_root(root)
        mocker.patch("llm_tool_cli.paths.filesystem.resolve_project_root", return_value=failure)

        result = helpers.invoke(["--config", str(config_path), "-p", protocol, "validate", "@/workflow.donna.md"])

        assert result.exit_code == 3
        error = failure.unwrap_err()[0]
        if protocol == "automation":
            records = helpers.json_lines(result.stdout)
            assert_error_cells(
                [record for record in records if record.get("code") == "path_resolution_failed"], [error]
            )
            assert not result.stderr
        else:
            assert error.format_message() in result.stdout

    @pytest.mark.parametrize("command", [["describe"], ["render", "--mode", "view"], ["validate"], ["run"]])
    def test_invalid_path_uses_shared_automation_diagnostic(self, tmp_path: pathlib.Path, command: list[str]) -> None:
        config_path = helpers.write_config(tmp_path)
        value = "@/../outside.donna.md"

        result = helpers.invoke(["--config", str(config_path), "-p", "automation", *command, value])

        assert result.exit_code == 3
        records = helpers.json_lines(result.stdout)
        diagnostic = [record for record in records if record.get("code") == "invalid_project_path"]
        assert_error_cells(diagnostic, [InvalidProjectPath(path=value)])
        assert result.stderr == ""

    @pytest.mark.parametrize("protocol", ["human", "llm"])
    def test_invalid_path_uses_shared_stdout_diagnostic(
        self, tmp_path: pathlib.Path, protocol: str, mocker: MockerFixture
    ) -> None:
        config_path = helpers.write_config(tmp_path)
        value = "@/workflows/test.donna.md/"
        load = mocker.spy(StateCache, "load")

        result = helpers.invoke(["--config", str(config_path), "-p", protocol, "validate", value])

        assert result.exit_code == 3
        assert InvalidProjectPath(path=value).format_message() in result.stdout
        assert "kind=domain_error" not in result.stdout
        load.assert_not_called()

    def test_rejects_unsupported_artifact_extension(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        (tmp_path / "workflows").mkdir()
        (tmp_path / "workflows" / "test.md").write_text("# Test\n", encoding="utf-8")

        result = helpers.invoke(["--config", str(config_path), "render", "--mode", "view", "@/workflows/test.md"])

        assert result.exit_code != 0
        assert "Unsupported artifact extension" in result.output


class TestParseArtifactSectionIdArgument:
    def test_invalid_artifact_path_uses_shared_diagnostic(self, tmp_path: pathlib.Path) -> None:
        config_path = helpers.write_config(tmp_path)
        value = "@/../workflow.donna.md"

        result = helpers.invoke(
            [
                "--config",
                str(config_path),
                "-p",
                "automation",
                "complete-action-request",
                str(ActionRequestId.build(1)),
                value + ":finish",
            ]
        )

        assert result.exit_code == 3
        records = helpers.json_lines(result.stdout)
        assert_error_cells(
            [record for record in records if record.get("code") == "invalid_project_path"],
            [InvalidProjectPath(path=value)],
        )

    @pytest.mark.parametrize("section", ["---", " finish", "finish "])
    def test_invalid_section_retains_domain_diagnostic(self, tmp_path: pathlib.Path, section: str) -> None:
        config_path = helpers.write_config(tmp_path)

        result = helpers.invoke(
            [
                "--config",
                str(config_path),
                "-p",
                "automation",
                "complete-action-request",
                str(ActionRequestId.build(1)),
                f"@/workflow.donna.md:{section}",
            ]
        )

        assert result.exit_code == 3
        records = helpers.json_lines(result.stdout)
        assert any(record.get("code") == "donna.domain.invalid_id_format" for record in records)
