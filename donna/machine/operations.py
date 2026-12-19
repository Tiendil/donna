import enum
from collections.abc import Mapping

import pydantic

from donna.domain.entities import VariableDeclaration
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import ArtifactSectionConfig, ArtifactSectionMeta, VariableConfig
from donna.machine.primitives import Primitive


class FsmMode(enum.StrEnum):
    start = "start"
    normal = "normal"
    final = "final"


class OperationKind(Primitive):
    pass


class OperationConfig(ArtifactSectionConfig):
    fsm_mode: FsmMode = FsmMode.normal
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)


class OperationMeta(ArtifactSectionMeta):
    """Pass vars=config.vars when building operation metadata so workflow validation sees local declarations."""

    fsm_mode: FsmMode = FsmMode.normal
    allowed_transitions: set[SectionId]
    vars: Mapping[VariableName, VariableDeclaration[object]] = pydantic.Field(default_factory=dict)
