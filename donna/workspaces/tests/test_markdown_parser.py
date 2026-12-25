from typing import ClassVar

import pydantic
import pytest
import tomli
from llm_tool_cli.config.tests.fixtures import project_settings
from llm_tool_cli.core.errors import InvalidIdentifierFormat, error_scope
from llm_tool_cli.core.result import Err, Ok, Result
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import ArtifactId
from donna.domain.errors import InvalidVariableDefault
from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId, VariableName
from donna.domain.python_path import PythonPath
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig
from donna.machine.errors import DuplicateVariableReference, UnknownVariableType
from donna.machine.operations import OperationMeta, Transition
from donna.machine.primitives import Primitive
from donna.machine.templates import (
    RENDER_CONTEXT_VIEW,
    ArtifactRenderContext,
    Directive,
    DirectiveAnalysis,
    DirectiveEffect,
    RenderMode,
)
from donna.machine.templates_context import DirectiveContext
from donna.machine.tests import make as machine_make
from donna.presentation import Shape
from donna.primitives.sections.run_script import RunScript
from donna.primitives.sections.text import Text
from donna.workspaces import errors as workspace_errors
from donna.workspaces import markdown_parser
from donna.workspaces.markdown import CodeSource, SectionSource
from donna.workspaces.markdown_parser import MarkdownSectionMixin, construct_sections_from_markdown
from donna.workspaces.tests import make
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config", "project_settings"]

TEXT_KIND = PythonPath(NormalizedRawIdPath("donna.primitives.sections.text.Text"))
LIB_TEXT_KIND = PythonPath(NormalizedRawIdPath("donna.lib.text"))
LIB_WORKFLOW_KIND = PythonPath(NormalizedRawIdPath("donna.lib.workflow"))


class _CombinedDirective(Directive):
    def render_view(self, context: DirectiveContext, *argv: object) -> Result[object]:
        return Ok("Approve or revise")

    def render_analyze(self, context: DirectiveContext, *argv: object) -> Result[DirectiveAnalysis]:
        return Ok(
            DirectiveAnalysis(
                transitions=[SectionId("approve"), SectionId("revise")],
                variable_references=[VariableName("reviewer")],
            )
        )


combined = _CombinedDirective()


class _MarkdownPrimitive(MarkdownSectionMixin, Primitive):
    config_class: ClassVar[type[ArtifactSectionConfig]] = ArtifactSectionConfig


class _FailingMarkdownPrimitive(_MarkdownPrimitive):
    def markdown_construct_section(
        self,
        artifact_id: ArtifactId,
        source: SectionSource,
        config: dict[str, object],
        primary: bool = False,
    ) -> Result[ArtifactSection]:
        return Err([workspace_errors.MarkdownArtifactWithoutSections(artifact_id=artifact_id)])


class TestMarkdownSectionConstructor:
    def test_protocol__documents_markdown_construct_section_contract(self) -> None:
        assert hasattr(markdown_parser.MarkdownSectionConstructor, "markdown_construct_section")


