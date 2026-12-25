import json
import re
from pathlib import Path

import pytest
from llm_tool_cli.core.result import Ok
from llm_tool_cli.paths import ResolvedProjectPath
from llm_tool_cli.protocol.tests.helpers import cell_payloads
from pytest_mock import MockerFixture

from donna.cli.tests import helpers
from donna.domain.artifact_ids import ArtifactId
from donna.machine.errors import SessionStateUnreadable
from donna.workspaces import sessions
from donna.workspaces.errors import ArtifactNotFound, ArtifactUnreadable, OutputWriteFailed, SessionReadFailed

WORKFLOW = "@/workflows/test.donna.md"
CHILD = "@/workflows/child.donna.md"

REVIEW = """# Review

```toml donna
start = "review_step()"
hints = ["policy"]
diagram.label = "Inspection"
diagram.note = "Workflow note"
```

## Hidden prose

This is text.

## Original title

```toml donna
id = "review_step"
kind = "donna.lib.request_action"
hints = ["policy", "local"]
[diagram]
label = "Choose"
note = "Operation note"
choices = { done_step = "Approve", review_step = "Again" }
```

Secret instructions {{ donna.lib.goto("done_step") }} {{ donna.lib.goto("review_step") }}
{{ donna.lib.goto("done_step") }}

## Finish review

```toml donna
id = "done_step"
kind = "donna.lib.finish"
```

## Policy

```toml donna
id = "policy"
kind = "donna.lib.hint"
```

Secret policy.

## Original hint

```toml donna
id = "local"
kind = "donna.lib.hint"
diagram.label = "Local advice"
diagram.note = "Hint note"
```

Secret advice.
"""

PARENT = """# Publish

## Check article

```toml donna
id = "invoke_child"
kind = "donna.lib.run_workflow"
child = "./child.donna.md()"
next = "resume_step()"
```

## Release

```toml donna
id = "resume_step"
kind = "donna.lib.finish"
```
"""

MISSING_OUTPUT = """# Missing value

```toml donna
vars.value.type = "string"
contract.outputs = ["value"]
```

## Return value

```toml donna
id = "done"
kind = "donna.lib.finish"
```
"""


