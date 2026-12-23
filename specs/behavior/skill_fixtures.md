# Skill Fixtures

## Goal of the document

This document describes packaged Markdown documentation printed by `donna skill`.

## Scope

This specification covers built-in skill fixtures.
The following are out of scope:

- exact prose.
- CLI parsing.
- rendering.
- configuration semantics beyond examples.
- external agent-skill installation.

## Availability

Built-in skill documentation MUST be included in the installed distribution and be available without project configuration.

## Fixture set

Every document offered by the [skill command](cli.md#donna-skill-command) MUST have packaged Markdown content.
All Donna fixtures MUST follow [Writing Skill Fixtures](../documentation/skill_fixtures.md).
Agent-facing commands SHOULD use `donna -p llm ...`.

Usage and configuration MUST distinguish the configuration format version from the Donna release.
Usage, configuration and initialization MUST direct agents upgrading an existing configuration to `donna -p llm skill migrations`.

## Usage fixture

Usage MUST describe:

- command invocation/output and protocols.
- root discovery and `--config`.
- root-anchored artifact/section ids.
- access to other skills.
- existing-session safety.
- workflow lifecycle:

  - startup.
  - continuation.
  - action completion.
  - nesting.
  - creation/editing when instructed.

- session and artifact commands.

Usage MUST explain how to generate [workflow and session diagrams](cli.md#donna-diagram-command-group) and direct agents to `donna -p llm skill workflows` for diagram customization.
It MUST NOT direct agents to run workflows without developer, project, or Donna instructions.

## Configuration fixture

Configuration MUST describe `donna.toml`, its project-root meaning, and journal placeholders, using schema-compatible examples.
It SHOULD illustrate:

- minimal and generated starter configurations.
- `session_dir`.
- `workflow_dirs`.
- `defaults`.
- `journal.cmd`.

It SHOULD recommend project-owned workflow/session directories consistent with defaults and explain command-based validation.

## Initialization fixture

Initialization MUST explain:

- `donna init`.
- no overwrite.
- `--config` target/root selection.
- configuration-only creation without workflow files.
- lazy runtime session-directory creation.

It SHOULD guide starter review/filling, first workflows only when explicitly requested, and validation using current commands.

## Migration index

The `migrations` fixture MUST direct agents to `donna -p llm skill configuration` for the supported configuration version without repeating it.
It MUST explain how Donna interprets an omitted `version` under the [configuration contract](config.md#toml-structure).
It MUST distinguish an omitted version from an invalid value whose meaning needs confirmation.
It MUST list available migration steps in version order or state that none are available.
It MUST give the command to read each step.
It MUST tell agents to stop if a required step is missing or the file uses a newer format.
For a newer format, it MUST direct agents to use a Donna release that supports the file.
It MUST explain how to check workflow discovery and validate workflows after editing the configuration.

Each migration step MUST have its own fixture available through `donna skill`.

## Workflows fixture

Workflows MUST describe:

- `.donna.md` Markdown format and H1/H2 structure.
- artifact, section, and artifact-section ids.
- configuration and script fences.
- standard operations in `donna.lib`:

  - `request_action`.
  - `run_script`.
  - `run_workflow`.
  - `output`.
  - `finish`.

- `donna.lib.text` as a text section, not an operation.
- `donna.lib.goto` action transitions.
- `donna.lib.task_variable` rendering.
- `donna.lib.path` normalized root-anchored/absolute paths.
- `donna.lib.include` for inserting UTF-8 file text.
- using reusable template libraries.
- validation expectations.

Workflows MUST explain how Donna derives diagrams from workflow declarations and how [optional section overrides](diagrams.md#section-overrides) affect presentation.
It MUST instruct agents to leave diagram settings untouched unless the developer explicitly requests customization.
This includes omitting `[diagram]` when creating a workflow and preserving existing settings when editing one.
When the developer requests customization, the fixture MUST tell agents to change only the requested settings.

It MUST include a complete minimal workflow.

## Templates fixture

The templates fixture MUST cover the following topics.

- Configuring template directories, searching them in order, and selecting exact project paths.
- Including fragments and importing macros with the caller's context.
- Organizing libraries of operations, command snippets, and sections.
- Overriding shared templates.
- Previewing and validating templated workflows.

It MUST include a complete workflow that imports and calls a parameterized operation macro.
