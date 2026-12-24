"""Presentation settings and their resolved values for individual sections."""

import enum
from typing import Annotated, Self

import pydantic
from llm_tool_cli.core.entities import BaseEntity

from donna.domain.ids import SectionId


class Shape(enum.StrEnum):
    """Mermaid shape reference short names. Aliases normalize to the same shape."""

    bang = "bang"
    browser = "browser"
    bucket = "bucket"
    notch_rect = "notch-rect"
    cloud = "cloud"
    hourglass = "hourglass"
    bolt = "bolt"
    brace = "brace"
    brace_r = "brace-r"
    braces = "braces"
    console = "console"
    parallelogram = "lean-r"
    lean_l = "lean-l"
    datastore = "datastore"
    cyl = "cyl"
    diamond = "diam"
    delay = "delay"
    h_cyl = "h-cyl"
    lin_cyl = "lin-cyl"
    curv_trap = "curv-trap"
    div_rect = "div-rect"
    doc = "doc"
    rounded = "rounded"
    tri = "tri"
    folder = "folder"
    fork = "fork"
    win_pane = "win-pane"
    f_circ = "f-circ"
    lin_doc = "lin-doc"
    lin_rect = "lin-rect"
    notch_pent = "notch-pent"
    flip_tri = "flip-tri"
    sl_rect = "sl-rect"
    trap_t = "trap-t"
    docs = "docs"
    st_rect = "st-rect"
    odd = "odd"
    flag = "flag"
    person = "person"
    hexagon = "hex"
    trap_b = "trap-b"
    rectangle = "rect"
    circle = "circle"
    sm_circ = "sm-circ"
    dbl_circ = "dbl-circ"
    fr_circ = "fr-circ"
    bow_rect = "bow-rect"
    subroutine = "fr-rect"
    cross_circ = "cross-circ"
    tag_doc = "tag-doc"
    tag_rect = "tag-rect"
    stadium = "stadium"
    text = "text"

    @classmethod
    def _missing_(cls, value: object) -> Self | None:
        if isinstance(value, str) and value in _SHAPE_ALIASES:
            return cls(_SHAPE_ALIASES[value])
        return None


_SHAPE_ALIASES = {
    "card": Shape.notch_rect,
    "notched-rectangle": Shape.notch_rect,
    "collate": Shape.hourglass,
    "com-link": Shape.bolt,
    "lightning-bolt": Shape.bolt,
    "brace-l": Shape.brace,
    "comment": Shape.brace,
    "in-out": Shape.parallelogram,
    "lean-right": Shape.parallelogram,
    "lean-left": Shape.lean_l,
    "out-in": Shape.lean_l,
    "data-store": Shape.datastore,
    "cylinder": Shape.cyl,
    "database": Shape.cyl,
    "db": Shape.cyl,
    "decision": Shape.diamond,
    "diamond": Shape.diamond,
    "question": Shape.diamond,
    "half-rounded-rectangle": Shape.delay,
    "das": Shape.h_cyl,
    "horizontal-cylinder": Shape.h_cyl,
    "disk": Shape.lin_cyl,
    "lined-cylinder": Shape.lin_cyl,
    "curved-trapezoid": Shape.curv_trap,
    "display": Shape.curv_trap,
    "div-proc": Shape.div_rect,
    "divided-process": Shape.div_rect,
    "divided-rectangle": Shape.div_rect,
    "document": Shape.doc,
    "event": Shape.rounded,
    "extract": Shape.tri,
    "triangle": Shape.tri,
    "directory": Shape.folder,
    "join": Shape.fork,
    "internal-storage": Shape.win_pane,
    "window-pane": Shape.win_pane,
    "filled-circle": Shape.f_circ,
    "junction": Shape.f_circ,
    "lined-document": Shape.lin_doc,
    "lin-proc": Shape.lin_rect,
    "lined-process": Shape.lin_rect,
    "lined-rectangle": Shape.lin_rect,
    "shaded-process": Shape.lin_rect,
    "loop-limit": Shape.notch_pent,
    "notched-pentagon": Shape.notch_pent,
    "flipped-triangle": Shape.flip_tri,
    "manual-file": Shape.flip_tri,
    "manual-input": Shape.sl_rect,
    "sloped-rectangle": Shape.sl_rect,
    "inv-trapezoid": Shape.trap_t,
    "manual": Shape.trap_t,
    "trapezoid-top": Shape.trap_t,
    "documents": Shape.docs,
    "st-doc": Shape.docs,
    "stacked-document": Shape.docs,
    "processes": Shape.st_rect,
    "procs": Shape.st_rect,
    "stacked-rectangle": Shape.st_rect,
    "paper-tape": Shape.flag,
    "hexagon": Shape.hexagon,
    "prepare": Shape.hexagon,
    "priority": Shape.trap_b,
    "trapezoid": Shape.trap_b,
    "trapezoid-bottom": Shape.trap_b,
    "proc": Shape.rectangle,
    "process": Shape.rectangle,
    "rectangle": Shape.rectangle,
    "circ": Shape.circle,
    "small-circle": Shape.sm_circ,
    "start": Shape.sm_circ,
    "double-circle": Shape.dbl_circ,
    "framed-circle": Shape.fr_circ,
    "stop": Shape.fr_circ,
    "bow-tie-rectangle": Shape.bow_rect,
    "stored-data": Shape.bow_rect,
    "framed-rectangle": Shape.subroutine,
    "subproc": Shape.subroutine,
    "subprocess": Shape.subroutine,
    "subroutine": Shape.subroutine,
    "crossed-circle": Shape.cross_circ,
    "summary": Shape.cross_circ,
    "tagged-document": Shape.tag_doc,
    "tag-proc": Shape.tag_rect,
    "tagged-process": Shape.tag_rect,
    "tagged-rectangle": Shape.tag_rect,
    "pill": Shape.stadium,
    "terminal": Shape.stadium,
}


class DiagramPresentation(BaseEntity):
    """Resolved presentation of a rendered section."""

    label: str
    shape: Shape
    note: str | None
    choices: dict[SectionId, str]


type DiagramText = Annotated[str, pydantic.Field(min_length=1)]


class DiagramConfig(BaseEntity):
    """Presentation fields shared by workflows, hints and operations."""

    label: DiagramText | None = None
    note: DiagramText | None = None

    def resolve(self, title: str, *, is_endpoint: bool) -> DiagramPresentation:
        """Resolve omitted settings using the section title and endpoint status."""
        return DiagramPresentation(
            label=title if self.label is None else self.label,
            shape=self.resolve_shape(is_endpoint=is_endpoint),
            note=self.note,
            choices=self.choice_labels(),
        )

    def resolve_shape(self, *, is_endpoint: bool) -> Shape:
        return Shape.stadium if is_endpoint else Shape.rectangle

    def choice_labels(self) -> dict[SectionId, str]:
        return {}


class OperationDiagramConfig(DiagramConfig):
    """A configured shape takes precedence over the default for the operation's mode.

    To set a default for one operation kind, redefine shape in a subclass and use
    the subclass as both the type and the default factory of the diagram field.
    """

    shape: Shape | None = None

    def resolve_shape(self, *, is_endpoint: bool) -> Shape:
        if self.shape is not None:
            return self.shape
        return super().resolve_shape(is_endpoint=is_endpoint)
