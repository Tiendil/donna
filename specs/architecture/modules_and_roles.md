# Donna modules and roles

## Goal of the document

This document describes Donna’s module responsibilities, file roles and dependency rules.

## Scope

This specification applies to Python source files under `donna/`, their import boundaries and the ownership of packaged resources.
Repository utilities and user-visible command behavior are outside its scope.

## File and package layout

Donna MUST follow the layout contract in `specs/programming/modules_and_roles.md`.
Donna application code MUST live under `donna/`.
Each module MUST use the Python package corresponding to its fully qualified name.

## Modules

The root module `donna` owns the package namespace.
The following modules are its direct children.

- `donna.core` owns Donna’s error bases and domain-independent utilities.
- `donna.domain` owns universal Donna concepts, data structures and pure logic.
  It MUST remain independent of subsystem rules and workspace loading.
  It MUST NOT depend on CLI behavior or rendering.
- `donna.skills` owns skill document definitions and packaged Markdown in `donna/skills/fixtures/`.
- `donna.protocol` owns Donna’s output values and projections, including its journal cells.
- `donna.presentation` owns shared section presentation settings, supported shapes and their aliases.
  It resolves presentation defaults and overrides independently of workflow execution and diagram generation.
- `donna.diagram` builds workflow and session diagrams from control flow descriptions and session state supplied by `donna.machine`.
  It owns diagram elements, labels, edge styles and Mermaid source generation for both syntaxes.
  It MUST NOT execute operations, access workspace storage directly or depend on output protocols.
- `donna.machine` owns workflow execution and session state transitions.
  It exposes control flow through the primitive interface and MUST NOT depend on `donna.diagram`.
  It defines the operation and primitive interfaces, execution context and shared artifact rendering context.
  It exposes one bound collection of typed cache interfaces for artifacts, primitives and session state.
- `donna.workspaces` owns the configuration schema and starter template.
  It handles file operations, artifact discovery and loading, and session storage.
- `donna.context` implements the machine’s cache interfaces.
- `donna.primitives` implements the built-in artifact, section and directive families.
  Each section kind owns its specialized presentation settings and describes its control flow without formatting diagram elements.
- `donna.lib` exposes constructed primitive instances under stable names for configurations and workflows.
- `donna.runtime` coordinates the session lifecycle and workflow execution.
  It also coordinates artifact rendering and result submission.
  It MUST remain independent of CLI argument parsing and output formatting.
- `donna.cli` owns application startup, argument parsing and runtime invocation.
  It integrates shared project setup, output delivery and error handling.

### Entity references

Code SHOULD pass and store references to entities by ID whenever possible.

The session state owns its tasks and stores them directly.
A change that sets a task variable stores the task ID so the machine can find the task in the current session state.

A validator can accept a rendered section directly when it needs to check that exact rendering.
Looking up the section by ID could return a different rendering.

## Roles

Paths are relative to the owning module’s package directory.
Single filenames refer to files directly in that directory.

- **Tests** — Files under a directory named `tests` at any depth and all `conftest.py` files contain tests or test support code.
- **Package interface** — The module’s own `__init__.py` defines its package interface.
- **Entities** — `entities.py` defines the module’s types, semantic identifiers and entities.
- **Errors** — `errors.py` defines its error values and internal exceptions.
- **Implementation** — All remaining Python files implement the module’s responsibilities, including initialization of its internal subpackages.

Donna follows the DTO-centric architecture in `specs/programming/dto.md`.

A rich domain entity owns application operations or state transitions beyond pure operations on its fields.
Introducing a rich domain entity or converting a DTO into one MUST have explicit developer approval before implementation.

The following specifications govern these concerns wherever they occur.

- `specs/architecture/errors.md` governs error definitions.
- `specs/architecture/tests.md` and the shared Python test conventions it adopts govern tests and their support modules.

### Submodules

Component families follow the interchangeable component rules in `specs/programming/code.md`.
`utils.py` SHOULD contain only pure or local technical helpers without a more specific owner.
`fixtures` holds reusable configuration, documentation or data.
`make.py` MAY appear only in a `tests` package.

## Permitted module and role pairs

The root module uses only the Package interface role.
Every child module MAY use Package interface, Implementation and Tests.
A child module that owns entity definitions MAY also use Entities.
A child module that owns errors MAY also use Errors.
`donna.lib` MUST NOT define errors.

## Module kinds

The following kinds are ordered from highest to lowest dependency layer.

