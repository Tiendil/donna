import re
from collections.abc import Iterator
from typing import Final, assert_never

from donna.diagram import agentflow, flowchart
from donna.diagram.entities import Diagram, Direction, Edge, EdgeKind, ElementId, Endpoint, Group, Syntax

_LABEL_WRAPPING_WIDTH: Final = 400
_ENDPOINT_COLORS: Final = {Endpoint.start: "#1F81DE", Endpoint.finish: "#C56A00"}


def _literal(text: str) -> str:
    # Mermaid decodes decimal entities after parsing. Keep all user text inside a
    # single quoted label, including text in metadata, edge labels and Markdown.
    return "".join(f"#{ord(char)};" if char in '"#%&<>|`\\{}$' or not char.isprintable() else char for char in text)


def _declarations(group: Diagram | Group, syntax: Syntax, indent: str) -> Iterator[str]:
    dialect = flowchart if syntax is Syntax.flowchart else agentflow
    for node in group.nodes:
        yield indent + dialect.node_declaration(node, _literal(node.label))
    for child in group.groups:
        yield f'{indent}{dialect.group_keyword} {child.id}["{_literal(child.label)}"]'
        yield from _declarations(child, syntax, indent + "    ")
        yield indent + "end"


def _endpoint_ids(group: Diagram | Group, endpoint: Endpoint) -> Iterator[ElementId]:
    for node in group.nodes:
        if node.endpoint is endpoint:
            yield node.id
    for child in group.groups:
        yield from _endpoint_ids(child, endpoint)


def _markdown_literal(text: str) -> str:
    # Escape emphasis and links while keeping names like current_time and arguments[0] readable.
    # A trailing space would prevent the closing asterisk from ending the italics.
    return re.sub(
        r"[*~]|(?<![a-zA-Z0-9])_|_(?![a-zA-Z0-9])|\](?=\()| $",
        lambda match: f"#{ord(match[0])};",
        _literal(text),
    )


def _edge_label(edge: Edge) -> str:
    if not edge.bindings:
        return _literal(edge.label)

    lines = [_markdown_literal(edge.label)] if edge.label else []
    lines.extend(f"*{_markdown_literal(binding)}*" for binding in edge.bindings)
    return "`" + "\n".join(lines) + "`"


def _connection(edge: Edge, syntax: Syntax) -> str:
    match edge.kind:
        case EdgeKind.reference:
            return "-.-"
        case EdgeKind.sequence:
            arrow = "-->"
        case EdgeKind.failure:
            arrow = "--x" if syntax is Syntax.agentflow else "-->"
        case _:
            assert_never(edge.kind)

    label = _edge_label(edge)
    if not label:
        return arrow
    if syntax is Syntax.agentflow:
        return f'-- "{label}" {arrow}'
    return f'{arrow}|"{label}"|'


def render_mermaid(diagram: Diagram, syntax: Syntax, direction: Direction, *, frontmatter: bool) -> str:
    """Declare all nodes in their groups before connecting them across group boundaries."""
    lines = []
    if frontmatter:
        lines.extend(["---", "config:", f"  {syntax}:", f"    wrappingWidth: {_LABEL_WRAPPING_WIDTH}", "---"])
    lines.append(f"{syntax} {direction}")
    lines.extend(_declarations(diagram, syntax, "    "))
    lines.extend(f"    {edge.source} {_connection(edge, syntax)} {edge.target}" for edge in diagram.edges)
    for endpoint, color in _ENDPOINT_COLORS.items():
        ids = ",".join(_endpoint_ids(diagram, endpoint))
        if ids:
            lines.append(f"    classDef {endpoint} stroke:{color},stroke-width:3px")
            lines.append(f"    class {ids} {endpoint}")
    return "\n".join(lines)
