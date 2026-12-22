from pathlib import Path

import pytest

from donna.cli.tests import helpers

WORKFLOW = "@/workflows/review.donna.md"
SOURCE = """# Check changes

```toml donna
hints = ["common"]
vars.scope.type = "string"
vars.scope.default = "API"
contract.inputs = ["scope"]
```

## Draft

```toml donna
id = "draft"
kind = "donna.lib.request_action"
hints = ["names", "common"]
vars.local.type = "string"
vars.local.default = "proposal"
```

Write the {{ donna.lib.task_variable("local") }} and proceed to {{ donna.lib.goto("review") }}.

## Review

```toml donna
id = "review"
kind = "donna.lib.request_action"
```

Review the changes and go to {{ donna.lib.goto("finish") }}.

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
```

Done.

## Naming rules

```toml donna
id = "names"
kind = "donna.lib.hint"
```

Use descriptive names.

## Common rules

```toml donna
id = "common"
kind = "donna.lib.hint"
```

Check {{ donna.lib.task_variable("scope") }}.
"""


@pytest.fixture
def workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    helpers.write_config(tmp_path)
    path = tmp_path / "workflows" / "review.donna.md"
    path.parent.mkdir()
    path.write_text(SOURCE, encoding="utf-8")
    return path


def _requests(*arguments: str) -> list[dict[str, object]]:
    result = helpers.invoke(["-p", "automation", *arguments])
    assert result.exit_code == 0, result.stdout
    assert not result.stderr
    return [
        cell for cell in helpers.json_lines(result.stdout) if "action_request_id" in cell or cell.get("type") == "hint"
    ]


def _assert_shared_hints(text: str, protocol: str, *, requests: int) -> None:
    separator = "=" if protocol == "llm" else ": "
    lines = text.splitlines()
    ids = [line.split(separator, 1)[1] for line in lines if line.startswith(f"action_request_id{separator}")]
    hints = [line for line in lines if line.startswith(f"action_request_ids{separator}")]
    assert len(set(ids)) == len(ids) == requests
    assert len(hints) == 2
    for hint in hints:
        positions = [hint.index(request_id) for request_id in ids]
        assert positions == sorted(positions)


@pytest.mark.usefixtures("workflow")
class TestRun:
    def test_shows_only_selected_hints_in_section_order_before_their_request(self) -> None:
        names, common, draft = _requests("run", WORKFLOW)

        request_id = str(draft["action_request_id"])
        assert [names["hint_id"], common["hint_id"]] == ["names", "common"]
        assert common["action_request_ids"] == names["action_request_ids"] == [request_id]
        assert common["title"] == "Common rules"
        assert common["content"] == "Check API.\n"
        assert names["content"] == "Use descriptive names.\n"
        assert "Use descriptive names." not in str(draft["content"])
        assert draft["transitions"] == [{"next_operation": f"{WORKFLOW}:review", "inputs": []}]

        common, review = _requests("complete-action-request", request_id, f"{WORKFLOW}:review")

        assert common["hint_id"] == "common"
        assert common["action_request_ids"] == [review["action_request_id"]]
        assert review["action_request_id"] != request_id
        assert _requests("complete-action-request", str(review["action_request_id"]), f"{WORKFLOW}:finish") == []

    @pytest.mark.parametrize("protocol", ["llm", "human"])
    def test_keeps_hint_titles_and_request_ids_with_their_own_content(self, protocol: str) -> None:
        result = helpers.invoke(["-p", protocol, "run", WORKFLOW])

        assert result.exit_code == 0
        text = result.stdout
        assert text.index("Naming rules") < text.index("Use descriptive names.") < text.index("Common rules")
        assert text.index("Common rules") < text.index("Check API.") < text.index("Write the proposal")
        if protocol == "llm":
            assert text.count("kind=hint\n") == 2
            assert text.rindex("kind=hint\n") < text.index("kind=action_request\n")
        _assert_shared_hints(text, protocol, requests=1)

    def test_missing_value_blocks_only_the_request_needing_it_and_allows_retry(self, workflow: Path) -> None:
        source = SOURCE.replace('contract.inputs = ["scope"]', 'vars.report.type = "string"')
        source = source.replace('hints = ["names", "common"]', "hints = []")
        source = source.replace('id = "review"', 'id = "review"\nhints = ["names"]')
        source = source.replace("Use descriptive names.", '{{ donna.lib.task_variable("report") }}')
        workflow.write_text(source, encoding="utf-8")
        _, draft = _requests("run", WORKFLOW)

        result = helpers.invoke(
            ["-p", "automation", "complete-action-request", str(draft["action_request_id"]), f"{WORKFLOW}:review"]
        )

        assert result.exit_code == 3
        [error] = [cell for cell in helpers.json_lines(result.stdout) if "code" in cell]
        assert error["code"] == "donna.workflows.unassigned_hint_variable"
        assert error["variable_name"] == "report"
        status = helpers.invoke(["-p", "automation", "status"])
        [record] = helpers.json_lines(status.stdout)
        assert record["pending_action_requests"] == 0
        assert record["failed_operation_id"] == f"{WORKFLOW}:review"

        names, _, review = _requests("continue", "--var", "report=Ready")
        assert names["content"] == "Ready\n"
        assert names["action_request_ids"] == [review["action_request_id"]]


