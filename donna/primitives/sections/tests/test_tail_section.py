import pytest
from llm_tool_cli.config.tests.fixtures import project_settings

from donna.domain.ids import VariableName
from donna.machine.operations import OperationMeta
from donna.machine.templates import RENDER_CONTEXT_VIEW
from donna.primitives.sections.finish_workflow import FinishWorkflow
from donna.primitives.sections.tail_section import (
    MarkdownTailSectionMixin,
    TailSectionOutsideH2,
    extract_task_variables,
)
from donna.primitives.tests import make
from donna.workspaces.markdown import SectionLevel
from donna.workspaces.markdown_parser import construct_artifact_from_markdown_source, parse_artifact_content
from donna.workspaces.tests import make as workspace_make
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config", "project_settings"]


class TestMarkdownTailSectionMixin:
    def test_markdown_construct_section__rejects_untitled_h1_before_config_validation(self) -> None:
        source = workspace_make.section_source(level=SectionLevel.h1, title=None)

        result = MarkdownTailSectionMixin().markdown_construct_section(workspace_make.ARTIFACT_ID, source, {})

        [error] = result.unwrap_err()
        assert isinstance(error, TailSectionOutsideH2)
        assert error.section_title == "<untitled>"

    @pytest.mark.usefixtures("project_settings", "default_workspace_config")
    @pytest.mark.parametrize(
        ("config", "default_kind"),
        [
            ('kind = "donna.lib.finish"', "workflow"),
            ('kind = "donna.lib.request_action"\nid = 42', "workflow"),
            ('kind = "donna.lib.output"\n[vars]', "workflow"),
            ('kind = "donna.lib.run_script"\n[vars.count]\ntype = "unknown"', "workflow"),
            ('kind = "donna.lib.text"\n[vars]', "workflow"),
            ("", "finish"),
            ("", "text"),
            ("id = 42", "text"),
        ],
    )
    def test_markdown_construct_section__rejects_explicit_and_default_tail_kinds_on_h1(
        self, config: str, default_kind: str
    ) -> None:
        result = construct_artifact_from_markdown_source(
            workspace_make.ARTIFACT_ID,
            f"# Review\n\n```toml donna\n{config}\n```\n",
            RENDER_CONTEXT_VIEW,
            default_section_kind=make.primitive_kind("donna.lib.text"),
            default_primary_section_kind=make.primitive_kind(f"donna.lib.{default_kind}"),
            default_primary_section_id=make.section_id("primary"),
        )

        [error] = result.unwrap_err()
        assert isinstance(error, TailSectionOutsideH2)
        assert error.artifact_id == workspace_make.ARTIFACT_ID
        assert error.section_title == "Review"

    def test_markdown_construct_section__builds_h2_operation(self) -> None:
        result = FinishWorkflow().markdown_construct_section(
            workspace_make.ARTIFACT_ID,
            workspace_make.section_source(level=SectionLevel.h2),
            {"id": "done", "kind": "donna.lib.finish"},
        )

        section = result.unwrap()
        assert section.id == make.section_id("done")
        assert isinstance(section.meta, OperationMeta)
        assert section.meta.vars == {}
        assert section.meta.referenced_variables == []

    @pytest.mark.usefixtures("project_settings", "default_workspace_config")
    @pytest.mark.parametrize(
        ("kind", "config"),
        [
            ("finish", ""),
            ("request_action", ""),
            ("output", 'next_operation_id = "next"'),
            ("run_script", 'goto_on_success = "next"\ngoto_on_failure = "next"'),
            ("run_workflow", 'workflow = "child.donna.md"\nnext_operation_id = "next"'),
        ],
    )
    def test_markdown_construct_section__retains_body_references_for_validation(self, kind: str, config: str) -> None:
        markdown = f'# Workflow\n\n## Step\n\n```toml donna\nid = "step"\nkind = "donna.lib.{kind}"\n{config}\n```\n'
        if kind == "run_script":
            markdown += "\n```sh donna script\n#!/bin/sh\nexit 0\n```\n"
        markdown += '\nRead {{ donna.lib.task_variable("x") }}.\n'

        result = construct_artifact_from_markdown_source(
            workspace_make.ARTIFACT_ID,
            markdown,
            RENDER_CONTEXT_VIEW,
            default_section_kind=make.primitive_kind("donna.lib.text"),
            default_primary_section_kind=make.primitive_kind("donna.lib.workflow"),
            default_primary_section_id=make.section_id("primary"),
        )

        _, operation = result.unwrap().sections
        assert isinstance(operation.meta, OperationMeta)
        assert operation.meta.referenced_variables == [VariableName("x")]


class TestExtractTaskVariables:
    @pytest.mark.usefixtures("project_settings", "default_workspace_config")
    @pytest.mark.parametrize("escape", ["e", "escape"])
    def test_html_escaping_keeps_the_reference_through_encoding(self, escape: str) -> None:
        markdown = '# Workflow\n\n## Finish\n\n{{ donna.lib.task_variable("x") | ' + escape + ' | encode("hex") }}'

        _, source = parse_artifact_content(workspace_make.ARTIFACT_ID, markdown, RENDER_CONTEXT_VIEW).unwrap()

        assert extract_task_variables(source) == [VariableName("x")]

    @pytest.mark.usefixtures("project_settings", "default_workspace_config")
    def test_recognizes_references_through_filter_chains(self) -> None:
        markdown = """# Workflow

## Finish

{{ donna.lib.task_variable("_x") | encode("base64") | escape("markdown") }}
{{ donna.lib.task_variable("y") | parse("json") | render("toml") }}
"""
        _, source = parse_artifact_content(workspace_make.ARTIFACT_ID, markdown, RENDER_CONTEXT_VIEW).unwrap()

        assert extract_task_variables(source) == [VariableName("_x"), VariableName("y")]

    @pytest.mark.usefixtures("project_settings", "default_workspace_config")
    def test_records_each_body_reference_once_in_first_use_order(self) -> None:
        markdown = """# Workflow

## Finish

Use {{ donna.lib.task_variable("_x") }} and `{{ donna.lib.task_variable("a.b-2") }}`.

```text
{{ donna.lib.task_variable("x_") }}
{{ donna.lib.task_variable("_x") }}
```
"""
        _, source = parse_artifact_content(workspace_make.ARTIFACT_ID, markdown, RENDER_CONTEXT_VIEW).unwrap()

        assert extract_task_variables(source) == [VariableName("_x"), VariableName("a.b-2"), VariableName("x_")]

    def test_ignores_other_directives_and_non_body_text(self) -> None:
        source = workspace_make.section_source_from_markdown(
            """# Workflow

## Step

```toml donna
description = "$$donna task_variable config donna$$"
```

```sh donna script
echo "$$donna task_variable script donna$$"
```

Choose $$donna goto done donna$$.
Ignore $$donna task_variable 42 donna$$.
""",
            section_index=1,
        )

        assert extract_task_variables(source) == []
