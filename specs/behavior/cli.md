# CLI Interface

## Goal of the document

This document describes Donna's command-line interface.

## Scope

CLI behavior; the following are out of scope:

- workflow operation semantics.
- Markdown parsing.
- configuration fields.
- internal session representation.
- exact skill prose.

The following concepts appear only to specify input/output boundaries:

- project roots.
- ids.
- workflows.
- action requests.
- sessions.

## General behavior

References to `llm-tool-cli` use the version pinned in `pyproject.toml`.
The root MUST expose the command group `donna [GLOBAL_OPTIONS] COMMAND [COMMAND_OPTIONS]`.
It MUST NOT directly start or continue workflows.

All cells, including journals, warnings and errors, MUST use stdout.
Apart from generated ids, output MUST be deterministic when command inputs and project state are unchanged.
Inputs include the configuration and working directory.

The [configuration contract](config.md) applies to workspace commands.
The `skill`, `init` and `version` commands MUST work without an existing configuration.
Session commands MUST operate under the configured session directory.

## Commands

Donna MUST support the following command forms.

- `init` — Starter configuration.
- `list` — Discover workflows.
- `describe WORKFLOW` — Inspect a workflow's startup inputs, declared outputs and run command.
- `render [OPTIONS] ARTIFACT` — Render an artifact.
- `validate [OPTIONS] [ARTIFACT...]` — Validate selected/all artifacts.
- `new-session` — Fresh session.
- `continue [--var NAME=VALUE]...` — Advance queued work or retry a failed operation.
- `status` — Concise session status.
- `details` — Detailed session state.
- `run WORKFLOW` — Start a workflow.
- `complete-action-request ACTION_REQUEST_ID NEXT_OPERATION [--var NAME=VALUE]...` — Complete a request and queue its next operation.
- `skill [DOCUMENT]` — Built-in documentation.
- `version` — Tool version.
- `--help` — Root help.

## Application identity

LLM cell framing MUST use `DONNA`, including error cells produced during argument parsing.

## Output behavior

Donna MUST support the `human`, `llm` and `automation` protocols in `specs/behavior/protocol.md` in `llm-tool-cli`.
All Donna cells MUST follow that specification’s *Cell formatting* and *Output delivery* contracts.
Artifact descriptions and action requests MAY use normalized Markdown formatting.
Automation output MUST preserve rendered content without additional trimming.
Help and argument-parsing diagnostics MAY use plain text.
Output MUST NOT contain color or styling escapes.

Commands MAY emit journals during execution.
Task attribution MUST identify the task being processed according to consistent session state.
Work-unit and operation ids MUST identify the current execution.
Uncommitted state changes MUST NOT change that attribution.
Session-load environment failure MUST preserve the event, actor, and execution context without creating a session, using no task id.
Absent task id MUST mean no active task or unavailable session context.
Expected output-delivery failures MUST be reported as command failures.
Unexpected failures MUST propagate.
Compact human and LLM journals MUST trim surrounding message whitespace.

## Output protocols

### Human output

Human output SHOULD be compact terminal text.
Journals SHOULD include the following fields.

- time.
- task id when present.
- actor.
- message.

### LLM output

Agents invoking Donna as a tool MUST use `llm`.
Output SHOULD be stable/self-contained.
Journals SHOULD include the following fields.

- full timestamp.
- task.
- actor.
- work-unit.
- operation.
- message.

### Automation output

Automation output MUST follow the shared *JSON Lines serialization* contract, with stable fields and one record per journal event.
Consumers MUST ignore unknown fields.

## Donna cells

Donna MUST deliver ordinary results only after successful command completion.
Warnings MUST wait for command finalization.
The following cells MUST remain ordinary output and MUST NOT be forwarded as journal events.

- artifact-status cells.
- workflow-description cells.
- workflow-result cells.
- rendered-artifact cells.
- action-request cells.
- session-state cells.

Journaling MUST use explicit events.

Commands MAY emit multiple cells.
Consumers MUST NOT treat generated ids as deterministic.

### Workflow results

