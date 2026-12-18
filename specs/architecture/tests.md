# Test architecture

## Goal of the document

This document describes Donna’s test environment, test ownership and coverage requirements.

## Scope

This specification applies to Donna’s Python tests and their supporting modules.
It excludes CI configuration, publishing checks and performance benchmarks.

## General principles

Donna uses pytest with `pytest-mock`.
Tests and their supporting modules MUST follow the [automated test conventions](../programming/tests.md), [Python test conventions](../python/tests.md) and [pytest conventions](../python/libs/pytest.md).

Tests MUST belong to the Python project and run in the development container.
Developers SHOULD use `mise run donna:test` for the full suite or `mise run donna:test -- <path>` to select tests.
Tests MUST NOT access user-specific files outside temporary directories created by the tests.
Tests MUST NOT change Docker configuration or runtime parameters.

Only architecture tests that enforce a project-wide convention MAY inspect type annotations.

## Test module layout

Test files MUST use `test_<module>.py`.
CLI tests SHOULD live in `donna/cli/tests/`.
The [role dependency rules](modules_and_roles.md#role-dependencies) govern access to other modules’ test helpers.

## Entity tests

Entity tests MUST limit filesystem access to the [path normalization exception](../programming/tests.md#entities).
They MUST NOT restate declarations, test passive model construction or verify CLI rendering.
They SHOULD NOT repeat coverage of unchanged behavior inherited from a shared base class or provided by Pydantic.

## Error tests

### Testing `errors.py` modules

Tests MUST NOT merely repeat an error class’s static declarations.
Tests MUST NOT assert exact production messages unless a behavior specification makes them a stable contract.
Modules that only declare errors SHOULD omit `test_errors.py` when tests of the error producers cover all meaningful behavior.

### Testing error-producing behavior

The [exception boundary tests](../programming/tests.md#error-behavior) SHOULD cover Pydantic validation failures on external input.
Tests of boundaries provided by `llm_tool_cli` SHOULD verify that errors, diagnostics and CLI exit statuses remain unchanged.

Tests of error producers SHOULD assert the failure type and relevant context fields.

Tests SHOULD inspect Donna and shared errors through the returned `Result` and verify that mixed error lists survive propagation.
Tests of propagation MUST verify that shared diagnostic information survives.
Tests SHOULD verify that unexpected exceptions remain distinct from expected failures rendered by the CLI.
Tests of internal invariants MAY assert that an `InternalError` subclass is raised.

CLI tests SHOULD verify the error cells provided by `llm_tool_cli` and stdout in every protocol.
They SHOULD verify Donna’s exit and journal policies.
They SHOULD reuse the automation payload and error assertions from `llm_tool_cli` and keep parsing and journal filtering local.
Generic error projection tests MUST belong to `llm_tool_cli`.

## Output tests

Each domain test that produces output MUST bind a fresh collecting emitter for the duration of the test and restore the previous binding afterward.
CLI tests MUST use the setup and finalization provided by `llm_tool_cli`.
They MUST NOT reset application buffers themselves.

## Behavior coverage

The [test coverage requirements](../programming/tests.md#test-coverage) apply to Donna’s runtime behavior.
Tests SHOULD also cover examples in Donna’s behavior and architecture specifications that can be verified at runtime.
Changes limited to specifications, documentation, or static-analysis configuration MAY omit runtime tests when no runtime behavior is affected.
Donna-specific coverage SHOULD include the following cases.

- Configuration

  - Discovery.
  - `--config`.
  - Donna’s TOML defaults.
  - Journal commands.

- Artifacts and workflows

  - Artifact and section IDs.
  - Markdown parsing.
  - Workflow validation.
  - Primitive resolution.
  - Execution until completion, failure or an action request.
  - Action request completion and workflow transitions.

- CLI

  - Donna cells in each protocol.
  - Artifact listing, ordering and render modes.
  - Validation of explicitly selected artifacts and validation with `--all`.
  - Session status and details.

## Fixtures and temporary data

Tests MUST prepare required shared state at the start of the test or through an autouse fixture defined for the test class or module.

Tests MUST restore temporary changes to process globals, context bindings and mocks before the test ends.
This includes the selected protocol and installed workspace configuration.

## Assertions

Tests SHOULD parse automation output as JSON Lines before asserting its contents.
Cell tests MUST compare content, metadata and order independently of generated IDs.
