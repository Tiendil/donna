"""Jinja filter callbacks. The renderer translates TemplateRuntimeError into a Donna diagnostic."""

import base64
import enum
import json
import re
import shlex
import string
import tomllib
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import date
from functools import wraps
from inspect import signature
from typing import assert_never

import tomli_w
import yaml  # type: ignore[import-untyped]  # PyYAML 6 does not provide type annotations.
from jinja2.exceptions import TemplateRuntimeError

from donna.domain.variable_types import IntegerType
from donna.machine.templates import DirectivePlaceholder


def finalize(value: object) -> object:
    """Render analysis markers and format integers before Jinja calls str()."""
    if isinstance(value, DirectivePlaceholder) and value.analysis_marker is not None:
        return DirectivePlaceholder(value.analysis_marker)
    if type(value) is int:
        return IntegerType().format_text(value)
    return value


class QuoteFormat(enum.StrEnum):
    shell = "shell"
    toml = "toml"
    md_code = "md_code"
    md_fence = "md_fence"


class EscapeFormat(enum.StrEnum):
    regex = "regex"
    markdown = "markdown"
    html = "html"


class DocumentFormat(enum.StrEnum):
    json = "json"
    toml = "toml"
    yaml = "yaml"


class Encoding(enum.StrEnum):
    base64 = "base64"
    hex = "hex"
    url = "url"


