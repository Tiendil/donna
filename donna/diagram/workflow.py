"""Build the control flow declared by a workflow without running it."""

from llm_tool_cli.core.result import Ok, Result, unwrap_to_error

from donna.diagram.entities import Diagram, Edge, EdgeKind, ElementId, Group, Node, WorkflowDiagramOptions
from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSection
from donna.machine.caches import caches
from donna.machine.operations import FlowRoute, SectionFlow, get_workflow_meta, validate_artifacts
from donna.presentation import Shape

type _Call = tuple[str, list[ElementId]]


@unwrap_to_error
def workflow_diagram(artifact: Artifact, options: WorkflowDiagramOptions) -> Result[Diagram]:
    """Validate the entire call graph in view mode, even when children stay collapsed."""
    get_workflow_meta(artifact.primary_section().unwrap()).unwrap()
    validate_artifacts([artifact]).unwrap()
    workflow = _Workflow(artifact, options, ElementId("w"), ())
    workflow.build().unwrap()
    return Ok(workflow.diagram)


class _Workflow:
    """One occurrence of a workflow. Each call site has its own IDs, annotations and exits."""

    __slots__ = ("artifact", "options", "chain", "ids", "diagram", "exits", "shared_hints", "shown_hints")

    def __init__(
        self, artifact: Artifact, options: WorkflowDiagramOptions, prefix: ElementId, ancestors: tuple[ArtifactId, ...]
    ) -> None:
        self.artifact = artifact
        self.options = options
        self.chain = (*ancestors, artifact.id)
        self.ids = {section.id: ElementId(f"{prefix}_{i}") for i, section in enumerate(artifact.sections)}
        self.diagram = Diagram()
        self.exits: list[ElementId] = []
        self.shared_hints: set[SectionId] = set()
        self.shown_hints: set[SectionId] = set()

    @unwrap_to_error
    def build(self) -> Result[None]:
        for section in self.artifact.sections:
            primitive = caches.get().primitives.resolve(section.kind).unwrap()
            description = primitive.describe_control_flow(self.artifact, section.id).unwrap()
            if description is None:
                continue
            self._control_flow(section, description).unwrap()
            self._note(section)
            if self.options.hints:
                self._hints(section, description.hints).unwrap()
        return Ok(None)

    @unwrap_to_error
    def _control_flow(self, section: ArtifactSection, description: SectionFlow) -> Result[None]:
        node_id = self.ids[section.id]
        label = self._label(section, description)
        sources = [node_id]
        if description.child is not None:
            label, sources = self._call(node_id, label, description.child).unwrap()
        self.diagram.nodes.append(Node(id=node_id, label=label, shape=section.diagram.shape))
        if not description.routes:
            self.exits.append(node_id)
        for route in description.routes:
            self._connect(section, sources, route)
        return Ok(None)

    def _label(self, section: ArtifactSection, description: SectionFlow) -> str:
        if section.primary:
            return f"Start · {section.diagram.label}"
        parts = [section.diagram.label]
        if self.options.ids:
            parts.append(section.id)
        if self.options.bindings:
            scope = "child:" if description.child is not None else ""
            parts.extend(f"{source} → {scope}{name}" for name, source in description.inputs_from.items())
            parts.extend(f"{scope}{source} → {name}" for name, source in description.outputs_from.items())
        return " · ".join(parts)

    def _connect(self, section: ArtifactSection, sources: list[ElementId], route: FlowRoute) -> None:
        kind = EdgeKind.failure if route.is_failure else EdgeKind.sequence
        label = route.condition or section.diagram.choices.get(route.transition.destination_id, "")
        parts = [label] if label else []
        if self.options.bindings and route.transition.inputs_from:
            parts.extend(f"{value} → {name}" for name, value in route.transition.inputs_from.items())
        target = self.ids[route.transition.destination_id]
        for source in sources:
            self.diagram.edges.append(Edge(source=source, target=target, kind=kind, label=" · ".join(parts)))

    @unwrap_to_error
    def _call(self, caller: ElementId, label: str, child_id: ArtifactId) -> Result[_Call]:
        """Connect the continuation to the caller or to each expanded child exit."""
        artifact = caches.get().artifacts.load_for_view(child_id).unwrap()
        primary = artifact.primary_section().unwrap()
        title = primary.diagram.label
        if self.options.ids:
            title = f"{title} · {child_id}"
        if child_id in self.chain:
            return Ok((f"{label} · {title} · Recursive", [caller]))
        if len(self.chain) > self.options.depth:
            return Ok((f"{label} · {title}", [caller]))

        group_id = ElementId(f"{caller}_child")
        child = _Workflow(artifact, self.options, group_id, self.chain)
        child.build().unwrap()
        self.diagram.groups.append(
            Group(id=group_id, label=title, nodes=child.diagram.nodes, groups=child.diagram.groups)
        )
        self.diagram.edges.append(Edge(source=caller, target=child.ids[primary.id]))
        self.diagram.edges.extend(child.diagram.edges)
        return Ok((label, child.exits))

    def _note(self, section: ArtifactSection) -> None:
        if not self.options.notes or section.diagram.note is None:
            return
        owner = self.ids[section.id]
        note = ElementId(f"{owner}_note")
        self.diagram.nodes.append(Node(id=note, label=section.diagram.note, shape=Shape.rectangle))
        self.diagram.edges.append(Edge(source=owner, target=note, kind=EdgeKind.reference))

    @unwrap_to_error
    def _hints(self, owner: ArtifactSection, hints: list[SectionId]) -> Result[None]:
        for hint_id in hints:
            if hint_id in self.shared_hints:
                continue
            target = self.ids[hint_id]
            if hint_id not in self.shown_hints:
                hint = self.artifact.get_section(hint_id).unwrap()
                self.diagram.nodes.append(
                    Node(id=target, label=f"Hint · {hint.diagram.label}", shape=hint.diagram.shape)
                )
                self._note(hint)
                self.shown_hints.add(hint_id)
            self.diagram.edges.append(Edge(source=self.ids[owner.id], target=target, kind=EdgeKind.reference))
        if owner.primary:
            self.shared_hints.update(hints)
        return Ok(None)
