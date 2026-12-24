import importlib
from typing import TYPE_CHECKING, ClassVar

from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.protocol.logic_cells.base import LogicCell

from donna.domain.ids import SectionId
from donna.domain.internal_ids import ActionRequestId
from donna.domain.python_path import PythonPath
from donna.machine import errors as machine_errors
from donna.machine.artifacts import ArtifactSectionConfig
from donna.machine.operations import FlowRoute, OperationMeta, SectionFlow

if TYPE_CHECKING:
    from donna.machine.artifacts import Artifact
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class Primitive(BaseEntity):
    """Define how Donna interprets an artifact section.

    Expose an instance in an importable module and set `kind` to its dotted path.
    Markdown sections also inherit donna.workspaces.markdown_parser.MarkdownSectionMixin.
    Executable sections implement execute_section.
    To set a default shape, specialize donna.presentation.OperationDiagramConfig in the operation config.
    """

    config_class: ClassVar[type[ArtifactSectionConfig]] = ArtifactSectionConfig

    def validate_section(self, artifact: "Artifact", section_id: SectionId) -> Result[None]:
        return Ok(None)

    @unwrap_to_error
    def describe_control_flow(self, artifact: "Artifact", section_id: SectionId) -> Result[SectionFlow | None]:
        """Describe control flow for a validated artifact in view mode without executing the section.

        The default preserves the order of OperationMeta.allowed_transitions.
        An empty route list marks a workflow exit. Override this method to name
        route conditions, mark failure routes or supply hints, bindings or a child workflow.
        Sections with other metadata must override it and return Ok(None) if they
        have no role in control flow.
        """
        meta = artifact.get_section(section_id).unwrap().meta
        assert isinstance(meta, OperationMeta), (
            f"{type(self).__name__} must provide OperationMeta for section {section_id!r} "
            "or override describe_control_flow(). Return Ok(None) to omit the section from control flow."
        )
        return Ok(SectionFlow(routes=[FlowRoute(transition=route) for route in meta.allowed_transitions]))

    def supplementary_action_request_cells(
        self, task: "Task", artifact: "Artifact", section_id: SectionId, request_id: ActionRequestId
    ) -> Result[list[LogicCell]]:
        """Return cells to display immediately before a saved request from this section.

        The machine supplies the current view of the artifact and the issuing task,
        even when that task is suspended. Displaying a request must leave state unchanged.
        """
        return Ok([])

    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: "Artifact", section_id: SectionId
    ) -> Result[list["Change"]]:
        raise machine_errors.PrimitiveMethodUnsupported(
            details={"primitive_name": self.__class__.__name__, "method_name": "execute_section()"}
        )


@unwrap_to_error
def resolve_primitive(primitive_id: PythonPath) -> Result[Primitive]:  # noqa: CCR001
    """Resolve a section's `kind` path. Templates resolve directives separately."""
    import_path = str(primitive_id)
    if "." not in import_path:
        return Err([machine_errors.PrimitiveInvalidImportPath(import_path=import_path)])

    module_path, primitive_name = import_path.rsplit(".", maxsplit=1)

    try:
        module = importlib.import_module(module_path)
    except ModuleNotFoundError:
        return Err([machine_errors.PrimitiveModuleNotImportable(module_path=module_path)])

    try:
        primitive = getattr(module, primitive_name)
    except AttributeError:
        return Err([machine_errors.PrimitiveNotAvailable(import_path=import_path, module_path=module_path)])

    if not isinstance(primitive, Primitive):
        return Err([machine_errors.PrimitiveNotPrimitive(import_path=import_path)])

    return Ok(primitive)