def _write(project: Path, content: str, artifact_id: str = WORKFLOW) -> Path:
    path = project / artifact_id.removeprefix("@/")
    path.parent.mkdir(exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _cells(options: list[str], *args: str, exit_code: int = 0) -> list[dict[str, object]]:
    result = helpers.invoke([*options, "-p", "automation", *args])

    assert result.exit_code == exit_code, (result.exception, result.stdout)
    assert not result.stderr
    return cell_payloads([record for record in helpers.json_lines(result.stdout) if "message" not in record])


def _source(options: list[str], command: str, *args: str) -> str:
    [cell] = _cells(options, "diagram", command, *args)
    assert cell["type"] == f"{command}_diagram"
    if command == "workflow":
        assert cell["artifact_id"] == WORKFLOW
    source = cell["content"]
    assert isinstance(source, str)
    assert "```" not in source
    if command == "session":
        assert not re.search(r"^\s*class(?:Def)? ", source, re.M)
    return source


def _assert_header(source: str, syntax: str, direction: str) -> None:
    assert source.startswith(f"---\nconfig:\n  {syntax}:\n    wrappingWidth: 400\n---\n{syntax} {direction}\n")


def _node_id(source: str, title: str) -> str:
    [declaration] = re.finditer(rf'^\s*(\w+)[({{\[][^"\n]*"[^"\n]*{re.escape(title)}', source, re.M)
    return declaration.group(1)


def _assert_border_class(source: str, name: str, color: str, *titles: str) -> None:
    assert source.count(f"classDef {name} stroke:{color},stroke-width:3px") == 1
    [ids] = re.findall(rf"^\s*class ([\w,]+) {name}$", source, re.M)
    assert sorted(ids.split(",")) == sorted(_node_id(source, title) for title in titles)


def _binding_edges(source: str) -> list[tuple[str, str, str]]:
    if re.search(r"^agentflow ", source, re.M):
        pattern = r'^\s*(\w+) -- "`([^`]+)`" --[>x] (\w+)$'
    else:
        pattern = r'^\s*(\w+) -->\|"`([^`]+)`"\| (\w+)$'
    edges = re.findall(pattern, source, re.M)
    assert sum(label.count("→") for _, label, _ in edges) == source.count("→")
    return edges


def _assert_shape(source: str, title: str, delimiters: tuple[str, str], shape: str) -> None:
    [line] = [line.strip() for line in source.splitlines() if title in line]
    if re.search(r"^agentflow ", source, re.M):
        assert f"shape: {shape} " in line
    else:
        opening, closing = delimiters
        assert line.startswith(_node_id(source, title) + opening + '"')
        assert line.endswith('"' + closing)


@pytest.fixture
def options(tmp_path: Path) -> list[str]:
    return ["--config", str(helpers.write_config(tmp_path))]


class TestDiagram:
    def test_protects_the_target_of_a_linked_state_file(self, tmp_path: Path, options: list[str]) -> None:
        destination = tmp_path / "saved.json"
        state = tmp_path / ".session/donna/state.json"
        state.parent.mkdir(parents=True)
        state.symlink_to(destination)
        _cells(options, "new-session")
        before = destination.read_bytes()

        [error] = _cells(options, "diagram", "session", "-o", str(destination), exit_code=3)

        assert error["type"] == "error"
        assert error["code"] == OutputWriteFailed(path=destination, reason="").code
        assert state.is_symlink()
        assert destination.read_bytes() == before

    @pytest.mark.parametrize("target", ["workflows/test.donna.md", ".session/donna/state.json"])
    @pytest.mark.parametrize("link", ["direct", "symlink", "hardlink"])
    def test_protects_workflows_and_session_state(
        self, tmp_path: Path, options: list[str], target: str, link: str
    ) -> None:
        helpers.write_workflow(tmp_path)
        _cells(options, "new-session")
        path = tmp_path / target
        before = path.read_bytes()
        destination = tmp_path / "diagram.mmd"
        if link == "symlink":
            destination.symlink_to(path)
        elif link == "hardlink":
            destination.hardlink_to(path)
        else:
            destination = path

        [error] = _cells(options, "diagram", "workflow", WORKFLOW, "-o", str(destination), exit_code=3)

        assert error["type"] == "error"
        assert error["code"] == OutputWriteFailed(path=destination, reason="").code
        assert error["path"] == str(destination)
        assert path.read_bytes() == before

    @pytest.mark.parametrize("command", [["workflow", WORKFLOW], ["session"]])
    @pytest.mark.parametrize("protocol", ["human", "llm"])
    def test_protocol_displays_mermaid_source(
        self, tmp_path: Path, options: list[str], command: list[str], protocol: str
    ) -> None:
        helpers.write_workflow(tmp_path)
        source = _source(options, *command).strip()

        result = helpers.invoke([*options, "-p", protocol, "diagram", *command])

        assert result.exit_code == 0, result.exception
        assert not result.stderr
        _assert_header(source, "flowchart", "TB")
        if protocol == "llm":
            assert f"kind={command[0]}_diagram\n" in result.stdout
            assert f"```mermaid\n{source}\n```" in result.stdout
        else:
            assert source in result.stdout
            assert "```" not in result.stdout
        assert not (tmp_path / ".session/donna").exists()

    @pytest.mark.parametrize("command", [["workflow", WORKFLOW], ["session"]])
    @pytest.mark.parametrize("syntax", ["flowchart", "agentflow"])
    def test_frontmatter_flags_only_change_the_yaml_header(
        self, tmp_path: Path, options: list[str], command: list[str], syntax: str
    ) -> None:
        _write(tmp_path, REVIEW)
        args = [*command, "--syntax", syntax, "--direction", "LR"]
        output = tmp_path / "diagram.mmd"

        default = _source(options, *args)
        omitted = _source(options, *args, "--no-frontmatter")
        restored = _source(options, *args, "--no-frontmatter", "--frontmatter")
        _cells(options, "diagram", *args, "--frontmatter", "--no-frontmatter", "-o", str(output))

        _assert_header(default, syntax, "LR")
        assert restored == default
        assert omitted.startswith(f"{syntax} LR\n")
        assert omitted == default.partition("\n---\n")[2]
        assert output.read_bytes() == omitted.encode("utf-8")

    @pytest.mark.parametrize(("command", "flag"), [(["workflow", WORKFLOW], "-o"), (["session"], "--output")])
    def test_output_writes_raw_source_in_place_of_diagram_cell(
        self, tmp_path: Path, options: list[str], command: list[str], flag: str
    ) -> None:
        helpers.write_workflow(tmp_path, title="Café")
        output = tmp_path / "diagram.svg"
        expected = _source(options, *command)

        [cell] = _cells(options, "diagram", *command, flag, str(output))

        assert cell["type"] == "operation_succeeded"
        assert output.read_bytes() == expected.encode("utf-8")
        assert not (tmp_path / ".session/donna").exists()

    def test_reports_write_error(self, options: list[str], tmp_path: Path) -> None:
        [error] = _cells(options, "diagram", "session", "-o", str(tmp_path), exit_code=3)

        assert error["type"] == "error"
        assert str(tmp_path) in str(error["content"])

    @pytest.mark.parametrize(
        "args",
        [
            ["workflow"],
            ["workflow", WORKFLOW, "--depth", "-1"],
            ["workflow", WORKFLOW, "--direction", "RL"],
            ["session", "--syntax", "invalid"],
            ["session", "--depth", "1"],
            ["session", "--bindings"],
            ["session", "--no-hints"],
            ["session", "--notes"],
        ],
    )
    def test_rejects_invalid_arguments(self, options: list[str], args: list[str]) -> None:
        result = helpers.invoke([*options, "diagram", *args])

        assert result.exit_code == 2, result.exception


class TestDiagramWorkflow:
    @pytest.mark.parametrize("target", ["@/hidden/test.donna.md", "@/workflows/absent.donna.md"])
    def test_rejects_invisible_or_missing_workflow(self, options: list[str], tmp_path: Path, target: str) -> None:
        helpers.write_workflow(tmp_path, path="hidden/test.donna.md")

        [error] = _cells(options, "diagram", "workflow", target, exit_code=3)

        assert error["type"] == "error"
        assert error["artifact_id"] == target
        assert error["code"] == ArtifactNotFound(artifact_id=ArtifactId(target)).code

    def test_validates_unexpanded_child(self, options: list[str], tmp_path: Path) -> None:
        _write(tmp_path, PARENT)
        _write(tmp_path, REVIEW, CHILD).write_bytes(b"\xff")

        [error] = _cells(options, "diagram", "workflow", WORKFLOW, exit_code=3)

        assert error["type"] == "error"
        assert error["artifact_id"] == CHILD
        assert error["code"] == ArtifactUnreadable(artifact_id=ArtifactId(CHILD), reason="").code

    @pytest.mark.parametrize("syntax", ["flowchart", "agentflow"])
    def test_shows_declared_choices_and_annotations_once(
        self, options: list[str], tmp_path: Path, syntax: str
    ) -> None:
        path = _write(tmp_path, REVIEW)
        command = ["workflow", str(path), "--syntax", syntax, "--direction", "LR"]

        source = _source(options, *command)

        assert source == _source(options, *command)
        _assert_header(source, syntax, "LR")
        assert '"Inspection"' in source and "Choose" in source and "Finish review" in source
        assert "review_step" not in source and "done_step" not in source
        assert source.count('"Approve"') == source.count('"Again"') == 1
        assert source.index("Approve") < source.index("Again")
        assert source.count("-->") == 3
        assert source.count("Policy") == source.count("Local advice") == 1
        assert "Workflow note" in source and "Operation note" in source and "Hint note" in source
        assert "-.-" in source
        _assert_shape(source, "Choose", ("[\\", "/]"), "trap-t")
        _assert_shape(source, "Finish review", ("([", "])"), "stadium")
        _assert_shape(source, "Inspection", ("([", "])"), "stadium")
        assert all(text not in source for text in ["Secret", "Hidden prose", "Original title", "Original hint"])
        assert path.read_text(encoding="utf-8") == REVIEW
        assert not (tmp_path / ".session/donna").exists()

    @pytest.mark.parametrize(
        ("flag", "detail"),
        [("ids", "review_step"), ("hints", "Local advice"), ("notes", "Operation note")],
    )
    def test_last_detail_flag_wins(self, options: list[str], tmp_path: Path, flag: str, detail: str) -> None:
        _write(tmp_path, REVIEW)

        omitted = _source(options, "workflow", WORKFLOW, f"--{flag}", f"--no-{flag}")
        shown = _source(options, "workflow", WORKFLOW, f"--no-{flag}", f"--{flag}")

        assert detail not in omitted and detail in shown
        if flag == "hints":
            assert "Hint note" not in omitted
        assert omitted.count("-->") == shown.count("-->") == 3
        assert _node_id(shown, "Choose") == _node_id(omitted, "Choose")

    @pytest.mark.parametrize("syntax", ["flowchart", "agentflow"])
    def test_script_outcomes_and_bindings_without_execution(
        self, options: list[str], tmp_path: Path, syntax: str
    ) -> None:
        _write(
            tmp_path,
            """# Check

```toml donna
vars.draft.type = "string"
vars.logfile.type = "string"
contract.inputs = ["draft"]
start = "check(input_text=draft)"
```

## Inspect

```toml donna
id = "check"
kind = "donna.lib.run_script"
vars.input_text.type = "string"
contract.inputs = ["input_text"]
arguments = ["$input_text"]
env.CHECK_INPUT = "input_text"
env."CHECK*`INPUT" = "input_text"
env."__LOG__ " = "input_text"
env."[log](file)" = "input_text"
capture.logfile = "stdout"
on_success = "stop()"
on_exit.7 = "stop()"
on_failure = "stop()"
```

```bash donna script
#!/bin/sh
touch should_never_run
```

## Unreachable

```toml donna
id = "unused"
kind = "donna.lib.output"
next = "stop()"
```

## Stop

```toml donna
id = "{{ 'stop' }}"
kind = "donna.lib.finish"
```
""",
        )
        command = ["workflow", WORKFLOW, "--syntax", syntax]

        source = _source(options, *command, "--no-bindings", "--bindings")
        plain = _source(options, *command, "--bindings", "--no-bindings")

        for diagram in (source, plain):
            assert diagram.index("Inspect") < diagram.index("Unreachable") < diagram.index("Stop")
            assert "Success" in diagram
            assert "Exit 7" in diagram
            assert "Failure" in diagram
            assert diagram.count("--x") == (2 if syntax == "agentflow" else 0)
            assert diagram.count("-->") == (3 if syntax == "agentflow" else 5)
            assert "should_never_run" not in diagram
        inspect = _node_id(source, "Inspect")
        stop = _node_id(source, "Stop")
        mappings = (
            "*input_text → arguments[0]*\n"
            "*input_text → env.CHECK_INPUT*\n"
            "*input_text → env.CHECK#42;#96;INPUT*\n"
            "*input_text → env.#95;#95;LOG#95;#95;#32;*\n"
            "*input_text → env.[log#93;(file)*\n"
            "*stdout → logfile*"
        )
        assert sorted(_binding_edges(source)) == sorted(
            [
                (_node_id(source, "Check"), "*draft → input_text*", inspect),
                (inspect, f"Success\n{mappings}", stop),
                (inspect, f"Exit 7\n{mappings}", stop),
                (inspect, f"Failure\n{mappings}", stop),
            ]
        )
        for binding in ("input_text", "draft", "logfile", "stdout", "CHECK_INPUT", "arguments[0]", "`"):
            assert binding not in plain
        _assert_shape(plain, "Inspect", ("[", "]"), "rect")
        _assert_shape(plain, "Unreachable", ("[/", "/]"), "lean-r")
        assert not (tmp_path / "should_never_run").exists()

    @pytest.mark.parametrize("syntax", ["flowchart", "agentflow"])
    def test_expanded_call_uses_child_start_and_returns_from_every_exit(
        self, options: list[str], tmp_path: Path, syntax: str
    ) -> None:
        with (tmp_path / "donna.toml").open("a", encoding="utf-8") as config:
            config.write("max_workflow_depth = 1\n")
        _write(tmp_path, PARENT)
        _write(
            tmp_path,
            """# Editorial

## Confirm

```toml donna
id = "confirm"
kind = "donna.lib.request_action"
diagram.shape = "stadium"
```
{{ donna.lib.goto("choose") }} {{ donna.lib.goto("choose") }}

## Decide

```toml donna
id = "choose"
kind = "donna.lib.request_action"
fsm_mode = "start"
```
{{ donna.lib.goto("accept") }} {{ donna.lib.goto("reject") }}

## Accept

```toml donna
id = "accept"
kind = "donna.lib.finish"
diagram.shape = "hex"
```

## Reject

```toml donna
id = "reject"
kind = "donna.lib.finish"
```
""",
            CHILD,
        )

        source = _source(options, "workflow", WORKFLOW, "--syntax", syntax, "--depth", "1", "--no-ids")

        _assert_shape(source, "Check article", ("[[", "]]"), "fr-rect")
        _assert_shape(source, "Confirm", ("([", "])"), "stadium")
        _assert_shape(source, "Decide", ("[\\", "/]"), "trap-t")
        _assert_shape(source, "Accept", ("{{", "}}"), "hex")
        _assert_shape(source, "Reject", ("([", "])"), "stadium")
        _assert_border_class(source, "start", "#1F81DE", "Publish", "Editorial")
        _assert_border_class(source, "finish", "#C56A00", "Release", "Accept", "Reject")
        edges = [(line.split()[0], line.split()[-1]) for line in source.splitlines() if "-->" in line]
        expected = [
            ("Publish", "Check article"),
            ("Check article", "Editorial"),
            ("Editorial", "Confirm"),
            ("Confirm", "Decide"),
            ("Decide", "Accept"),
            ("Decide", "Reject"),
            ("Accept", "Release"),
            ("Reject", "Release"),
        ]
        assert sorted(edges) == sorted((_node_id(source, a), _node_id(source, b)) for a, b in expected)

    @pytest.mark.parametrize("depth", ["0", "1"])
    def test_call_bindings_and_captures(self, options: list[str], tmp_path: Path, depth: str) -> None:
        _write(
            tmp_path,
            """# Publish

```toml donna
vars.draft.type = "string"
vars.saved.type = "string"
contract.inputs = ["draft"]
```

## Review

```toml donna
id = "review"
kind = "donna.lib.run_workflow"
child = "./child.donna.md(article=draft)"
capture.saved = "verdict"
next = "resume_step(status=child:verdict)"
```

## Release

```toml donna
id = "resume_step"
kind = "donna.lib.finish"
vars.status.type = "string"
contract.inputs = ["status"]
```
""",
        )
        _write(
            tmp_path,
            REVIEW.replace(
                'start = "review_step()"',
                'start = "review_step()"\nvars.article.type = "string"\nvars.verdict.type = "string"\n'
                'contract.inputs = ["article"]\ncontract.outputs = ["verdict"]',
            ),
            CHILD,
        )
        command = ["workflow", WORKFLOW, "--depth", depth]

        shown = _source(options, *command, "--ids")
        hidden = _source(options, *command, "--no-bindings", "--no-notes", "--no-hints", "--no-ids")

        assert '(["Publish"])' in shown and '(["Publish"])' in hidden
        caller = _node_id(shown, "Review")
        release = _node_id(shown, "Release")
        inputs = "*draft → child:article*"
        outputs = "*child:verdict → saved*\n*child:verdict → status*"
        if depth == "0":
            assert _binding_edges(shown) == [(caller, f"{inputs}\n{outputs}", release)]
        else:
            assert '(["Inspection"])' in shown and '(["Inspection"])' in hidden
            assert _binding_edges(shown) == [
                (caller, inputs, _node_id(shown, "Inspection")),
                (_node_id(shown, "Finish review"), outputs, release),
            ]
        assert CHILD in shown and CHILD not in hidden
        assert all(name not in hidden for name in ("draft", "child:article", "child:verdict", "saved", "status"))
        for detail in ("Workflow note", "Policy", "review_step"):
            assert (detail in shown) == (depth == "1")
            assert detail not in hidden

    @pytest.mark.parametrize(("syntax", "group"), [("flowchart", "subgraph"), ("agentflow", "flow")])
    def test_expands_each_call_site_and_keeps_recursion_collapsed(
        self, options: list[str], tmp_path: Path, syntax: str, group: str
    ) -> None:
        call = PARENT[PARENT.index("## Check") : PARENT.index("## Release")]
        _write(tmp_path, PARENT + call.replace("invoke_child", "second_call"))
        _write(tmp_path, PARENT.replace("Publish", "Nested").replace("Release", "Child exit"), CHILD)
        command = ["workflow", WORKFLOW, "--syntax", syntax]

        collapsed = _source(options, *command)
        expanded = _source(options, *command, "--depth", "8")

        assert "Nested" in collapsed and "child.donna.md" not in collapsed
        assert "Child exit" not in collapsed
        assert expanded.count("Child exit") == 2
        assert expanded.lower().count("recursive") == 2
        assert len(re.findall(rf"^\s*{group}\b", expanded, re.M)) >= 2
        assert expanded.count("-->") == 9
        assert len(set(re.findall(r"^\s*(\w+).*Child exit", expanded, re.M))) == 2

    @pytest.mark.parametrize("syntax", ["flowchart", "agentflow"])
    def test_escapes_titles_and_overrides(self, options: list[str], tmp_path: Path, syntax: str) -> None:
        _write(
            tmp_path,
            REVIEW.replace("Finish review", 'Café"] --> injected["bad')
            .replace("Operation note", r"Literal\n%%{init: {}}%%")
            .replace("Choose", "Choose <b>tag</b>")
            .replace("Approve", r"Allow<br/>\"| override --> target"),
        )

        source = _source(options, "workflow", WORKFLOW, "--syntax", syntax)

        assert "Café" in source and "injected" in source and "Literal" in source
        assert '"] --> injected' not in source and "%%{" not in source
        assert "tag" in source and "<b>" not in source
        assert "Allow" in source and "override" in source
        assert '"| override' not in source and "<br/>" not in source
        assert source.count("-->") == 3
        assert not re.search(r"^\s*injected\b", source, re.M)

    @pytest.mark.parametrize(
        ("target", "replacement", "location"),
        [
            ('label = "Choose"', 'shape = "unknown"', ("Original title", "diagram.shape")),
            ('label = "Choose"', "label = 12", ("Original title", "diagram.label")),
            ('label = "Choose"', 'label = ""', ("Original title", "diagram.label")),
            ('label = "Choose"', 'color = "red"', ("Original title", "diagram.color")),
            ('note = "Operation note"', "note = false", ("Original title", "diagram.note")),
            ('diagram.note = "Workflow note"', 'diagram.note = ""', ("Review", "diagram.note")),
            ('done_step = "Approve"', "done_step = 12", ("Original title", "diagram.choices.done_step")),
            ('done_step = "Approve"', 'done_step = ""', ("Original title", "diagram.choices.done_step")),
            ('diagram.label = "Inspection"', 'diagram.shape = "hex"', ("Review", "diagram.shape")),
            ('diagram.label = "Local advice"', 'diagram.shape = "hex"', ("Original hint", "diagram.shape")),
            (
                'kind = "donna.lib.finish"',
                'kind = "donna.lib.finish"\ndiagram.choices = {}',
                ("Finish review", "diagram.choices"),
            ),
            ("This is text.", "```toml donna\n[diagram]\n```", ("Hidden prose", "diagram")),
            ("This is text.", '```toml donna\n[diagram]\nlabel = "No"\n```', ("Hidden prose", "diagram")),
        ],
    )
    def test_rejects_invalid_settings_without_touching_destination(
        self, options: list[str], tmp_path: Path, target: str, replacement: str, location: tuple[str, str]
    ) -> None:
        _write(tmp_path, REVIEW.replace(target, replacement))
        output = tmp_path / "existing.md"
        output.write_bytes(b"keep")

        [error] = _cells(options, "diagram", "workflow", WORKFLOW, "-o", str(output), exit_code=3)

        assert error["type"] == "error"
        assert error["artifact_id"] == WORKFLOW
        assert (error["section_title"], error["field"]) == location
        assert output.read_bytes() == b"keep"

    def test_rejects_label_for_undeclared_choice(self, options: list[str], tmp_path: Path) -> None:
        _write(tmp_path, REVIEW.replace('done_step = "Approve"', 'unknown = "Approve"'))

        [error] = _cells(options, "diagram", "workflow", WORKFLOW, exit_code=3)

        assert error["type"] == "error"
        assert error["artifact_id"] == WORKFLOW
        assert error["section_id"] == "review_step"
        assert error["choice"] == "unknown"
        assert "diagram.choices.unknown" in str(error["content"])

    @pytest.mark.parametrize("syntax", ["flowchart", "agentflow"])
    @pytest.mark.parametrize("alias", ["hex", "hexagon", "diamond"])
    def test_shape_override(self, options: list[str], tmp_path: Path, syntax: str, alias: str) -> None:
        _write(tmp_path, REVIEW.replace("[diagram]", f'[diagram]\nshape = "{alias}"'))

        source = _source(options, "workflow", WORKFLOW, "--syntax", syntax)

        if alias == "diamond":
            _assert_shape(source, "Choose", ("{", "}"), "diam")
        else:
            _assert_shape(source, "Choose", ("{{", "}}"), "hex")
        assert source.count("Approve") == source.count("Again") == 1
        assert source.count("-->") == 3


class TestDiagramSession:
    def test_reports_a_directory_at_the_session_file_path(self, options: list[str], tmp_path: Path) -> None:
        state = ResolvedProjectPath(tmp_path / ".session/donna/state.json")
        state.mkdir(parents=True)

        [error] = _cells(options, "diagram", "session", exit_code=3)

        assert error["type"] == "error"
        assert error["code"] == SessionReadFailed(path=state, reason="").code
        assert error["path"] == str(state)
        assert state.is_dir()

    @pytest.mark.parametrize("data", [b"\xff", b'{"tasks":'])
    def test_unreadable_session_leaves_destination_untouched(
        self, options: list[str], tmp_path: Path, mocker: MockerFixture, data: bytes
    ) -> None:
        _cells(options, "new-session")
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()
        mocker.patch.object(sessions, "read_state", return_value=Ok(data))
        output = tmp_path / "previous.mmd"
        output.write_bytes(b"keep")

        [error] = _cells(options, "diagram", "session", "-o", str(output), exit_code=3)

        assert error["type"] == "error"
        assert error["code"] == SessionStateUnreadable(reason="").code
        assert output.read_bytes() == b"keep"
        assert state.read_bytes() == before

    @pytest.mark.parametrize("existing", [False, True])
    def test_idle_without_writing_state(self, options: list[str], tmp_path: Path, existing: bool) -> None:
        state = tmp_path / ".session/donna/state.json"
        if existing:
            _cells(options, "new-session")
        before = state.read_bytes() if existing else None

        source = _source(options, "session", "--syntax", "agentflow", "--direction", "LR")

        _assert_header(source, "agentflow", "LR")
        assert "idle" in source.lower()
        _assert_shape(source, "Idle", ("([", "])"), "stadium")
        assert "-->" not in source and "-.-" not in source
        assert (state.read_bytes() if state.exists() else None) == before

    def test_automatic_call_and_pending_request(self, options: list[str], tmp_path: Path) -> None:
        _write(tmp_path, PARENT)
        _write(tmp_path, REVIEW, CHILD)
        records = _cells(options, "run", WORKFLOW)
        [request] = [cell for cell in records if "action_request_id" in cell]
        assert "Secret instructions" in str(request["content"])
        assert "Choose" not in str(request)
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()

        source = _source(options, "session", "--no-ids", "--ids")
        plain = _source(options, "session", "--ids", "--no-ids")

        assert _source(options, "session") == plain
        task_ids = [task["id"] for task in json.loads(before)["tasks"]]
        for diagram in (source, plain):
            assert "Publish" in diagram and "Inspection" in diagram
            assert all(task_id in diagram for task_id in task_ids)
            assert "run_workflow" in diagram
            assert "Check article" in diagram
            assert "Release" in diagram
            assert "active" in diagram.lower() and "suspended" in diagram.lower()
            assert "pending" in diagram.lower() and str(request["action_request_id"]) in diagram
            assert "Choose" in diagram and "cannot continue" in diagram.lower()
            assert diagram.count("-->") == diagram.count("-.-") == 1
            assert all(text not in diagram for text in ["Secret", "Operation note", "Finish review"])
        for identifier in (WORKFLOW, CHILD, "invoke_child", "resume_step", "review_step"):
            assert identifier in source and identifier not in plain
        _assert_shape(plain, "Inspection", ("[[", "]]"), "fr-rect")
        _assert_shape(plain, "Choose", ("[\\", "/]"), "trap-t")
        assert state.read_bytes() == before

    def test_repeated_invocations_and_suspended_queue(self, options: list[str], tmp_path: Path) -> None:
        _write(tmp_path, REVIEW)
        records = _cells(options, "run", WORKFLOW)
        [first] = [str(cell["action_request_id"]) for cell in records if "action_request_id" in cell]
        _cells(options, "run", WORKFLOW)
        _cells(options, "complete-action-request", first, f"{WORKFLOW}:done_step")

        source = _source(options, "session", "--syntax", "agentflow")

        assert source.count("Inspection") == 2
        assert "queued" in source.lower() and "Finish review" in source
        _assert_shape(source, "Choose", ("[\\", "/]"), "trap-t")
        _assert_shape(source, "Finish review", ("[", "]"), "rect")
        assert first not in source and "cannot continue" in source.lower()
        assert "run" in source and "run_workflow" not in source
        assert source.count("-->") == 1 and source.count("-.-") == 2

    def test_retry_shown_once(self, options: list[str], tmp_path: Path) -> None:
        _write(tmp_path, MISSING_OUTPUT)
        _cells(options, "run", WORKFLOW, exit_code=3)

        source = _source(options, "session")

        assert source.count("Return value") == 1
        _assert_shape(source, "Return value", ("{{", "}}"), "hex")
        assert "retry" in source.lower() and "can continue" in source.lower()
        assert source.count("-.-") == 1

    def test_rejects_a_queued_operation_replaced_with_text(self, options: list[str], tmp_path: Path) -> None:
        _write(tmp_path, MISSING_OUTPUT)
        _cells(options, "run", WORKFLOW, exit_code=3)
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()
        _write(tmp_path, MISSING_OUTPUT.replace("donna.lib.finish", "donna.lib.text"))

        [error] = _cells(options, "diagram", "session", exit_code=3)

        assert error["type"] == "error"
        assert error["code"] == SessionStateUnreadable(reason="").code
        assert f"{WORKFLOW}:done" in str(error["reason"])
        assert state.read_bytes() == before

    @pytest.mark.parametrize("missing", ["workflow", "operation"])
    def test_invalid_saved_reference_is_an_error(self, options: list[str], tmp_path: Path, missing: str) -> None:
        path = _write(tmp_path, REVIEW)
        _cells(options, "run", WORKFLOW)
        state = tmp_path / ".session/donna/state.json"
        before = state.read_bytes()
        if missing == "workflow":
            path.unlink()
        else:
            _write(tmp_path, REVIEW.replace("review_step", "renamed"))

        [error] = _cells(options, "diagram", "session", exit_code=3)

        assert error["type"] == "error"
        assert WORKFLOW in str(error)
        assert state.read_bytes() == before
