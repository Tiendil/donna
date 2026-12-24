from donna.diagram.entities import Node

group_keyword = "flow"


def node_declaration(node: Node, label: str) -> str:
    return f'{node.id}["{label}"]@{{ shape: {node.shape} }}'
