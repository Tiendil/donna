import pytest
from llm_tool_cli.core.errors import FieldValidationError

from donna.domain.ids import SectionId, VariableName
from donna.machine.operations import WorkflowMeta
from donna.machine.templates import DirectiveEffect
from donna.machine.tests import make as machine_make
from donna.primitives.artifacts.workflow import BuiltinWorkflowMeta
from donna.primitives.sections.hint import (
    DuplicateHintReference,
    Hint,
    HintMeta,
    InvalidHintReference,
    UndeclaredHintVariable,
    _validate_unique_hints,
    resolve_hint_references,
)
from donna.primitives.sections.request_action import RequestActionMeta
from donna.workspaces.errors import ForbiddenDirectiveEffect
from donna.workspaces.tests import make


class TestValidateUniqueHints:
    @pytest.mark.parametrize("names", [[], ["rules", "Rules", "checks"]])
    def test_preserves_order_and_case(self, names: list[str]) -> None:
        assert _validate_unique_hints([SectionId(name) for name in names]) == names

    def test_identifies_the_first_duplicate(self) -> None:
        rules, checks = SectionId("rules"), SectionId("checks")

        with pytest.raises(FieldValidationError) as caught:
            _validate_unique_hints([rules, checks, rules, checks])

        assert caught.value.diagnostic == DuplicateHintReference(hint_id=rules)


class TestHintMeta:
    def test_validate_declarations__requires_no_value_or_input(self) -> None:
        name = VariableName("scope")
        hint = HintMeta(referenced_variables=[name])

        declarations = {name: machine_make.string_config()}

        assert hint.validate_declarations(machine_make.ARTIFACT_ID, SectionId("rules"), declarations).is_ok()

    def test_validate_declarations__identifies_the_hint_and_missing_workflow_variable(self) -> None:
        name = VariableName("local")
        hint = HintMeta(referenced_variables=[name])

        assert hint.validate_declarations(machine_make.ARTIFACT_ID, SectionId("rules"), {}).unwrap_err() == [
            UndeclaredHintVariable(
                artifact_id=machine_make.ARTIFACT_ID, section_id=SectionId("rules"), variable_name=name
            )
        ]


class TestResolveHintReferences:
    def test_selects_each_hint_once_in_section_order_across_owners(self) -> None:
        rules = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[]))
        checks = machine_make.artifact_section(id=SectionId("checks"), meta=HintMeta(referenced_variables=[]))
        notes = machine_make.artifact_section(id=SectionId("notes"), meta=HintMeta(referenced_variables=[]))
        owner = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset({checks.id})))
        request = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(hints=frozenset({checks.id, rules.id}), allowed_transitions=[])
        )
        artifact = machine_make.artifact([owner, request, rules, notes, checks])

        assert resolve_hint_references(artifact, owner, request).unwrap() == [rules, checks]
        assert resolve_hint_references(artifact, request, owner).unwrap() == [rules, checks]

    @pytest.mark.parametrize("name", ["missing", "workflow"])
    def test_identifies_the_owner_and_missing_or_wrong_kind_target(self, name: str) -> None:
        target = SectionId(name)
        workflow = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset()))
        owner = machine_make.artifact_section(
            id=SectionId("ask"), meta=RequestActionMeta(hints=frozenset({target}), allowed_transitions=[])
        )
        artifact = machine_make.artifact([workflow, owner])

        assert resolve_hint_references(artifact, workflow, owner).unwrap_err() == [
            InvalidHintReference(artifact_id=machine_make.ARTIFACT_ID, section_id=owner.id, hint_id=target)
        ]

    def test_sections_without_hint_references_select_nothing(self) -> None:
        owner = machine_make.artifact_section(primary=True, meta=WorkflowMeta())

        assert resolve_hint_references(machine_make.artifact([owner]), owner).unwrap() == []

    def test_no_owners_select_nothing(self) -> None:
        hint = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[]))
        owner = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset({hint.id})))

        assert resolve_hint_references(machine_make.artifact([owner, hint])).unwrap() == []


class TestHint:
    def test_describe_control_flow__excludes_referenced_hints(self) -> None:
        hint = machine_make.artifact_section(id=SectionId("rules"), meta=HintMeta(referenced_variables=[]))
        owner = machine_make.artifact_section(primary=True, meta=BuiltinWorkflowMeta(hints=frozenset({hint.id})))
        artifact = machine_make.artifact([owner, hint])

        assert Hint().describe_control_flow(artifact, hint.id).unwrap() is None

    def test_validate_section__checks_variables_in_unreferenced_hints(self) -> None:
        primary = machine_make.artifact_section(primary=True, meta=WorkflowMeta())
        name = VariableName("unknown")
        hint = machine_make.artifact_section(id=SectionId("note"), meta=HintMeta(referenced_variables=[name]))
        artifact = machine_make.artifact([primary, hint])

        assert Hint().validate_section(artifact, hint.id).unwrap_err() == [
            UndeclaredHintVariable(artifact_id=artifact.id, section_id=hint.id, variable_name=name)
        ]

    def test_validate_section__accepts_workflow_variables_before_assignment(self) -> None:
        name = VariableName("report")
        primary = machine_make.artifact_section(
            primary=True, meta=WorkflowMeta(vars={name: machine_make.string_config()})
        )
        hint = machine_make.artifact_section(id=SectionId("note"), meta=HintMeta(referenced_variables=[name]))

        assert Hint().validate_section(machine_make.artifact([primary, hint]), hint.id).is_ok()

    def test_markdown_construct_meta__collects_distinct_variables_from_title_and_body(self) -> None:
        source = make.section_source_from_markdown(
            '# Workflow\n\n## $$donna {"variable_references":["title"]} donna$$\n\n'
            '$$donna {"variable_references":["summary","title"]} donna$$',
            section_index=1,
        )

        meta = Hint().markdown_construct_meta(make.ARTIFACT_ID, source, make.section_config(), "Text").unwrap()

        assert meta == HintMeta(referenced_variables=[VariableName("title"), VariableName("summary")])

    @pytest.mark.parametrize("layout", ["{}", "Note\n\n{}", "Note\n\n```sh donna script\n{}\n```"])
    def test_markdown_construct_section__rejects_transition_effects(self, layout: str) -> None:
        text = layout.format('$$donna {"transitions":["done"]} donna$$')
        source = make.section_source_from_markdown(f"# Workflow\n\n## {text}", section_index=1)

        result = Hint().markdown_construct_section(make.ARTIFACT_ID, source, {"id": "rules", "kind": "donna.lib.hint"})

        [error] = result.unwrap_err()
        assert isinstance(error, ForbiddenDirectiveEffect)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == SectionId("rules")
        assert str(error.section_kind) == "donna.lib.hint"
        assert error.effect == DirectiveEffect.transition