class TestMarkdownSectionMixin:
    def test_markdown_build_title__uses_source_title_or_empty_string(self) -> None:
        primitive = _MarkdownPrimitive()

        assert (
            primitive.markdown_build_title(make.ARTIFACT_ID, make.section_source(title="Title"), make.section_config())
            == "Title"
        )
        assert (
            primitive.markdown_build_title(make.ARTIFACT_ID, make.section_source(title=None), make.section_config())
            == ""
        )

    def test_markdown_build_description__uses_original_markdown_without_title(self) -> None:
        primitive = _MarkdownPrimitive()
        source = make.section_source()

        assert primitive.markdown_build_description(make.ARTIFACT_ID, source, make.section_config()) == ""

    def test_markdown_construct_meta__returns_empty_meta(self) -> None:
        primitive = _MarkdownPrimitive()

        result = primitive.markdown_construct_meta(make.ARTIFACT_ID, make.section_source(), make.section_config(), "")

        assert result.is_ok()
        assert result.unwrap().model_dump() == {}

    def test_markdown_construct_section__builds_artifact_section(self) -> None:
        primitive = _MarkdownPrimitive()

        result = primitive.markdown_construct_section(
            artifact_id=make.ARTIFACT_ID,
            source=make.section_source(title="Section"),
            config={"id": "section", "kind": str(TEXT_KIND)},
        )

        assert result.is_ok()
        section = result.unwrap()
        assert section.id == SectionId("section")
        assert section.kind == TEXT_KIND
        assert section.title == "Section"
        assert section.diagram.label == section.title
        assert section.diagram.shape == Shape.rectangle
        assert not section.primary

    def test_markdown_construct_section__passes_shared_diagram_settings_to_the_section(self) -> None:
        section = (
            _MarkdownPrimitive()
            .markdown_construct_section(
                artifact_id=make.ARTIFACT_ID,
                source=make.section_source(title="Original heading"),
                config={
                    "id": "review",
                    "kind": "custom.review",
                    "diagram": {"label": "Review", "note": "Check the draft"},
                },
                primary=True,
            )
            .unwrap()
        )

        assert section.primary
        assert section.title == "Original heading"
        assert section.diagram.label == "Review"
        assert section.diagram.shape == Shape.rectangle
        assert section.diagram.note == "Check the draft"

    def test_markdown_construct_section__preserves_scoped_diagnostics_among_validation_errors(self) -> None:
        with error_scope("workflow", environment=True):
            result = RunScript().markdown_construct_section(
                artifact_id=make.ARTIFACT_ID,
                source=make.section_source(title="Capture"),
                config={
                    "id": "capture",
                    "kind": "donna.lib.run_script",
                    "vars": {"bad{name}": {"type": "string"}},
                    "on_exit": {"2": "42()"},
                    "timeout": "bad",
                },
            )

        capture, target, timeout = result.unwrap_err()
        assert isinstance(timeout, workspace_errors.MarkdownInvalidSectionConfig)
        assert timeout.scope == ("workflow", make.ARTIFACT_ID, "Capture")
        assert timeout.artifact_id == make.ARTIFACT_ID
        assert timeout.section_title == "Capture"
        assert timeout.field == "timeout"
        assert "integer" in timeout.reason
        assert not timeout.ways_to_fix
        assert isinstance(timeout.cause, pydantic.ValidationError)

        for error, field, expected in (
            (
                capture,
                "vars.bad{name}.[key]",
                InvalidIdentifierFormat(id_type="VariableName", value="bad{name}", extra_chars=".-"),
            ),
            (target, "on_exit.2", InvalidIdentifierFormat(id_type="SectionId", value="42", extra_chars=".-")),
        ):
            assert isinstance(error, InvalidIdentifierFormat)
            assert error.id_type == expected.id_type
            assert error.value == expected.value
            assert error.extra_chars == expected.extra_chars
            assert error.ways_to_fix == expected.ways_to_fix
            assert error.scope == ("workflow", make.ARTIFACT_ID, "Capture", field)
            assert error.cause is timeout.cause


@pytest.mark.usefixtures("project_settings", "default_workspace_config")
class TestParseArtifactContent:
    def test_pairs_each_rendered_section_with_its_analysis(self) -> None:
        text = '# Workflow\n\n## Ask\n\nChoose {{ donna.lib.goto("finish") }}.\n'

        workflow, action = markdown_parser.parse_artifact_content(make.ARTIFACT_ID, text, RENDER_CONTEXT_VIEW).unwrap()

        assert workflow.title == "Workflow"
        assert workflow.analysis.body == []
        assert action.title == "Ask"
        assert "Choose finish" in action.as_markdown(with_title=False)
        assert action.analysis.body == [DirectiveAnalysis(transitions=[SectionId("finish")])]

    def test_keeps_the_executable_script_separate_from_its_analysis(self) -> None:
        text = """# Workflow

## Check {{ donna.lib.task_variable("x") }}
```sh donna script
echo {{ donna.lib.task_variable("x") }}
```
"""
        task = machine_make.task().replace(variables=machine_make.variables(x="ready"))
        context = ArtifactRenderContext(primary_mode=RenderMode.execute, current_task=task)

        _, section = markdown_parser.parse_artifact_content(make.ARTIFACT_ID, text, context).unwrap()

        assert section.title == "Check ready"
        assert section.analysis.title == [DirectiveAnalysis(variable_references=[VariableName("x")])]
        assert section.script().unwrap() == "echo ready\n"
        assert section.analysis.script == [DirectiveAnalysis(variable_references=[VariableName("x")])]
        assert section.as_markdown(with_title=False) == ""
        assert section.analysis.body == []

    @pytest.mark.parametrize("escape", ["e", "escape"])
    def test_preserves_references_through_filter_chains(self, escape: str) -> None:
        source = (
            '# Workflow\n\n{{ donna.lib.task_variable("x") | ' + escape + ' | encode("hex") }}\n'
            '{{ donna.lib.task_variable("_x") | encode("base64") | escape("markdown") }}\n'
            '{{ donna.lib.task_variable("y") | parse("json") | render("toml") }}'
        )

        [section] = markdown_parser.parse_artifact_content(make.ARTIFACT_ID, source, RENDER_CONTEXT_VIEW).unwrap()

        assert section.analysis.body == [
            DirectiveAnalysis(variable_references=[VariableName(name)]) for name in ("x", "_x", "y")
        ]

    def test_returns_error_for_source_without_sections(self) -> None:
        result = markdown_parser.parse_artifact_content(make.ARTIFACT_ID, "", RENDER_CONTEXT_VIEW)

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.MarkdownArtifactWithoutSections)

    def test_raises_internal_error_for_analysis_section_count_mismatch(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            markdown_parser,
            "render",
            side_effect=[Ok("# Workflow\n"), Ok("# Workflow\n\n## Step\n")],
        )

        try:
            markdown_parser.parse_artifact_content(make.ARTIFACT_ID, "# Workflow\n", RENDER_CONTEXT_VIEW)
        except workspace_errors.MarkdownSectionsCountMismatch as error:
            assert error.details["original_count"] == 1
            assert error.details["analyzed_count"] == 2
        else:
            raise AssertionError("Expected MarkdownSectionsCountMismatch")