For each workflow started with `run` that declares outputs, the successful command that completes `finish` MUST return one `workflow_result` cell separate from the workflow's messages.
This can be `run`, `complete-action-request` or `continue`.
When one command finishes multiple workflows started with `run`, Donna MUST return their results in completion order.
Donna MUST check the declared outputs of a child started by `donna.lib.run_workflow` without emitting a `workflow_result` cell for that child.
Donna MUST omit the cell for a workflow with no declared outputs.
If any declared output is unassigned or has the wrong type, Donna MUST report the affected outputs, return no partial result and keep `finish` queued for [retry](#donna-continue-command).

Human and LLM output MUST show each output's name, type and final value in `contract.outputs` order.
Automation records MUST include `type = "workflow_result"` and an `outputs` object keyed by output name.
Each entry MUST include the declared `type` and the final `value` in the type's text representation.
The `output_order` array MUST list the names in `contract.outputs` order.

### Action requests

Each action request cell, including one emitted by `details`, MUST show the saved instructions and describe each distinct destination in order of its first `goto`.
In view and execution modes, `goto` MUST render the local destination id in the instructions.
Donna MUST derive inputs in the destination's current `contract.inputs` order using the issuing workflow's values.

Human and LLM output MUST group all completion commands in one block after the instructions.
Each command MUST include the request id, full destination id and one shell-quoted `--var` argument per input with a typed placeholder.
Donna MUST enclose optional arguments in square brackets and distinguish current workflow values from local defaults.

Automation records MUST include a `transitions` array with the full `next_operation` and an `inputs` array per destination.
Each input MUST include `name`, `type` and any declared `description`.
It MUST include `default` exactly when optional, as the text of the value used on omission.

### Human cell example

Human output SHOULD follow this shape:

```text
can_continue: False
pending_action_requests: 0
queued_work_units: 0
tasks: 0

The session is IDLE.

```

### LLM cell example

LLM output SHOULD follow this shape:

```text
--DONNA-CELL <cell-id> BEGIN--
kind=session_state_status
media_type=text/markdown
can_continue=False
pending_action_requests=0
queued_work_units=0
tasks=0

The session is IDLE.
--DONNA-CELL <cell-id> END--
```

### Automation cell example

Automation output SHOULD follow this shape:

```json
{"can_continue":false,"content":"The session is IDLE.","id":"<cell-id>","pending_action_requests":0,"queued_work_units":0,"tasks":0}
```

## Global options

Donna MUST follow these contracts in `specs/behavior/cli.md` in `llm-tool-cli`.

- *Application setup* for help and completion.
- *Configuration option* for `--config`.
- *Cache directory option* for `--cache-dir`.
- *Protocol option* and *Protocol selection* for `-p` and `--protocol`.
- *Invocation context* for command settings, project lifetime and output isolation.

## Artifact id arguments

Artifact and artifact section arguments MUST follow the [CLI path input rules](file_paths.md#cli-path-inputs).
Loading existing artifacts MUST require visibility through configured workflow directories.

## `donna init` command

Init MUST follow the *Initialization command* contract in `specs/behavior/cli.md` in `llm-tool-cli` with Donna’s [starter configuration](config.md#starter-configuration).

**Example:** `donna --config /path/to/project/donna.toml init` selects an explicit target.

## `donna list` command

List MUST load the workspace configuration and emit one status cell per distinct artifact id in [discovery order](config.md#workflow-directories), keeping the first occurrence across overlapping directories.
Artifact/session arguments MUST NOT be accepted.
List MUST keep the workflow summary free of generated commands and variable descriptions.

## `donna describe` command

Describe MUST load one visible workflow in view mode and emit one `workflow_description` cell with its `artifact_id`, `artifact_kind`, `artifact_title` and rendered summary.
It MUST reject an artifact whose primary section is not a workflow.
It MUST NOT start a workflow or create or change a session.

Describe MUST show only the workflow's declared inputs and outputs, preserving the order of each list.
Each entry MUST include its name, type and any declared description.
Inputs without a declared default MUST be marked as required.
Other inputs MUST show the declared default, independent of any running workflow.

Human and LLM output MUST include a `donna run` command with the selected protocol, configuration path and normalized workflow id, even when there are no inputs.
It MUST show each input as a shell-quoted `--var` assignment with a typed placeholder and enclose optional arguments in square brackets.

Automation output MUST preserve the rendered summary in `content` and include `inputs` and `outputs` arrays, including empty arrays.
Each entry MUST include `name`, `type` and any declared `description`.
An entry MUST include `default` exactly when it describes an optional input, using the declared type's text representation.

## `donna render` command

Render MUST accept one normalized artifact and required `--mode MODE`, supporting `view`, `execute`, and `analysis`.
It MUST emit one `rendered_artifact` cell with `text/markdown`, `type = rendered_artifact` and rendered Markdown content.

## `donna validate` command

Validate MUST require exactly one of explicit artifact arguments or `--all`, rejecting their combination or absence.
Explicit inputs MUST each normalize/validate; `--all` MUST validate every discovered artifact.
Validation MUST include every workflow called through `donna.lib.run_workflow` and check each call even in a cycle.
Success MUST emit a success cell.

## `donna new-session` command

New-session MUST create fresh state and emit resulting session cells.

## `donna status` command

Status MUST report concise session state, including idle versus pending action requests.
`queued_work_units` MUST count work across all workflows.
`can_continue` MUST indicate whether the active workflow has queued work.
When the active workflow awaits a retry, the session summary MUST identify the failed operation by its full artifact section id in `failed_operation_id` and direct the caller to `donna continue`.
Otherwise the summary MUST omit `failed_operation_id`.

## `donna details` command

Details MUST emit the session summary followed by one action request cell for each pending action request.

## `donna continue` command

Continue MUST advance queued work for the active workflow until finish, failure, or an agent action request, and emit resulting cells.
After an execution failure, Donna MUST keep the failed operation queued with its saved values.
Only a new `continue` command that starts with that workflow active MAY retry the failed operation.
Finishing a nested workflow MUST leave the failed operation waiting, even when `continue` finishes the nested workflow.

Continue MUST accept assignments only when the active workflow awaits a retry at command start.
The caller MAY set any variable declared by that workflow or the failed operation, including names outside `contract.inputs`.
At workflow entry only workflow variables are in scope.
Donna MUST reject malformed assignments or duplicate names.
It MUST check each name and value against the declarations in scope and their types.
If any assignment is invalid, Donna MUST leave the session unchanged and MUST NOT run any operation.
Donna MUST save all accepted assignments together before retrying the same visit and keep them if it fails again.
Omitted variables MUST keep their saved values or remain unassigned.

## `donna run` command

Run MUST normalize/load `WORKFLOW` before starting it in the current session and execute until finish, failure, or an agent action request.
Before starting the workflow, Donna MUST perform the same checks as [`validate`](#donna-validate-command).

The first workflow has depth one.
Each nested run MUST count separately, even when it uses the same artifact as a suspended workflow.
If starting the workflow would exceed the [configured depth limit](config.md#workflow-depth), Donna MUST report the attempted depth and the limit without logging a start or changing the session.
Lowering the limit MUST allow existing workflows to resume and finish.

## `donna complete-action-request` command

The command MUST:

- validate the request id.
- normalize `NEXT_OPERATION` as an artifact-section id.
- verify that `NEXT_OPERATION` belongs to the same artifact as the operation that issued the request.
- verify that the issuing operation allows the transition to the selected section.
- check all assignments against the selected operation's declared inputs and types.
- complete the request.
- queue the selected operation with its accepted inputs for the workflow execution that issued the request.
- if that execution is active, immediately continue until finish, failure, or another action request.

Completing a suspended workflow's request MUST return the session details without running any operation.
Donna MUST run the queued operation when the issuing workflow becomes active again.

If Donna rejects the transition or its inputs, the action request MUST remain pending and the session MUST remain unchanged.
If a subsequent operation fails, the action request MUST remain completed.
The failed operation MUST remain queued with its inputs for `donna continue`.

## `donna skill` command

The command MUST follow the Skill command contract in `specs/behavior/cli.md` in `llm-tool-cli` and offer:

- `usage`: commands.
- `configuration`: configuration.
- `initialization`: project initialization.
- `migrations` — Configuration version identification and migration guidance.
- `workflows`: authoring/execution.
- `templates` — Reusable workflow template libraries.

Document content MUST follow Donna's `specs/behavior/skill_fixtures.md`.

## `donna version` command

The command MUST report the installed version of distribution `donna` under the Version command contract in `specs/behavior/cli.md` in `llm-tool-cli`.

## Errors and exit codes

Commands MUST follow the *Command error handling* and *Exit statuses* contracts in `specs/behavior/cli.md` in `llm-tool-cli`.
All environment errors MUST follow the library’s *Environment-error cells* contract in `specs/behavior/protocol.md`.
Configuration diagnostics MUST propagate without local translation.
Donna errors, including artifact validation, MUST use the default environment-error exit status defined by the referenced CLI contract.

Reporting terminal errors MUST NOT load or create a Donna session, including after failed initialization.

## Compatibility rules

Compatibility SHOULD preserve:

- command names.
- options.
- protocols.
- artifact/section-id syntax.
- automation field meanings.

The following MAY be compatible additions:

- commands.
- options.
- metadata fields.
- skill documents.

Breaking changes MUST be specified before implementation.
