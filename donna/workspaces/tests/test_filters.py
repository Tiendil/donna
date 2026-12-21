import re
import shlex
import tomllib
from datetime import UTC, date, datetime

import pytest
from llm_tool_cli.config.tests.fixtures import project_settings
from markdown_it import MarkdownIt

from donna.machine import ArtifactRenderContext
from donna.machine.templates import RENDER_CONTEXT_VIEW, RenderMode
from donna.machine.tests import make as machine_make
from donna.workspaces.errors import TemplateRenderFailed
from donna.workspaces.filters import _jinja_filter
from donna.workspaces.templates import env, render
from donna.workspaces.tests import make
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config", "project_settings"]


class TestJinjaFilter:
    @pytest.mark.usefixtures("default_workspace_config", "project_settings")
    @pytest.mark.parametrize("call", ["quote", 'encode("hex", "extra")', 'escape(unknown="html")'])
    def test_bad_arguments_identify_the_filter(self, call: str) -> None:
        result = render(make.ARTIFACT_ID, '{{ "x" | ' + call + " }}", RENDER_CONTEXT_VIEW)

        [error] = result.unwrap_err()
        assert isinstance(error, TemplateRenderFailed)
        assert call.partition("(")[0] in error.reason

    def test_propagates_type_error_inside_valid_call(self) -> None:
        @_jinja_filter
        def broken(value: str) -> str:
            raise TypeError("inside callback")

        with pytest.raises(TypeError, match="inside callback"):
            broken("x")


@pytest.mark.usefixtures("default_workspace_config", "project_settings")
class TestParseFormat:
    @pytest.mark.parametrize("name", ["quote", "escape", "parse", "render", "encode", "decode"])
    def test_validates_format_even_for_placeholders(self, name: str) -> None:
        template = '{{ donna.lib.task_variable("x") | ' + name + '("unknown") }}'

        [error] = render(make.ARTIFACT_ID, template, RENDER_CONTEXT_VIEW).unwrap_err()

        assert isinstance(error, TemplateRenderFailed)
        assert error.artifact_id == make.ARTIFACT_ID
        assert "unknown" in error.reason


class TestFinalize:
    @pytest.mark.usefixtures("default_workspace_config", "project_settings")
    @pytest.mark.parametrize(
        ("expression", "sign"),
        [
            ("", "-"),
            (' | quote("shell")', "-"),
            (' | escape("html")', "-"),
            (' | escape("markdown")', r"\-"),
            (' | escape("regex")', r"\-"),
        ],
    )
    def test_preserves_workflow_integers_beyond_the_python_digit_limit(self, expression: str, sign: str) -> None:
        context = ArtifactRenderContext(
            primary_mode=RenderMode.execute,
            current_task=machine_make.task().replace(variables=machine_make.variables(x=-(10**5000))),
        )

        result = render(make.ARTIFACT_ID, '{{ donna.lib.task_variable("x")' + expression + " }}", context)

        assert result.unwrap() == sign + "1" + "0" * 5000

    def test_preserves_boolean_text(self) -> None:
        assert env().from_string("{{ flag }}").render(flag=True) == "True"


class TestQuote:
    @pytest.mark.parametrize("value", ["", "a 'quote'\n$HOME", 42])
    def test_shell_produces_one_argument(self, value: str | int) -> None:
        result = env().from_string('{{ x | quote("shell") }}').render(x=value)

        assert shlex.split(result) == [str(value)]

    @pytest.mark.parametrize("value", ["", 'a "quote" \\ café\n\t\x7f 🫖'])
    def test_toml_produces_a_string_literal(self, value: str) -> None:
        result = env().from_string('x = {{ x | quote("toml") }}').render(x=value)

        assert tomllib.loads(result) == {"x": value}


class TestQuoteMarkdown:
    @pytest.mark.parametrize("value", ["a`b", "`x``", " padded ", "  "])
    def test_code_preserves_inline_backticks_and_spaces(self, value: str) -> None:
        result = env().from_string('{{ x | quote("md_code") }}').render(x=value)

        assert MarkdownIt().render(result) == f"<p><code>{value}</code></p>\n"

    @pytest.mark.parametrize("value", ["", "a\n", "```\n## Heading\n````"])
    def test_fence_keeps_the_whole_value_inside_one_code_block(self, value: str) -> None:
        result = env().from_string('{{ x | quote("md_fence", "python") }}').render(x=value)

        [token] = MarkdownIt().parse(result)
        assert token.type == "fence"
        assert token.info == "python"
        assert token.content.rstrip("\n") == value.rstrip("\n")

    def test_fence_defaults_to_no_language(self) -> None:
        result = env().from_string('{{ "body" | quote("md_fence") }}').render()

        [token] = MarkdownIt().parse(result)
        assert token.type == "fence"
        assert token.info == ""


