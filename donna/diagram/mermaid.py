from collections.abc import Iterator
from typing import assert_never

from donna.diagram import agentflow, flowchart
from donna.diagram.entities import Diagram, Direction, Edge, EdgeKind, Group, Syntax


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

    if not edge.label:
        return arrow
    label = _literal(edge.label)
    if syntax is Syntax.agentflow:
        return f'-- "{label}" {arrow}'
    return f'{arrow}|"{label}"|'


def render_mermaid(diagram: Diagram, syntax: Syntax, direction: Direction) -> str:
    """Declare all nodes in their groups before connecting them across group boundaries."""
    lines = [f"{syntax} {direction}", *_declarations(diagram, syntax, "    ")]
    lines.extend(f"    {edge.source} {_connection(edge, syntax)} {edge.target}" for edge in diagram.edges)
    return "\n".join(lines)