class TestConstructArtifactFromBytes:
    def test_decodes_bytes_and_constructs_artifact_from_markdown(self, mocker: MockerFixture) -> None:
        expected = Artifact(id=make.ARTIFACT_ID, sections=[])
        construct = mocker.patch.object(
            markdown_parser,
            "construct_artifact_from_markdown_source",
            return_value=Ok(expected),
        )

        result = markdown_parser.construct_artifact_from_bytes(
            make.ARTIFACT_ID,
            b"# Workflow",
            RENDER_CONTEXT_VIEW,
            default_section_kind=TEXT_KIND,
            default_primary_section_kind=LIB_WORKFLOW_KIND,
            default_primary_section_id=SectionId("primary"),
        )

        assert result.is_ok()
        assert result.unwrap() == expected
        construct.assert_called_once()


@pytest.mark.usefixtures("project_settings", "default_workspace_config")
class TestConstructArtifactFromMarkdownSource:
    def _construct(self, source: str) -> Result[Artifact]:
        return markdown_parser.construct_artifact_from_markdown_source(
            make.ARTIFACT_ID,
            source,
            RENDER_CONTEXT_VIEW,
            default_section_kind=LIB_TEXT_KIND,
            default_primary_section_kind=LIB_WORKFLOW_KIND,
            default_primary_section_id=SectionId("primary"),
        )

    def test_collects_both_kinds_of_data_from_a_custom_directive(self) -> None:
        source = """# Workflow

## Decide
```toml donna
id = "decide"
kind = "donna.lib.request_action"
```
{{ donna.workspaces.tests.test_markdown_parser.combined() | upper }}
"""

        artifact = self._construct(source).unwrap()

        action = artifact.sections[1]
        assert action.description.strip() == "APPROVE OR REVISE"
        assert isinstance(action.meta, OperationMeta)
        assert action.meta.referenced_variables == [VariableName("reviewer")]
        assert action.meta.allowed_transitions == [
            Transition(destination_id=SectionId("approve"), field="transitions", inputs_from=None),
            Transition(destination_id=SectionId("revise"), field="transitions", inputs_from=None),
        ]

    def test_rejects_the_transition_effect_of_a_custom_directive_in_a_hint(self) -> None:
        source = """# Workflow

## Rules
```toml donna
kind = "donna.lib.hint"
id = "rules"
```
{{ donna.workspaces.tests.test_markdown_parser.combined() | upper }}
"""

        [error] = self._construct(source).unwrap_err()

        assert isinstance(error, workspace_errors.ForbiddenDirectiveEffect)
        assert error.section_id == SectionId("rules")
        assert error.effect == DirectiveEffect.transition

    def test_rejects_a_transition_in_a_hint_config_comment(self) -> None:
        source = """# Workflow

## Rules
```toml donna
kind = "donna.lib.hint"
id = "rules"
# {{ donna.lib.goto("done") }}
```
Read the conventions.
"""

        [error] = self._construct(source).unwrap_err()

        assert isinstance(error, workspace_errors.ForbiddenDirectiveEffect)
        assert error.section_id == SectionId("rules")
        assert error.effect == DirectiveEffect.transition

    def test_collects_distinct_body_references_before_script_references_and_excludes_config(self) -> None:
        artifact = self._construct("""# Workflow

## Check
```toml donna
id = "check"
kind = "donna.lib.run_script"
on_success = "done()"
on_failure = "done()"
# {{ donna.lib.task_variable("ignored") }}
```
Read {{ donna.lib.task_variable("x") }}.
```sh donna script
#!/bin/sh
echo {{ donna.lib.task_variable("y") | quote("shell") }} {{ donna.lib.task_variable("x") }}
echo {{ donna.lib.task_variable("w") }} {{ donna.lib.task_variable("z") }}
```
Read {{ donna.lib.task_variable("z") }} and {{ donna.lib.task_variable("x") }}.
""").unwrap()

        meta = artifact.sections[1].meta
        assert isinstance(meta, OperationMeta)
        assert meta.referenced_variables == [
            VariableName("x"),
            VariableName("z"),
            VariableName("y"),
            VariableName("w"),
        ]

    def test_request_action_reads_directives_only_from_the_body(self) -> None:
        artifact = self._construct("""# Workflow

## Review {{ donna.lib.goto("heading") }}
```toml donna
id = "review"
kind = "donna.lib.request_action"
# {{ donna.lib.goto("config") }}
```
Read {{ donna.lib.task_variable("x") }}.
Approve with {{ donna.lib.goto("_approve") }}.

Revise with {{ donna.lib.goto("revise_") }}.
```sh donna script
echo {{ donna.lib.task_variable("y") }} {{ donna.lib.goto("unused") }}
```
Choose {{ donna.lib.goto("finish") }} or `{{ donna.lib.goto("_approve") }}`.
""").unwrap()

        action = artifact.sections[1]
        assert isinstance(action.meta, OperationMeta)
        assert action.meta.referenced_variables == [VariableName("x")]
        assert action.meta.allowed_transitions == [
            Transition(destination_id=SectionId("_approve"), field="transitions", inputs_from=None),
            Transition(destination_id=SectionId("revise_"), field="transitions", inputs_from=None),
            Transition(destination_id=SectionId("finish"), field="transitions", inputs_from=None),
        ]
        assert "Choose finish" in action.description
        assert "echo" not in action.description

    @pytest.mark.parametrize("config", ["", "[contract]", "[contract]\ninputs = []"])
    def test_omitted_or_empty_operation_inputs_leave_local_variables_unlisted(self, config: str) -> None:
        artifact = self._construct(
            f'# Review\n\n## Done\n\n```toml donna\nid = "done"\nkind = "donna.lib.finish"\n{config}\n'
            '[vars.count]\ntype = "integer"\n```\n'
        ).unwrap()

        meta = artifact.sections[1].meta
        assert isinstance(meta, OperationMeta)
        assert meta.inputs == []

    @pytest.mark.parametrize(
        ("config", "diagnostic", "field"),
        [
            ('[vars.42]\ntype = "integer"', InvalidIdentifierFormat, "vars.42.[key]"),
            ('[vars.count]\ntype = "unknown"', UnknownVariableType, "vars.count.type"),
            ('[vars.count]\ntype = "integer"\ndefault = "1"', InvalidVariableDefault, "vars.count.default"),
            ('[contract]\ninputs = ["count", "42"]', InvalidIdentifierFormat, "contract.inputs.1"),
            ("[contract]\ninputs = [42]", InvalidIdentifierFormat, "contract.inputs.0"),
            ('[contract]\ninputs = ["count", "count"]', DuplicateVariableReference, "contract.inputs.1"),
        ],
    )
    def test_preserves_operation_variable_errors(self, config: str, diagnostic: type[object], field: str) -> None:
        result = self._construct(
            f'# Review\n\n## Done\n\n```toml donna\nid = "done"\nkind = "donna.lib.finish"\n{config}\n```\n'
        )

        [error] = result.unwrap_err()
        assert isinstance(error, diagnostic)
        assert error.scope == (make.ARTIFACT_ID, "Done", field)

    @pytest.mark.parametrize(
        ("kind", "config", "field"),
        [
            ("text", '[vars.count]\ntype = "integer"', "vars"),
            ("text", "[contract]", "contract"),
            ("finish", "[vars.count]", "vars.count.type"),
            ("finish", '[vars.count]\ndefault = "text"', "vars.count.type"),
            ("finish", '[vars.count]\ntype = "integer"\nextra = true', "vars.count.extra"),
            ("finish", "inputs = []", "inputs"),
            ("finish", "outputs = []", "outputs"),
            ("finish", "[[contract]]", "contract"),
            ("finish", "[contract]\noutputs = []", "contract.outputs"),
            ("finish", '[contract]\ninputs = "count"', "contract.inputs"),
            ("run_script", 'capture = { result = "other" }', "capture.result"),
            ("run_script", 'env = ["LANG"]', "env"),
            ("run_script", 'next = "done()"', "next"),
            ("run_script", 'success = "done()"', "success"),
            ("run_script", 'failure = "done()"', "failure"),
            ("run_script", 'exit.7 = "done()"', "exit"),
            ("run_script", 'on_success = "done(value=stdout, value=stderr)"', "on_success"),
            ("run_script", 'on_failure = "done"', "on_failure"),
            ("run_script", 'on_exit.7 = "done(stdout)"', "on_exit.7"),
            ("run_script", 'bindings = ["stdout -> result"]', "bindings"),
            ("request_action", 'bindings = ["x -> next:y"]', "bindings"),
            ("finish", 'bindings = ["x -> next:y"]', "bindings"),
            ("output", 'next = { id = "done" }', "next"),
            ("output", 'next = "done(value=child:)"', "next"),
            ("run_workflow", 'child = "other.donna.md()"\nnext = "done()"\nbindings = ["x -> child:y"]', "bindings"),
        ],
    )
    def test_rejects_invalid_h2_fields(self, kind: str, config: str, field: str) -> None:
        result = self._construct(
            f'# Review\n\n## Step\n\n```toml donna\nid = "step"\nkind = "donna.lib.{kind}"\n{config}\n```\n'
        )

        [error] = result.unwrap_err()
        assert isinstance(error, workspace_errors.MarkdownInvalidSectionConfig)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_title == "Step"
        assert error.field == field

    @pytest.mark.parametrize(
        ("kind", "config"),
        [
            ("finish", ""),
            ("hint", ""),
            ("request_action", ""),
            ("output", 'next = "done()"'),
            ("run_script", 'on_success = "done()"\non_failure = "done()"'),
            ("run_workflow", 'child = "other.donna.md()"\nnext = "done()"'),
        ],
    )
    def test_requires_id_for_operations_and_hints(self, kind: str, config: str) -> None:
        result = self._construct(f'# Review\n\n## Step\n\n```toml donna\nkind = "donna.lib.{kind}"\n{config}\n```\n')

        [error] = result.unwrap_err()
        assert isinstance(error, workspace_errors.MarkdownInvalidSectionConfig)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_title == "Step"
        assert error.field == "id"

    def test_constructs_artifact_with_default_primary_and_tail_config(self) -> None:
        result = self._construct(
            '# Workflow\n\n## Done\n\n```toml donna\nid = "{{ \'done\' }}"\nkind = "donna.lib.finish"\n```\n'
            "\n## Notes\n\nFor reference.\n"
        )

        assert result.is_ok()
        artifact = result.unwrap()
        assert artifact.id == make.ARTIFACT_ID
        workflow, done, notes = artifact.sections
        assert [workflow.title, done.title, notes.title] == ["Workflow", "Done", "Notes"]
        assert workflow.primary
        assert workflow.id == SectionId("primary")
        assert done.id == SectionId("done")
        assert workflow.kind == LIB_WORKFLOW_KIND
        assert notes.kind == LIB_TEXT_KIND
        assert notes.description.strip() == "For reference."

    @pytest.mark.parametrize(("headings", "title"), [("# Workflow", "Workflow"), ("# Workflow\n\n## Step", "Step")])
    @pytest.mark.parametrize(
        ("language", "marker", "config"),
        [
            ("json", "donna", '{"id": "step"}'),
            ("yaml", "donna config", "id: step"),
            ("yml", "donna", "id: step"),
            ("json", "donna config script", '{"id": "step"}'),
        ],
    )
    def test_rejects_non_toml_config(self, headings: str, title: str, language: str, marker: str, config: str) -> None:
        result = self._construct(f"{headings}\n\n```{language} {marker}\n{config}\n```\n")

        [error] = result.unwrap_err()
        assert isinstance(error, workspace_errors.MarkdownUnsupportedCodeFormat)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_title == title
        assert error.format == language
        assert any("toml donna" in fix for fix in error.ways_to_fix)

    @pytest.mark.parametrize(("headings", "title"), [("# Workflow", "Workflow"), ("# Workflow\n\n## Step", "Step")])
    def test_reports_invalid_section_config(self, headings: str, title: str) -> None:
        result = self._construct(f"{headings}\n\n```toml donna\nid = [\n```\n")

        [error] = result.unwrap_err()
        assert isinstance(error, workspace_errors.MarkdownInvalidSectionConfig)
        assert error.scope == (make.ARTIFACT_ID, title)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_title == title
        assert error.field == "config"
        assert error.reason.strip()
        assert isinstance(error.cause, tomli.TOMLDecodeError)


