import pytest
from llm_tool_cli.paths import ProjectPathId
from markdown_it import MarkdownIt

from donna.domain.ids import SectionId, VariableName
from donna.machine.templates import DirectiveAnalysis
from donna.workspaces import errors as workspace_errors
from donna.workspaces import markdown
from donna.workspaces.markdown import SectionLevel
from donna.workspaces.tests import make


class TestSectionLevel:
    def test_values__match_supported_heading_levels(self) -> None:
        assert SectionLevel.h1 == "h1"
        assert SectionLevel.h2 == "h2"

    @pytest.mark.parametrize("level", list(SectionLevel))
    def test_str__returns_heading_level_value(self, level: SectionLevel) -> None:
        assert str(level) == level.value


class TestCodeSource:
    def test_structured_data__parses_toml(self) -> None:
        assert make.code_source("toml", "value = 1").structured_data().unwrap() == {"value": 1}

    def test_structured_data__parses_toml_1_1_multiline_inline_table(self) -> None:
        source = make.code_source("toml", 'on_exit = {\n    "1" = "retry()",\n}\n')

        assert source.structured_data().unwrap() == {"on_exit": {"1": "retry()"}}

    def test_structured_data__script_blocks_return_empty_config(self) -> None:
        assert make.code_source("python", "print(1)", script=True).structured_data().unwrap() == {}

    def test_structured_data__rejects_unsupported_format(self) -> None:
        result = make.code_source("ini", "value=1", config=True).structured_data()

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, workspace_errors.MarkdownUnsupportedCodeFormat)
        assert error.format == "ini"


class TestParsedSection:
    @pytest.mark.parametrize(("level", "prefix"), [(SectionLevel.h1, "#"), (SectionLevel.h2, "##")])
    def test_as_markdown__renders_body_with_or_without_heading(self, level: SectionLevel, prefix: str) -> None:
        tokens = MarkdownIt("commonmark").parse("Body\n")
        section = markdown.ParsedSection(level=level, title="Example", configs=[], tokens=tokens)

        assert section.as_markdown(with_title=True) == f"{prefix} Example\nBody\n"
        assert section.as_markdown(with_title=False) == "Body\n"

    def test_config__returns_empty_dict_without_config_blocks(self) -> None:
        assert make.section_source().config().unwrap() == {}

    def test_config__returns_single_config_block_data(self) -> None:
        section = make.section_source(configs=[make.code_source("toml", "id = 'section'", config=True)])

        assert section.config().unwrap() == {"id": "section"}

    def test_config__rejects_multiple_config_blocks(self) -> None:
        section = make.section_source(
            configs=[
                make.code_source("toml", "id = 'first'", config=True),
                make.code_source("toml", "id = 'second'", config=True),
            ]
        )

        result = section.config()

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.MarkdownMultipleConfigBlocksInSection)

    def test_script__returns_none_without_script_blocks(self) -> None:
        assert make.section_source().script().unwrap() is None

    def test_script__returns_single_script_block_content(self) -> None:
        section = make.section_source(configs=[make.code_source("python", "print(1)", script=True)])

        assert section.script().unwrap() == "print(1)"

    def test_script__rejects_multiple_script_blocks(self) -> None:
        section = make.section_source(
            configs=[
                make.code_source("python", "print(1)", script=True),
                make.code_source("python", "print(2)", script=True),
            ]
        )

        result = section.script()

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.MarkdownMultipleScriptBlocksInSection)


class TestMaskAnalysis:
    def test_equal_markers_still_match_in_reference_labels_and_definitions(self) -> None:
        marker = '$$donna {"variable_references":["topic"]} donna$$'
        source = f"[see][{marker}]\n\n[{marker}]: https://example.com"

        masked, markers = markdown.mask_analysis(source, artifact_id=make.ARTIFACT_ID).unwrap()

        [key] = markers
        assert masked == f"[see][{key}]\n\n[{key}]: https://example.com"
        assert markers[key] == DirectiveAnalysis(variable_references=[VariableName("topic")])

    def test_decodes_escaped_path_data_as_a_single_marker(self) -> None:
        source = r'$$donna {"resolved_path":"@/\u0024\u0024donna {}\nnotes"} donna$$'

        masked, markers = markdown.mask_analysis(source, artifact_id=make.ARTIFACT_ID).unwrap()

        assert markers == {masked: DirectiveAnalysis(resolved_path="@/$$donna {}\nnotes")}

    @pytest.mark.parametrize("payload", ["{bad}", '{"transitions":["folder/next"]}', '{"variable_references":[42]}'])
    def test_reports_malformed_json_or_invalid_identifiers(self, payload: str) -> None:
        source = f"$$donna {payload} donna$$"

        [error] = markdown.mask_analysis(source, artifact_id=make.ARTIFACT_ID).unwrap_err()

        assert isinstance(error, workspace_errors.MarkdownInvalidDirectiveAnalysis)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.reason