def _jinja_filter[**P, R](callback: Callable[P, R]) -> Callable[P, R]:
    """Report invalid template arguments without hiding TypeErrors inside a filter."""

    @wraps(callback)
    def apply(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return callback(*args, **kwargs)
        except TypeError:
            try:
                signature(callback).bind(*args, **kwargs)
            except TypeError as exc:
                raise TemplateRuntimeError(f"Invalid arguments for {callback.__name__}. {exc}") from exc
            raise

    return apply


def _parse_format[F: enum.StrEnum](name: str, formats: type[F], value: object) -> F:
    """Check the format even when the value is still a placeholder."""
    if not isinstance(value, str):
        raise TemplateRuntimeError(f"{name} requires a format string")
    try:
        return formats(value)
    except ValueError as exc:
        raise TemplateRuntimeError(f"Unknown format {value!r} for {name}. Choose from {', '.join(formats)}") from exc


def _quote_markdown(text: str, kind: QuoteFormat, language: str) -> str:
    # A shorter delimiter could let the value close its own code span or block.
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    if kind == QuoteFormat.md_fence:
        fence = "`" * max(3, longest + 1)
        if text:
            text = text.removesuffix("\n") + "\n"
        return f"{fence}{language}\n{text}{fence}"

    if not text:
        return ""
    text = re.sub(r"\r\n?|\n", " ", text)
    delimiter = "`" * (longest + 1)
    # CommonMark removes one padding space at each end unless the span is all spaces.
    if text.startswith("`") or text.endswith("`") or (text.startswith(" ") and text.endswith(" ") and text.strip(" ")):
        text = f" {text} "
    return f"{delimiter}{text}{delimiter}"


@_jinja_filter
def quote(value: object, format: str, language: str = "") -> str:
    kind = _parse_format("quote", QuoteFormat, format)
    if language and kind != QuoteFormat.md_fence:
        raise TemplateRuntimeError("Only quote('md_fence') accepts a language")
    if not isinstance(language, str) or re.search(r"[`\s]", language):
        raise TemplateRuntimeError("Use a code fence language without backticks or whitespace")
    if isinstance(value, DirectivePlaceholder):
        return value

    text = str(finalize(value))
    match kind:
        case QuoteFormat.shell:
            return shlex.quote(text)
        case QuoteFormat.toml:
            # TOML basic strings also require escaping DEL. Leave non-ASCII characters intact.
            return json.dumps(text, ensure_ascii=False).replace("\x7f", r"\u007f")
        case QuoteFormat.md_code | QuoteFormat.md_fence:
            return _quote_markdown(text, kind, language)
        case _:
            assert_never(kind)


@_jinja_filter
def escape(escape_html: Callable[[object], str], value: object, format: str = EscapeFormat.html) -> str:
    kind = _parse_format("escape", EscapeFormat, format)
    if isinstance(value, DirectivePlaceholder):
        return value

    value = finalize(value)
    match kind:
        case EscapeFormat.regex:
            return re.escape(str(value))
        case EscapeFormat.markdown:
            return str(value).translate(_MARKDOWN_ESCAPES)
        case EscapeFormat.html:
            return escape_html(value)
        case _:
            assert_never(kind)


_MARKDOWN_ESCAPES = str.maketrans({ch: "\\" + ch for ch in string.punctuation})


@_jinja_filter
def parse(value: object, format: str) -> object:
    kind = _parse_format("parse", DocumentFormat, format)
    if isinstance(value, DirectivePlaceholder):
        return value
    if not isinstance(value, str):
        raise TemplateRuntimeError(f"parse({kind.value!r}) requires text")

    try:
        match kind:
            case DocumentFormat.json:
                return json.loads(value)
            case DocumentFormat.toml:
                return tomllib.loads(value)
            case DocumentFormat.yaml:
                try:
                    return yaml.safe_load(value)
                except (KeyError, IndexError, AttributeError) as exc:
                    # PyYAML can raise these for invalid !!bool, !!int and !!timestamp values.
                    raise TemplateRuntimeError("Could not parse yaml input. Check the tagged scalar value") from exc
            case _:
                assert_never(kind)
    except (ValueError, OverflowError, yaml.YAMLError) as exc:
        raise TemplateRuntimeError(f"Could not parse {kind} input. {exc}") from exc


@_jinja_filter
def render(value: object, format: str) -> str:
    kind = _parse_format("render", DocumentFormat, format)
    if isinstance(value, DirectivePlaceholder):
        return value

    try:
        match kind:
            case DocumentFormat.json | DocumentFormat.yaml if type(value) is int:
                # Both serializers limit integer digits. Keep PyYAML's scalar document ending.
                digits = IntegerType().format_text(value)
                return digits if kind == DocumentFormat.json else f"{digits}\n...\n"
            case DocumentFormat.json:
                return json.dumps(value, ensure_ascii=False, allow_nan=False)
            case DocumentFormat.toml:
                if not isinstance(value, Mapping):
                    raise TemplateRuntimeError("render('toml') requires a mapping")
                return tomli_w.dumps(value)
            case DocumentFormat.yaml:
                # PyYAML needs plain text even when Jinja returns a Markup string.
                if isinstance(value, str):
                    value = str(value)
                document: str = yaml.safe_dump(value, allow_unicode=True, sort_keys=False)
                return document
            case _:
                assert_never(kind)
    except (TypeError, ValueError, yaml.YAMLError) as exc:
        raise TemplateRuntimeError(f"Could not render {kind} output. {exc}") from exc


@_jinja_filter
def strftime(value: object, format: str) -> str:
    if not isinstance(format, str):
        raise TemplateRuntimeError("strftime requires a format string")
    if isinstance(value, DirectivePlaceholder):
        return value
    if not isinstance(value, date):
        raise TemplateRuntimeError("strftime requires a date or datetime")
    try:
        return value.strftime(format)
    except ValueError as exc:
        raise TemplateRuntimeError(f"Invalid strftime format. {exc}") from exc


@_jinja_filter
def encode(value: object, format: str) -> str:
    kind = _parse_format("encode", Encoding, format)
    if isinstance(value, DirectivePlaceholder):
        return value
    if not isinstance(value, str):
        raise TemplateRuntimeError(f"encode({kind.value!r}) requires text")

    match kind:
        case Encoding.base64:
            return base64.b64encode(value.encode("utf-8")).decode("ascii")
        case Encoding.hex:
            return value.encode("utf-8").hex()
        case Encoding.url:
            return urllib.parse.quote(value, safe="")
        case _:
            assert_never(kind)


@_jinja_filter
def decode(value: object, format: str) -> str:
    kind = _parse_format("decode", Encoding, format)
    if isinstance(value, DirectivePlaceholder):
        return value
    if not isinstance(value, str):
        raise TemplateRuntimeError(f"decode({kind.value!r}) requires text")

    try:
        match kind:
            case Encoding.base64:
                data = base64.b64decode(value, validate=True)
            case Encoding.hex:
                data = bytes.fromhex(value)
            case Encoding.url:
                if re.search(r"%(?![0-9a-fA-F]{2})", value):
                    raise TemplateRuntimeError("decode('url') requires two hexadecimal digits after each %")
                data = urllib.parse.unquote_to_bytes(value)
            case _:
                assert_never(kind)
        return data.decode("utf-8")
    except ValueError as exc:
        raise TemplateRuntimeError(f"Could not decode {kind} input as UTF-8. {exc}") from exc
