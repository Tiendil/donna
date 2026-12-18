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

Donna MUST use the error models and diagnostic records defined in `specs/architecture/errors.md` of the `llm-tool-cli` version pinned in `pyproject.toml`.
Donna MUST follow that specification’s *Results* and *Non-fatal problems* contracts.

## Error ownership

`donna.core.errors` MUST define Donna’s `InternalError` and `EnvironmentError` roots as subclasses of the corresponding types in `llm_tool_cli.core.errors`.
Donna’s error types MUST derive from the corresponding Donna root.

Top-level modules that own errors SHOULD define their own category roots in `errors`.
Each root MUST use the name `InternalError` or `EnvironmentError` according to its category.
Distinct failure cases SHOULD have concrete subclasses.

## Environment errors

Donna’s environment-error root MUST inherit the shared default exit status without overriding it.

Leaf classes SHOULD declare their messages and corrective guidance.

## CLI mapping

After protocol selection, Donna MUST delegate error reporting and termination to `llm_tool_cli` under the [CLI error and exit rules](../behavior/cli.md#errors-and-exit-codes).

Donna MUST manage workspace and runtime context setup and restoration on both success and failure.
On failure, Donna MUST restore the context before terminal error reporting.
Donna MUST NOT catch errors to journal them.

## Naming error classes

Concrete error names SHOULD be short and descriptive.
They SHOULD omit redundant suffixes such as `Error` or `Failure` when the category is clear.