- **Entry point** — `donna.cli` adapts external invocations to application operations.
- **Coordination** — `donna.runtime` coordinates operations across modules.
- **Built-in primitives** — `donna.lib` and `donna.primitives` provide the configured workflow components.
- **Workspace access** — `donna.context` and `donna.workspaces` provide cached and persistent access to project data.
- **Diagram generation** — `donna.diagram` builds diagrams and generates Mermaid source.
- **Execution** — `donna.machine` advances workflow state independently of concrete caches and storage.
- **Projection** — `donna.protocol` represents Donna data for delivery through the shared output infrastructure.
- **Presentation settings** — `donna.presentation` defines and resolves the shared section settings.
- **Foundations** — `donna.domain`, `donna.skills` and `donna.core` provide universal concepts, independent resources and common technical services.

The namespace module `donna` is outside these kinds.

## Module dependencies

The module dependency graph covers direct production imports, including imports used only for type checking.
Resolving a configured primitive at runtime does not establish a source import.

Production code MAY import from a different module only when both of the following conditions hold.

- The target belongs to the same kind or a lower kind.
- The importing module explicitly lists the target in `depends_on` in `tach.toml`.

The root module MUST NOT depend on its children.
Child modules MUST NOT depend on definitions owned by the root.
Importing a child through `from donna import lib` targets `donna.lib`.

Tach MUST enforce the declared production dependencies and preserve the order of the module kinds.
It MAY impose a finer order within a kind.
Agents MUST NOT relax the dependency rules to silence a finding.

As an exception to the module order, `donna.machine` MAY import `config` from `donna.workspaces.config` only inside the function that reads the active configuration.
Tach MUST place `donna.machine` and `donna.workspaces` in the same layer.
Only the resulting cycle between these modules MAY violate the acyclicity rule in `specs/programming/modules_and_roles.md`.

### Role dependencies

Within a module, production roles MAY import one another subject to their responsibilities.
Across modules, all production roles MUST follow the module dependency rules and use public interfaces.

Test imports are outside the production dependency graph.
Tests MAY use internal definitions of their own module.
Tests MAY use other modules’ public interfaces.
Each module exposes its test helpers for integration tests and for setup that the module owns.

### Public interfaces

Modules MUST expose stable interfaces through their package roots or explicitly declared public submodules.
An initializer SHOULD export commonly used names and declare its public names in `__all__`.
An initializer with no public names MAY be empty or define an empty `__all__`.
A re-exported submodule exposes the public definitions it owns.
Names explicitly re-exported in a public subpackage’s `__all__` form its public facade.
For example, `donna.primitives` exposes the `donna.primitives.directives` subpackage.

Public submodules SHOULD be cohesive.
Public interfaces MUST exclude incidental imports, private helpers and storage details.
Compatibility shims MUST remain private unless intentionally stable.
A `utils` submodule is public only when explicitly declared.
The following interfaces are also public for permitted callers.

- A module’s `errors` submodule exposes its errors.
- The cache implementation submodules of `donna.context` expose cache construction for command setup.
- `donna.machine` exposes its cache binding, journal cell factory and directive context through their defining submodules.
- `donna.lib` exposes the configured names of its primitive instances.

Named imports MUST follow `specs/python/language.md`.

## Integration with llm-tool-cli

Donna MUST follow the consumer contracts in *Package architecture* in the `llm-tool-cli` version pinned in `pyproject.toml`.
Donna MUST import shared result and error types, propagation proxies and `BaseEntity` directly from their owning `llm_tool_cli` modules.
The same rule applies to `OutputCell`, cell errors and helpers for cell construction and metadata.
Donna MUST NOT duplicate shared facilities or add wrappers that only forward calls.

Donna MUST use `llm_tool_cli.core.entities.BaseEntity` as the shared base class under the Pydantic DTO foundation in `specs/python/libs/pydantic.dto_foundation.md`.

The CLI MUST register the library’s project loading scope without a wrapper and construct Donna’s caches directly.
`llm_tool_cli` owns configuration discovery and loading, project preparation and shared path operations.
Donna owns its application settings, artifact semantics and runtime bindings.
`specs/behavior/config.md` and `specs/behavior/file_paths.md` define the configuration and path contracts.

### Output

Machine and runtime operations own the construction of domain payloads.
The CLI MUST NOT assemble them from internal objects.
The CLI MUST NOT inspect cell payloads.
`donna.protocol` owns Donna’s protocol projections and formatting.
Its public domain result cells MUST live in `donna.protocol.logic_cells` and be exported from `donna.protocol`.
Logic cells MUST NOT read runtime state.
The machine owns journal attribution and the journal cell factory.
`donna.protocol.journal` owns Donna’s extension of the shared journal cell.

Only `donna.protocol` and `donna.cli` MAY depend on protocol-specific formatter implementations.
Constructing typed cells does not count as protocol rendering.
The shared emitter owns batch rendering and delivery.
`specs/behavior/cli.md` defines observable output and journal behavior.