class TestEscape:
    @pytest.mark.parametrize("expression", ["escape", "e", 'escape("html")'])
    def test_html_escapes_markup(self, expression: str) -> None:
        result = env().from_string("{{ x | " + expression + " }}").render(x="<x>&")

        assert result == "&lt;x&gt;&amp;"

    def test_regex_matches_literal_metacharacters(self) -> None:
        result = env().from_string('{{ x | escape("regex") }}').render(x="a.b+")

        assert re.fullmatch(result, "a.b+")
        assert not re.fullmatch(result, "axb")

    def test_markdown_preserves_punctuation_as_text(self) -> None:
        value = r"## **text** [x](y) \_"
        result = env().from_string('{{ x | escape("markdown") }}').render(x=value)

        assert MarkdownIt().render(result) == f"<p>{value}</p>\n"


class TestParse:
    @pytest.mark.parametrize(
        ("format_name", "text"),
        [("json", '{"x":[1,2]}'), ("yaml", "x: [1, 2]"), ("toml", "x = [1, 2]")],
    )
    def test_returns_native_values(self, format_name: str, text: str) -> None:
        expression = env().compile_expression("x | parse(fmt)")

        assert expression(x=text, fmt=format_name) == {"x": [1, 2]}


class TestRender:
    @pytest.mark.parametrize(("format_name", "ending"), [("json", ""), ("yaml", "\n...\n")])
    def test_preserves_integer_scalars_beyond_the_python_digit_limit(self, format_name: str, ending: str) -> None:
        result = env().from_string("{{ x | render(fmt) }}").render(x=10**5000, fmt=format_name)

        assert result == "1" + "0" * 5000 + ending

    @pytest.mark.usefixtures("default_workspace_config", "project_settings")
    def test_rejects_calendar_dates_in_json(self) -> None:
        source = '{{ "x = 2024-02-29" | parse("toml") | render("json") }}'

        [error] = render(make.ARTIFACT_ID, source, RENDER_CONTEXT_VIEW).unwrap_err()

        assert isinstance(error, TemplateRenderFailed)
        assert "json" in error.reason.lower()

    @pytest.mark.parametrize("format_name", ["json", "yaml", "toml"])
    def test_document_round_trip(self, format_name: str) -> None:
        value = {"x": [1, 2], "y": True, "z": "café\n"}
        text = env().from_string("{{ x | render(fmt) }}").render(x=value, fmt=format_name)

        assert env().compile_expression("x | parse(fmt)")(x=text, fmt=format_name) == value

    def test_yaml_preserves_escaped_html(self) -> None:
        expression = env().compile_expression('x | escape("html") | render("yaml") | parse("yaml")')

        assert expression(x="<x>&") == "&lt;x&gt;&amp;"


class TestStrftime:
    @pytest.mark.parametrize(
        ("value", "pattern", "expected"),
        [
            (date(2024, 2, 29), "%d/%m/%Y", "29/02/2024"),
            (datetime(2024, 2, 29, 1, 2, tzinfo=UTC), "%H:%M %z", "01:02 +0000"),
        ],
    )
    def test_formats_calendar_values(self, value: date, pattern: str, expected: str) -> None:
        result = env().from_string("{{ x | strftime(fmt) }}").render(x=value, fmt=pattern)

        assert result == expected


class TestEncode:
    @pytest.mark.parametrize(
        ("format_name", "encoded"),
        [("base64", "w6kgLys="), ("hex", "c3a9202f2b"), ("url", "%C3%A9%20%2F%2B")],
    )
    def test_encodes_utf8(self, format_name: str, encoded: str) -> None:
        result = env().from_string("{{ x | encode(fmt) }}").render(x="é /+", fmt=format_name)

        assert result == encoded


class TestDecode:
    @pytest.mark.parametrize(
        ("format_name", "encoded"),
        [("base64", "w6kgLys="), ("hex", "c3a9202f2b"), ("url", "%C3%A9%20%2F+")],
    )
    def test_decodes_utf8(self, format_name: str, encoded: str) -> None:
        result = env().from_string("{{ x | decode(fmt) }}").render(x=encoded, fmt=format_name)

        assert result == "é /+"

    @pytest.mark.parametrize("format_name", ["base64", "hex", "url"])
    def test_preserves_empty_text(self, format_name: str) -> None:
        result = env().from_string("{{ x | encode(fmt) | decode(fmt) }}").render(x="", fmt=format_name)

        assert result == ""