class TestConstructSectionsFromMarkdown:
    def test_parses_raw_string_kind_at_workspace_boundary(self) -> None:
        section = make.section_source(
            configs=[
                CodeSource(
                    format="toml",
                    properties={"config": True},
                    content='id = "section"\nkind = "donna.primitives.sections.text.Text"',
                )
            ],
        )

        result = construct_sections_from_markdown(
            artifact_id=ArtifactId("@/workflow.donna.md"),
            sections=[section],
            default_section_kind=TEXT_KIND,
            primitive_overrides={TEXT_KIND: Text()},
        )

        assert result.is_ok()
        constructed_section = result.unwrap()[0]
        assert constructed_section.id == SectionId("section")
        assert constructed_section.kind == TEXT_KIND
        assert constructed_section.title == "Section"

    def test_generates_missing_section_id(self, mocker: MockerFixture) -> None:
        mocker.patch("uuid.uuid4", return_value=type("FakeUuid", (), {"hex": "abc"})())
        section = make.section_source(configs=[CodeSource(format="toml", properties={"config": True}, content="")])

        result = construct_sections_from_markdown(
            artifact_id=make.ARTIFACT_ID,
            sections=[section],
            default_section_kind=TEXT_KIND,
            primitive_overrides={TEXT_KIND: Text()},
        )

        assert result.is_ok()
        assert result.unwrap()[0].id == SectionId("markdownabc")

    def test_collects_section_construction_errors(self) -> None:
        section = make.section_source(configs=[CodeSource(format="toml", properties={"config": True}, content="")])

        result = construct_sections_from_markdown(
            artifact_id=make.ARTIFACT_ID,
            sections=[section],
            default_section_kind=TEXT_KIND,
            primitive_overrides={TEXT_KIND: _FailingMarkdownPrimitive()},
        )

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.MarkdownArtifactWithoutSections)


