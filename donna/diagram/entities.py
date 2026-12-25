"""Ordered diagram elements shared by workflow and session projections."""

import enum

import pydantic
from llm_tool_cli.core.entities import BaseEntity, Identifier

from donna.presentation import Shape


class Syntax(enum.StrEnum):
    flowchart = "flowchart"
    agentflow = "agentflow"


class Direction(enum.StrEnum):
    top_to_bottom = "TB"
    left_to_right = "LR"


class WorkflowDiagramOptions(BaseEntity):
    depth: int = pydantic.Field(ge=0)
    ids: bool
    bindings: bool
    hints: bool
    notes: bool


class ElementId(Identifier):
    """A stable source identifier independent of display text."""

    __slots__ = ()


class EdgeKind(enum.StrEnum):
    sequence = "sequence"
    failure = "failure"
    reference = "reference"


class Endpoint(enum.StrEnum):
    start = "start"
    finish = "finish"


class Node(BaseEntity):
    id: ElementId
    label: str
    shape: Shape
    endpoint: Endpoint | None = None


class Edge(BaseEntity):
    source: ElementId
    target: ElementId
    kind: EdgeKind = EdgeKind.sequence
    label: str = ""
    bindings: tuple[str, ...] = ()


class Group(BaseEntity):
    id: ElementId
    label: str
    nodes: list[Node]
    groups: list["Group"]


class Diagram(BaseEntity):
    nodes: list[Node] = pydantic.Field(default_factory=list)
    groups: list[Group] = pydantic.Field(default_factory=list)
    edges: list[Edge] = pydantic.Field(default_factory=list)