class TestSectionAnalysis:
    def test_all_directives__preserves_order_and_repetitions_within_and_across_parts(self) -> None:
        title = DirectiveAnalysis(variable_references=[VariableName("topic")])
        body = DirectiveAnalysis(transitions=[SectionId("done")])
        script = DirectiveAnalysis(resolved_path="@/script.sh")
        config = DirectiveAnalysis(included_path=ProjectPathId("@/defaults.toml"))
        analysis = markdown.SectionAnalysis(title=[title], body=[body, title, body], script=[script], config=[config])

        assert list(analysis.all_directives()) == [title, body, title, body, script, config]

    def test_all_directives__empty_parts_yield_no_directives(self) -> None:
        analysis = markdown.SectionAnalysis(title=[], body=[], script=[], config=[])

        assert list(analysis.all_directives()) == []


class TestSectionSource:
    def test_from_sections__keeps_original_text_and_separates_analysis_by_section_part(self) -> None:
        [original] = markdown.parse("# Note\n\nBody\n\n```sh donna script\necho test\n```").unwrap()
        text = """# $$donna {"variable_references":["__title__"]} donna$$

```toml donna
# $$donna {"variable_references":["config"]} donna$$
```

$$donna:0$$ $$donna {"transitions":["done"]} donna$$

```sh donna script
echo $$donna {"variable_references":["script"]} donna$$
```"""
        masked, markers = markdown.mask_analysis(text, artifact_id=make.ARTIFACT_ID).unwrap()
        [analyzed] = markdown.parse(masked).unwrap()

        source = markdown.SectionSource.from_sections(original, analyzed, markers)

        assert source.title == "Note"
        assert source.as_markdown(with_title=False) == "Body\n"
        assert source.script().unwrap() == "echo test\n"
        assert source.analysis.title == [DirectiveAnalysis(variable_references=[VariableName("__title__")])]
        assert source.analysis.body == [DirectiveAnalysis(transitions=[SectionId("done")])]
        assert source.analysis.script == [DirectiveAnalysis(variable_references=[VariableName("script")])]
        assert source.analysis.config == [DirectiveAnalysis(variable_references=[VariableName("config")])]

    @pytest.mark.parametrize("prefix", ["", "!"], ids=["link", "image"])
    def test_from_sections__reads_reference_label_url_and_title_in_reading_order(self, prefix: str) -> None:
        source = make.section_source_from_markdown(
            '# Workflow\n\n$$donna {"transitions":["___before___"]} donna$$,\n'
            + prefix
            + '[$$donna {"transitions":["label"]} donna$$][route] or  \n'
            '$$donna {"transitions":["_after"]} donna$$.\n\n'
            '[route]: <https://example.com/$$donna {"transitions":["from_url"]} donna$$> '
            '"Choose $$donna {"transitions":["from_title"]} donna$$"'
        )

        assert source.analysis.body == [
            DirectiveAnalysis(transitions=[SectionId(name)])
            for name in ("___before___", "label", "from_url", "from_title", "_after")
        ]


class TestInlineAnalysisTexts:
    @pytest.mark.parametrize(
        "body",
        [
            '![See [If approved][yes]](badge.png)\n\n[yes]: /review "Approve"',
            '[<https://guide.test>](https://other.test "Approve")',
        ],
        ids=["link-in-image", "autolink-in-link"],
    )
    def test_preserves_link_titles_in_nested_labels(self, body: str) -> None:
        [inline] = [token for token in MarkdownIt("commonmark").parse(body) if token.type == "inline"]
        assert inline.children is not None

        assert "Approve" in list(markdown._inline_analysis_texts(inline.children))


class TestAnalysisTexts:
    def test_no_tokens_yield_no_text(self) -> None:
        assert list(markdown._analysis_texts()) == []

    def test_reads_fence_info_before_the_code(self) -> None:
        tokens = MarkdownIt("commonmark").parse("```text first\nlast\n```")

        assert list(markdown._analysis_texts(*tokens)) == ["text first", "last\n"]


class TestVariableReferences:
    def test_keeps_distinct_names_in_first_use_order(self) -> None:
        first, second, last = map(VariableName, ("_first", "a.b-2", "last_"))
        analyses = [
            DirectiveAnalysis(variable_references=[first, second]),
            DirectiveAnalysis(transitions=[SectionId("next")]),
            DirectiveAnalysis(variable_references=[second, last, first]),
        ]

        assert markdown.variable_references(*analyses) == [first, second, last]

    def test_accepts_no_directives(self) -> None:
        assert markdown.variable_references() == []


class TestRenderBack:
    def test_renders_tokens_to_markdown(self) -> None:
        tokens = MarkdownIt("commonmark").parse("Body\n")

        assert "Body" in markdown.render_back(tokens)


class TestClearHeading:
    def test_removes_heading_markers_and_surrounding_whitespace(self) -> None:
        assert markdown.clear_heading("##  Step  ") == "Step"