@pytest.mark.usefixtures("workflow")
class TestDetails:
    def test_run_and_details_show_hints_selected_only_with_the_current_task(self, workflow: Path) -> None:
        source = SOURCE.replace('["common"]', '[{% if current_task is defined %}"common"{% endif %}]')
        workflow.write_text(source.replace('["names", "common"]', "[]"), encoding="utf-8")

        hint, draft = _requests("run", WORKFLOW)
        refreshed, pending = _requests("details")

        assert hint["hint_id"] == refreshed["hint_id"] == "common"
        assert hint["content"] == refreshed["content"] == "Check API.\n"
        assert hint["action_request_ids"] == refreshed["action_request_ids"] == [draft["action_request_id"]]
        assert pending["action_request_id"] == draft["action_request_id"]

    def test_rechecks_conditional_hint_references_without_changing_the_pending_request(
        self, workflow: Path, tmp_path: Path
    ) -> None:
        _, _, original = _requests("run", WORKFLOW)
        state_path = tmp_path / ".session" / "donna" / "state.json"
        saved = state_path.read_bytes()
        conditional = "{% if current_task is defined %}{{ donna.lib.task_variable('local') }}{% endif %}"
        source = SOURCE.replace("Use descriptive names.", conditional)
        workflow.write_text(source, encoding="utf-8")

        result = helpers.invoke(["-p", "automation", "details"])

        assert result.exit_code == 3
        [error] = [cell for cell in helpers.json_lines(result.stdout) if "code" in cell]
        assert error["code"] == "donna.workflows.undeclared_hint_variable"
        assert error["section_id"] == "names"
        assert error["variable_name"] == "local"
        assert f"Pending action request {original['action_request_id']}" in str(error["content"])
        assert state_path.read_bytes() == saved

        workflow.write_text(source.replace("'local'", "'scope'"), encoding="utf-8")
        corrected, _, pending = _requests("details")
        assert corrected["content"] == "API\n"
        assert corrected["action_request_ids"] == [pending["action_request_id"]]
        assert pending["action_request_id"] == original["action_request_id"]
        assert state_path.read_bytes() == saved

    def test_reloads_hint_references_and_bodies_but_preserves_the_request(
        self, workflow: Path, tmp_path: Path
    ) -> None:
        _, _, original = _requests("run", WORKFLOW)
        state_path = tmp_path / ".session" / "donna" / "state.json"
        saved = state_path.read_bytes()
        assert b"Use descriptive names." not in saved
        source = SOURCE.replace('hints = ["names", "common"]', "hints = []")
        source = source.replace("Check {{", "Inspect {{").replace("Write the", "Discard the")
        workflow.write_text(source, encoding="utf-8")

        hint, pending = _requests("details")

        assert pending["action_request_id"] == original["action_request_id"]
        assert hint["action_request_ids"] == [pending["action_request_id"]]
        assert pending["content"] == original["content"]
        assert "Write the proposal" in str(pending["content"])
        assert hint["content"] == "Inspect API.\n"
        assert state_path.read_bytes() == saved

    def test_groups_only_matching_renderings_across_suspended_and_active_runs(self, workflow: Path) -> None:
        _, _, original = _requests("run", WORKFLOW, "--var", "scope=parent")
        _requests("run", WORKFLOW, "--var", "scope=child")

        names, first, parent, second, child = _requests("details")

        assert parent["action_request_id"] == original["action_request_id"] != child["action_request_id"]
        request_ids = [parent["action_request_id"], child["action_request_id"]]
        assert names["hint_id"] == "names"
        assert names["action_request_ids"] == request_ids
        assert first["content"] == "Check parent.\n"
        assert first["action_request_ids"] == [parent["action_request_id"]]
        assert second["content"] == "Check child.\n"
        assert second["action_request_ids"] == [child["action_request_id"]]

        workflow.write_text(SOURCE.replace('{{ donna.lib.task_variable("scope") }}', "all"), encoding="utf-8")
        names, common, parent, child = _requests("details")

        assert names["action_request_ids"] == common["action_request_ids"] == request_ids
        assert common["content"] == "Check all.\n"
        assert [parent["action_request_id"], child["action_request_id"]] == request_ids

    def test_keeps_identical_hints_from_different_artifacts_separate(self, workflow: Path) -> None:
        workflow.with_name("other.donna.md").write_text(SOURCE, encoding="utf-8")
        _requests("run", WORKFLOW)
        _requests("run", "@/workflows/other.donna.md")

        names, common, first, other_names, other_common, second = _requests("details")

        assert first["action_request_id"] != second["action_request_id"]
        assert names["action_request_ids"] == common["action_request_ids"] == [first["action_request_id"]]
        assert other_names["action_request_ids"] == other_common["action_request_ids"] == [second["action_request_id"]]

    @pytest.mark.parametrize("protocol", ["llm", "human"])
    def test_shows_all_associated_requests_on_each_shared_hint(self, protocol: str) -> None:
        _requests("run", WORKFLOW)
        _requests("run", WORKFLOW)

        result = helpers.invoke(["-p", protocol, "details"])

        assert result.exit_code == 0
        text = result.stdout
        assert text.count("Use descriptive names.") == text.count("Check API.") == 1
        assert text.count("Write the proposal") == 2
        _assert_shared_hints(text, protocol, requests=2)


