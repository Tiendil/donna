"""Build the control flow declared by a workflow without running it."""

from llm_tool_cli.core.result import Ok, Result, unwrap_to_error

from donna.diagram.entities import Diagram, Edge, EdgeKind, ElementId, Endpoint, Group, Node, WorkflowDiagramOptions
from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSection
from donna.machine.caches import caches
from donna.machine.operations import FlowRoute, SectionFlow, get_workflow_meta, validate_artifacts
from donna.presentation import Shape

type _Call = tuple[str, list[ElementId] | None]


@unwrap_to_error
def workflow_diagram(artifact: Artifact, options: WorkflowDiagramOptions) -> Result[Diagram]:
    """Validate the entire call graph in view mode, even when children stay collapsed."""
    get_workflow_meta(artifact.primary_section().unwrap()).unwrap()
    validate_artifacts([artifact]).unwrap()
    workflow = _Workflow(artifact, options, ElementId("w"), ())
    workflow.build().unwrap()
    return Ok(workflow.diagram)


def _endpoint(section: ArtifactSection, description: SectionFlow) -> Endpoint | None:
    if section.primary:
        return Endpoint.start
    if not description.routes:
        return Endpoint.finish
    return None


class _Workflow:
    """One occurrence of a workflow. Each call site has its own IDs, annotations and exits."""

    __slots__ = ("artifact", "options", "chain", "ids", "diagram", "shared_hints", "shown_hints")

    def __init__(
        self, artifact: Artifact, options: WorkflowDiagramOptions, prefix: ElementId, ancestors: tuple[ArtifactId, ...]
    ) -> None:
        self.artifact = artifact
        self.options = options
        self.chain = (*ancestors, artifact.id)
        self.ids = {section.id: ElementId(f"{prefix}_{i}") for i, section in enumerate(artifact.sections)}
        self.diagram = Diagram()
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
        label = self._label(section)
        scope = "child:" if description.child is not None else ""
        inputs: tuple[str, ...] = ()
        captures: tuple[str, ...] = ()
        if self.options.bindings:
            inputs = tuple(f"{source} → {scope}{name}" for name, source in description.inputs_from.items())
            captures = tuple(f"{scope}{source} → {name}" for name, source in description.outputs_from.items())

        sources = [node_id]
        if description.child is not None:
            label, exits = self._call(node_id, label, description.child, inputs).unwrap()
            if exits is not None:
                sources = exits
                inputs = ()

        node = Node(id=node_id, label=label, shape=section.diagram.shape, endpoint=_endpoint(section, description))
        self.diagram.nodes.append(node)
        for route in description.routes:
            self._connect(section, sources, route, inputs + captures)
        return Ok(None)

    def _label(self, section: ArtifactSection) -> str:
        if self.options.ids and not section.primary:
            return f"{section.diagram.label} · {section.id}"
        return section.diagram.label

    def _connect(
        self, section: ArtifactSection, sources: list[ElementId], route: FlowRoute, bindings: tuple[str, ...]
    ) -> None:
        kind = EdgeKind.failure if route.is_failure else EdgeKind.sequence
        label = route.condition or section.diagram.choices.get(route.transition.destination_id, "")
        if self.options.bindings and route.transition.inputs_from:
            bindings += tuple(f"{value} → {name}" for name, value in route.transition.inputs_from.items())
        target = self.ids[route.transition.destination_id]
        for source in sources:
            self.diagram.edges.append(Edge(source=source, target=target, kind=kind, label=label, bindings=bindings))

    @unwrap_to_error
    def _call(self, caller: ElementId, label: str, child_id: ArtifactId, inputs: tuple[str, ...]) -> Result[_Call]:
        """Return the call label and the child exits, or None for a collapsed call."""
        artifact = caches.get().artifacts.load_for_view(child_id).unwrap()
        primary = artifact.primary_section().unwrap()
        title = primary.diagram.label
        if self.options.ids:
            title = f"{title} · {child_id}"
        if child_id in self.chain:
            return Ok((f"{label} · {title} · Recursive", None))
        if len(self.chain) > self.options.depth:
            return Ok((f"{label} · {title}", None))

        group_id = ElementId(f"{caller}_child")
        child = _Workflow(artifact, self.options, group_id, self.chain)
        child.build().unwrap()
        self.diagram.groups.append(
            Group(id=group_id, label=title, nodes=child.diagram.nodes, groups=child.diagram.groups)
        )
        self.diagram.edges.append(Edge(source=caller, target=child.ids[primary.id], bindings=inputs))
        self.diagram.edges.extend(child.diagram.edges)
        exits = [node.id for node in child.diagram.nodes if node.endpoint is Endpoint.finish]
        return Ok((label, exits))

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