class TestResolvePrimitive:
    def test_returns_override_when_present(self) -> None:
        primitive = Text()

        result = markdown_parser._resolve_primitive(TEXT_KIND, {TEXT_KIND: primitive})

        assert result.is_ok()
        assert result.unwrap() == primitive

    def test_uses_machine_resolver_without_override(self, mocker: MockerFixture) -> None:
        primitive = Text()
        resolve_primitive = mocker.patch.object(markdown_parser, "resolve_primitive", return_value=Ok(primitive))

        result = markdown_parser._resolve_primitive(TEXT_KIND)

        assert result.is_ok()
        assert result.unwrap() == primitive
        resolve_primitive.assert_called_once_with(TEXT_KIND)


class TestParsePrimitiveId:
    def test_returns_python_path_unchanged(self) -> None:
        result = markdown_parser._parse_primitive_id(TEXT_KIND)

        assert result.is_ok()
        assert result.unwrap() == TEXT_KIND

    def test_parses_string_python_path(self) -> None:
        result = markdown_parser._parse_primitive_id(str(TEXT_KIND))

        assert result.is_ok()
        assert result.unwrap() == TEXT_KIND


class TestEnsureMarkdownConstructible:
    def test_accepts_markdown_section_mixin(self) -> None:
        result = markdown_parser._ensure_markdown_constructible(Text(), TEXT_KIND)

        assert result.is_ok()

    def test_rejects_primitive_without_markdown_support(self) -> None:
        result = markdown_parser._ensure_markdown_constructible(Primitive(), TEXT_KIND)

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.PrimitiveDoesNotSupportMarkdown)
