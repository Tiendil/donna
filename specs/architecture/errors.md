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

Top-level modules that own errors SHOULD define their own category roots in `errors`.
Each root MUST use the name `InternalError` or `EnvironmentError` according to its category.
Distinct failure cases SHOULD have concrete subclasses.
The owning package MUST export `errors` from its initializer.
Self-contained primitive submodules MAY define errors alongside their implementations.

## Internal errors

Donna MUST raise an `InternalError` when an impossible state requires explicit handling.
Examples include a missing required execution context and an unsupported internal operation.
Internal errors SHOULD NOT become output cells during normal CLI handling.

## Environment errors

Donna’s environment-error root MUST inherit the shared default exit status without overriding it.
Donna error codes MUST contain only lowercase ASCII letters, ASCII digits and `_`.

Environment errors MUST declare a `code` and a `message` independently of presentation.
Leaf classes SHOULD declare their messages in `message` and corrective guidance in `ways_to_fix`.
They MAY use `{error.<field>}` placeholders to refer to structured context.

## Results

Donna-controlled interfaces that can report expected failures MUST use `Result[T]` under the library’s *Results* contract, including its rules for translation and `unwrap_to_error`.
A single `EnvironmentErrors` list MAY contain both Donna and shared errors.
Propagation MUST preserve their diagnostic records.
An unsuccessful unwrap outside a recovery scope is an internal error.

## Temporary environment error bridges

An external callback that cannot return a result MAY use `EnvironmentErrorsProxy` to carry expected failures.
The nearest Donna-controlled boundary MUST recover the proxy into a failed result before it reaches CLI error reporting.

## Exception boundaries

Donna MUST convert expected low-level failures at its own external boundaries into Donna environment errors.
These failures include `pydantic.ValidationError` and `ValueError` caused by invalid external input.
Shared validation results MUST propagate unchanged.
Donna MUST NOT treat an exception raised by `llm_tool_cli` as an environment error.

## CLI mapping

`llm_tool_cli` MUST own skill failures, protocol option validation and protocol diagnostics.
Before result-based execution, Typer and Click MAY use their standard argument parsing errors and exits.

After protocol selection, Donna MUST delegate error reporting and termination to `llm_tool_cli` under the [CLI error and exit rules](../behavior/cli.md#errors-and-exit-codes).
The reporting boundary MUST use the library’s typed environment-error cells directly, including for artifact views.
Donna MUST NOT wrap these cells or maintain a second rendering or exit path.
Non-CLI error types MAY declare exit status overrides through the shared core contract only where the CLI contract permits an override.

Donna MUST manage workspace and runtime context setup and restoration on both success and failure.
On failure, Donna MUST restore the context before terminal error reporting.
Donna MUST NOT catch errors to journal them.

## Warnings

Donna MUST follow the *Non-fatal problems* contract in `specs/architecture/errors.md` in `llm-tool-cli`.
Workflow execution failures and artifact failures that prevent the requested validation MUST remain errors.

## Naming error classes

Concrete error names SHOULD be short and descriptive.
They SHOULD omit redundant suffixes such as `Error` or `Failure` when the category is clear.