class TestParseH1:
    def test_parse_h1__creates_primary_section(self) -> None:
        result = markdown.parse("# Workflow\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        section = result.unwrap()[0]
        assert section.level == SectionLevel.h1
        assert section.title == "Workflow"


class TestParseH2:
    def test_parse_h2__creates_tail_section_after_h1(self) -> None:
        result = markdown.parse("# Workflow\n\n##   Step   \n", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        section = result.unwrap()[1]
        assert section.level == SectionLevel.h2
        assert section.title == "Step"


class TestParseHeading:
    def test_parse_heading__stores_lower_headings_as_section_content(self) -> None:
        result = markdown.parse("# Workflow\n\n### Detail\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        assert "### Detail" in result.unwrap()[0].as_markdown(with_title=False)


class TestParseFence:
    def test_parse_fence__preserves_script_indentation_and_blank_lines(self) -> None:
        script = "\n    echo one  \n\techo two\n\n"
        source = f"# Workflow\n\n```bash donna script\n{script}```\n"

        [section] = markdown.parse(source).unwrap()

        assert section.script().unwrap() == script
        assert section.as_markdown(with_title=False) == ""

    def test_parse_fence__keeps_toml_script_out_of_config_with_both_markers(self) -> None:
        script = 'id = "step"\n'
        source = f"# Workflow\n\n```toml donna config script\n{script}```\n"

        [section] = markdown.parse(source).unwrap()

        assert section.script().unwrap() == script
        assert section.config().unwrap() == {}

    @pytest.mark.parametrize(
        "example", ["python\nprint(1)", 'json\n{"id": "step"}', "yaml\nid: step", "yml\nid: step"]
    )
    def test_parse_fence__keeps_non_donna_fences_in_body(self, example: str) -> None:
        fence = f"```{example}\n```\n"
        result = markdown.parse(f"# Workflow\n\n{fence}", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        section = result.unwrap()[0]
        assert section.configs == []
        assert fence in section.as_markdown(with_title=False)

    @pytest.mark.parametrize("marker", ["donna", "donna config"])
    def test_parse_fence__recognizes_toml_config(self, marker: str) -> None:
        result = markdown.parse(f"# Workflow\n\n```toml {marker}\nid = 'primary'\n```\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        assert result.unwrap()[0].config().unwrap() == {"id": "primary"}

    def test_parse_fence__parses_marker_key_values(self) -> None:
        result = markdown.parse(
            "# Workflow\n\n```toml donna name=value\nid = 'primary'\n```\n", artifact_id=make.ARTIFACT_ID
        )

        assert result.is_ok()
        assert result.unwrap()[0].configs[0].properties["name"] == "value"


class TestParseNested:
    def test_parse_nested__keeps_nested_blocks_in_section_content(self) -> None:
        result = markdown.parse("# Workflow\n\n> Quote\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        assert "> Quote" in result.unwrap()[0].as_markdown(with_title=False)


class TestNextNode:
    def test_keeps_paragraphs_in_section_content(self) -> None:
        result = markdown.parse("# Workflow\n\nBody\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_ok()
        assert "Body" in result.unwrap()[0].as_markdown(with_title=False)

    @pytest.mark.parametrize(
        "body",
        [
            "> ```text\n> x\n> ```\n",
            "- item\n\n  ```sh\n  echo ok\n  ```\n",
            "> ### Nested\n",
            ">\n",
        ],
    )
    def test_finishes_nested_blocks_at_the_next_section(self, body: str) -> None:
        source = f"# Workflow\n\n## Ask\n{body}\n## Done\n```toml donna\nid = 'done'\n```\n"

        _, ask, done = markdown.parse(source).unwrap()

        assert ask.as_markdown(with_title=False) == body
        assert done.config().unwrap() == {"id": "done"}


class TestParse:
    def test_parse__extracts_h1_h2_content_and_donna_config_blocks(self) -> None:
        result = markdown.parse(
            """# Workflow

Intro

```toml donna
id = "primary"
```

## Step

Body

```python donna script
print("run")
```
""",
            artifact_id=make.ARTIFACT_ID,
        )

        assert result.is_ok()
        sections = result.unwrap()
        assert [section.level for section in sections] == [SectionLevel.h1, SectionLevel.h2]
        assert [section.title for section in sections] == ["Workflow", "Step"]
        assert sections[0].config().unwrap() == {"id": "primary"}
        assert sections[1].script().unwrap() == 'print("run")\n'
        assert "Intro" in sections[0].as_markdown(with_title=False)
        assert "Body" in sections[1].as_markdown(with_title=False)

    def test_parse__rejects_h2_before_h1(self) -> None:
        result = markdown.parse("## Step\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.MarkdownH1SectionMustBeFirst)

    def test_parse__rejects_body_text_before_h1(self) -> None:
        result = markdown.parse("    text\n\n# Workflow\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_err(workspace_errors.MarkdownH1SectionMustBeFirst)

    def test_parse__rejects_multiple_h1_sections(self) -> None:
        result = markdown.parse("# First\n\n# Second\n", artifact_id=make.ARTIFACT_ID)

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], workspace_errors.MarkdownMultipleH1Sections)
