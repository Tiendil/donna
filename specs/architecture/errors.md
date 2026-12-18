# Error architecture

## Goal of the document

This document describes how Donna handles expected failures, internal errors and warnings.

## Scope

This specification applies to Python code under `donna/`.
It excludes the exact wording of diagnostic messages and the presentation of individual commands.

## General principles

Donna MUST follow the [error handling conventions](../programming/errors.md).
The [Python result conventions](../python/errors.results.md) govern expected failures.
The [Python exception conventions](../python/errors.exceptions.md) govern raised exceptions, including those in operations that return results.

Donna MUST use the error models, diagnostic records and result propagation mechanisms defined in `specs/architecture/errors.md` of the `llm-tool-cli` version pinned in `pyproject.toml`.

## Error ownership

`donna.core.errors` MUST define Donna’s `InternalError` and `EnvironmentError` roots as subclasses of the corresponding types in `llm_tool_cli.core.errors`.
Donna’s error types MUST derive from the corresponding Donna root.
The core error classes MUST remain independent of cells, formatters and CLI output.

Top-level modules that own errors SHOULD define their own category roots in `errors`.
Each root MUST use the name `InternalError` or `EnvironmentError` according to its category.
Distinct failure cases SHOULD have concrete subclasses.
The owning package MUST export `errors` from its initializer.
Self-contained primitive submodules MAY define errors alongside their implementations.
`donna.lib` MUST NOT define errors because it contains constructed primitive instances.

## Internal errors

Donna MUST raise an `InternalError` when an impossible state requires explicit handling.
Examples include a missing required execution context and an unsupported internal operation.
Internal errors SHOULD NOT become output cells during normal CLI handling.

Internal errors MUST use the shared `message` and `details` interface.
Subclasses MAY declare message templates or defaults.
The shared base class MUST handle formatting.

## Environment errors

Donna MUST represent expected operational failures with instances of the shared Pydantic model `llm_tool_cli.core.errors.EnvironmentError` or its subclasses.
Donna’s environment-error root MUST inherit the shared default exit status without overriding it.
Donna error codes MUST contain only lowercase ASCII letters, ASCII digits and `_`.

Environment errors MUST declare a `code` and a `message` independently of presentation.
Leaf classes SHOULD declare their messages in `message` and corrective guidance in `ways_to_fix`.
They MAY use `{error.<field>}` placeholders to refer to structured context.
Call sites SHOULD supply only the varying context.

## Results

Donna-controlled interfaces that can report expected failures MUST return the `Result[T]` type from `llm_tool_cli`.
Success MUST use `Ok(value)`.
Failure MUST use `Err(errors)` with an `EnvironmentErrors` list, which MAY contain both Donna and shared errors.

Donna MAY translate a shared error only to add domain meaning or implement recovery.
Otherwise, Donna MUST preserve the original error values and their diagnostic records.
When an operation changes to return a result, its callers MUST handle or propagate the result according to their layer.

## `unwrap_to_error`

Code that composes result-returning operations SHOULD prefer `unwrap_to_error` when it simplifies repeated failure checks.
The decorator MUST recover only a valid `UnwrapError` and return `Err` with its original payload.
An unsuccessful unwrap outside a recovery scope is an internal error.

## Temporary environment error bridges

An external callback that cannot return a result MAY use `EnvironmentErrorsProxy` to carry expected failures.
The nearest Donna-controlled boundary MUST recover the proxy into a failed result before it reaches CLI error reporting.

## Exception boundaries

Donna MUST convert expected low-level failures at its own external boundaries into Donna environment errors.
These failures include `pydantic.ValidationError` and `ValueError` caused by invalid external input.
Validation hooks MAY raise the exceptions required by their framework.
Shared validation results MUST propagate unchanged.
Donna MUST NOT treat an exception raised by `llm_tool_cli` as an environment error.

## CLI mapping

`llm_tool_cli` MUST own skill failures, protocol option validation and protocol diagnostics.
Before result-based execution, Typer and Click MAY use their standard argument parsing errors and exits.

Lower layers MUST NOT print errors, write protocol records or terminate the process.
After protocol selection, Donna MUST delegate error reporting and termination to `llm_tool_cli` under the [CLI error and exit rules](../behavior/cli.md#errors-and-exit-codes).
The reporting boundary MUST use the library’s typed environment-error cells directly, including for artifact views.
Donna MUST NOT wrap these cells or maintain a second rendering or exit path.
Non-CLI error types MAY declare exit status overrides through the shared core contract only where the CLI contract permits an override.

Donna MUST manage workspace and runtime context setup and restoration on both success and failure.
On failure, Donna MUST restore the context before terminal error reporting.
Donna MUST NOT catch errors to journal them.

## Warnings

Donna MUST use warnings only for non-fatal problems that still allow the operation to produce useful requested output.
Donna MUST NOT use warnings for any of the following failures.

- Invalid arguments.
- Configuration that cannot be loaded.
- Artifact failures that prevent the requested validation.
- Workflow execution failures.

Donna MUST submit warning cells to the scoped emitter provided by `llm_tool_cli`.
The emitter MUST buffer warnings until finalization and deliver them in the order specified by the [CLI output contract](../behavior/cli.md#donna-cells).

## Naming error classes

Concrete error names SHOULD be short and descriptive.
They SHOULD omit redundant suffixes such as `Error` or `Failure` when the category is clear.