class TestValidate:
    @pytest.mark.parametrize(
        ("original", "replacement", "error_name"),
        [
            ('["common"]', '["missing"]', "invalid_hint_reference"),
            ('["names", "common"]', '["review"]', "invalid_hint_reference"),
            ('["common"]', '["common", "common"]', "duplicate_hint_reference"),
            ('["names", "common"]', '["names", "names"]', "duplicate_hint_reference"),
            ('task_variable("scope")', 'task_variable("local")', "undeclared_hint_variable"),
            ('task_variable("scope")', 'task_variable("local") | upper', "undeclared_hint_variable"),
            ('goto("review")', 'goto("names")', "invalid_transition_destination"),
        ],
    )
    def test_rejects_invalid_hints_and_routes(
        self, workflow: Path, original: str, replacement: str, error_name: str
    ) -> None:
        workflow.write_text(SOURCE.replace(original, replacement), encoding="utf-8")

        result = helpers.invoke(["-p", "automation", "validate", WORKFLOW])

        assert result.exit_code == 3
        [error] = [cell for cell in helpers.json_lines(result.stdout) if "code" in cell]
        assert error["code"] == f"donna.workflows.{error_name}"

    @pytest.mark.parametrize("expression", ['donna.lib.goto("review")', 'donna.lib.goto("review") | upper'])
    def test_reports_the_forbidden_effect_in_the_hint(self, workflow: Path, expression: str) -> None:
        workflow.write_text(SOURCE.replace("Use descriptive names.", "{{ " + expression + " }}"), encoding="utf-8")

        result = helpers.invoke(["-p", "automation", "validate", WORKFLOW])

        assert result.exit_code == 3
        [error] = [cell for cell in helpers.json_lines(result.stdout) if "code" in cell]
        assert error["code"] == "donna.workspaces.forbidden_directive_effect"
        assert error["section_id"] == "names"
        assert error["section_kind"] == "donna.lib.hint"
        assert error["effect"] == "transition"

    def test_undefined_condition_cannot_silently_change_routes(self, workflow: Path) -> None:
        choice = (
            '{% if require_review %}{{ donna.lib.goto("review") }}'
            '{% else %}{{ donna.lib.goto("finish") }}{% endif %}'
        )
        workflow.write_text(SOURCE.replace('{{ donna.lib.goto("review") }}', choice), encoding="utf-8")

        result = helpers.invoke(["-p", "automation", "validate", WORKFLOW])

        assert result.exit_code == 3
        [error] = [cell for cell in helpers.json_lines(result.stdout) if "code" in cell]
        assert error["code"] == "donna.workspaces.template_render_failed"
        assert error["artifact_id"] == WORKFLOW
        assert "require_review" in str(error["reason"])
