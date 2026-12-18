# Entity architecture

## Goal of the document

This document describes Donna’s entity responsibilities and how modules exchange typed data.

## Scope

This specification covers Python data structures that represent Donna concepts.
CLI serialization formats, workflow execution algorithms and individual validation rules are out of scope.

## Dictionary

- `entity` — a typed object representing one project concept across modules.
- `data entity` — a data transfer object (DTO) that carries validated data across boundaries or into serialization.
- `domain entity` — an entity that owns domain behavior, invariants or state transitions.

## General principles

The [programming conventions](../programming/code.md) govern boundary types, validation and serialization.
The [Python conventions](../python/language.md) govern Python types, imports and static typing suppressions.

### Data entities

Donna’s data entities MUST follow the [DTO conventions](../programming/dto.md).
A DTO that represents a domain concept remains a data entity.

Data entities MUST NOT perform any of the following actions.

- Access invocation context.
- Load artifacts.
- Execute primitives.
- Mutate sessions.
- Perform low-level infrastructure work.

### Domain entities

Introducing a domain entity or converting a data entity into a domain entity MUST have explicit developer approval before implementation.

Domain entities SHOULD keep behavior with the state, invariants and transitions they own.
They MAY apply changes, derive facts from their state and validate related objects.
They MAY coordinate through typed collaborators or invocation context.

Methods SHOULD hide infrastructure behind collaborators or module boundaries.
An entity directly touching an external resource MUST belong to that resource's module and SHOULD represent it explicitly.
Entities MUST NOT directly perform unrelated infrastructure work.
Examples include the following operations.

- filesystem access.
- process execution.
- terminal output.
- configuration discovery.
- workspace loading.

Typed collaborators or contexts MAY perform these operations when behavior and dependency are public module contracts.

## Pydantic baseline

Structured entities SHOULD use Pydantic v2 under the [Pydantic conventions](../python/libs/pydantic.md).
Donna MUST use `llm_tool_cli.core.entities.BaseEntity` as the shared base class under the [Pydantic DTO foundation](../python/libs/pydantic.dto_foundation.md).
Models that permit mutation SHOULD validate assignments.

Entities SHOULD use Pydantic fields and validators for the following concerns.

- local constraints.
- defaults.
- discriminators.
- invariants.

## Enumeration conventions

Donna’s string-valued enums MUST use `enum.StrEnum`.
Externally contracted or persisted integer-valued enums MUST use `enum.IntEnum`.
Enums MUST NOT combine `str` or `int` with `enum.Enum` as separate bases.
External and persisted values MUST remain exact.

## Semantic primitive types

Examples of Donna concepts with distinct semantic types include the following.

- artifact and section identifiers.
- execution identifiers.
- project paths.
- primitive paths.

Shared semantic types SHOULD belong to `donna.domain`.
Other semantic types SHOULD belong to the module that owns the concept.
Small custom classes MAY add the following capabilities.

- validation.
- normalization.
- ordering.
- immutability.
- Pydantic integration.
- rendering.

## Entity ownership

The owning top-level package root is the public facade for Donna’s public cross-module entity classes.
It MUST export those classes.
Other modules MUST import them through that facade.
Re-exports MUST keep the defining owner clear.

## Core and domain entities

Reusable entity infrastructure MUST belong to `llm_tool_cli.core`.
Donna MUST NOT duplicate that infrastructure or add Donna-specific concepts to it.
Universal Donna entities and primitives shared across modules MUST belong to `donna.domain`.
Other entities MUST belong to the module that owns their responsibility.
The domain layer MUST contain only universal concepts shared by all or most modules.
It MUST remain independent of the interfaces that create or render those concepts.
It MUST NOT depend on any of the following.

- CLI option parsing.
- protocol rendering.
- workspace loading.
- session storage.
- concrete configuration syntax.

## Configuration entities

The [module layout](modules_and_roles.md) assigns configuration loading to `llm_tool_cli`.
Donna’s configuration entities are data entities that validate parsed TOML.
They MUST leave file loading to `llm_tool_cli`.
They MUST NOT execute artifacts, write session state or forward journals.
They SHOULD reject malformed input with Pydantic before it reaches lower layers.
Workspace entities MUST expose validated configuration concepts independently of the file shape and represent shared concepts as domain entities.

## CLI and command entities

The [CLI command DTO rules](../programming/dto.md#cli-command-dtos) apply to Donna’s CLI entities.
Normalized or validated identifiers and paths in CLI entities SHOULD use domain semantic types.

## Protocol and serialization entities

Logic cells MUST be the primary successful domain-to-CLI interface.
Command-facing operations MAY submit cells to the scoped emitter provided by `llm_tool_cli` and return `Result[None]` when no other result is useful.
Reusable computations MAY return typed values, including cells and ordered collections.
Internal domain operations MAY retain ordinary entities.
Cells MAY hold typed projection data, but the CLI MUST NOT inspect it or assemble domain payloads.

Cells MUST carry projection data without runtime reads or output writes.
CLI initialization MUST establish delivery and protocol.
The shared emitter MUST buffer and deliver cells.
Expected failures MUST remain structured failed-result errors until the CLI error boundary.
Acknowledgements, journals, and rendered Markdown MUST use logical cells with their specified representations.

Serialized representations SHOULD be write-only.
Domain behavior SHOULD remain independent of Pydantic dump formats.
Protocol entities MAY contain formatting metadata.
The following entities SHOULD NOT depend on concrete record shapes.

- domain entities.
- machine entities.
- workspace entities.
- CLI entities.

Metadata, logging and storage dictionaries MUST contain stable structured keys and MUST NOT format terminal output.

## Data structure conventions

Absent optional values MUST use `None`.
Stacks, queues, and ordered workflow state MUST preserve order explicitly.

## Validation boundaries

Code that converts untrusted primitive values SHOULD use runtime constructors or validators.
Model validation MAY enforce local invariants but MUST NOT perform any of the following operations.

- filesystem access.
- configuration or artifact discovery.
- workspace loading.
- primitive execution.
- subprocess or command execution.

Validation that requires these operations MUST live in behavior methods, runtime orchestration or functions returning Donna-specific errors.
Invalid input MUST follow the [error architecture](errors.md) and MUST NOT produce partially valid entities.
