from donna.diagram.entities import Node
from donna.presentation import Shape

group_keyword = "subgraph"

_DELIMITERS = {
    Shape.rectangle: ("[", "]"),
    Shape.rounded: ("(", ")"),
    Shape.trap_t: ("[\\", "/]"),
    Shape.stadium: ("([", "])"),
    Shape.diamond: ("{", "}"),
    Shape.hexagon: ("{{", "}}"),
    Shape.subroutine: ("[[", "]]"),
    Shape.parallelogram: ("[/", "/]"),
}


def node_declaration(node: Node, label: str) -> str:
    if node.shape in _DELIMITERS:
        opening, closing = _DELIMITERS[node.shape]
        return f'{node.id}{opening}"{label}"{closing}'
    return f'{node.id}@{{ shape: {node.shape}, label: "{label}" }}'
