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
- `describe WORKFLOW` — Show inputs, outputs and the run command.
- `render [OPTIONS] ARTIFACT` — Render an artifact.
- `validate [OPTIONS] [ARTIFACT...]` — Validate selected/all artifacts.
- `new-session` — Fresh session.
- `continue [--var NAME=VALUE]...` — Advance queued work or retry a failed operation.
- `status` — Concise session status.
- `details` — Detailed session state.
- `run WORKFLOW` — Start a workflow.
- `complete-action-request ACTION_REQUEST_ID NEXT_OPERATION [--var NAME=VALUE]...` — Complete a request and queue the next operation.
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

`finish` MUST check all declared outputs, including those of child workflows.
If any are missing or have the wrong type, Donna MUST identify them, return no partial result and keep `finish` queued for [retry](#donna-continue-command).

The completing command MUST emit one `workflow_result` cell per workflow started with `run` that declares outputs, in completion order.
It MUST omit this cell for all other workflows.

Human and LLM output MUST show each output's name, type and final value in `contract.outputs` order.
Automation records MUST set `type` to `workflow_result` and list the names in the same order in the `output_order` array.
`outputs` MUST map each name to its declared `type` and final `value` as text.

### Variable descriptions

`describe` and action requests MUST list variables in contract order with each `name`, `type` and any declared `description`.
Generated human and LLM commands MUST use one shell-quoted `--var` assignment per input, with a typed placeholder and square brackets around optional arguments.
Automation output MUST include `default` for optional inputs only, as the text Donna uses when the input is omitted.

### Action requests

Action requests MUST show the saved instructions and list each destination once, in order of its first `goto`.
In view and execution modes, `goto` MUST show the local destination id.
Donna MUST use each destination's current input declarations and the issuing workflow's values.

Human and LLM output MUST group completion commands in one block after the instructions and distinguish current workflow values from local defaults.
Each command MUST include the request id and full destination id.
Automation output MUST include a `transitions` array with the full `next_operation` id and an `inputs` array for each destination.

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
List MUST omit generated commands and variable descriptions.

## `donna describe` command

Describe MUST load one visible workflow in view mode and reject non-workflow artifacts.
It MUST NOT start a workflow or create or change a session.
It MUST emit one `workflow_description` cell with `artifact_id`, `artifact_kind`, `artifact_title` and the rendered summary.

Describe MUST list only declared inputs and outputs, using the [variable descriptions](#variable-descriptions) above.
Each input MUST show its declared default or be marked as required.
Human and LLM output MUST include a `donna run` command with the selected protocol, configuration path and normalized workflow id.
Automation output MUST include the summary in `content` and both `inputs` and `outputs` arrays, even when empty.

## `donna render` command

Render MUST accept one normalized artifact and required `--mode MODE`, supporting `view`, `execute`, and `analysis`.
It MUST emit one `rendered_artifact` cell with `text/markdown`, `type = rendered_artifact` and rendered Markdown content.

## `donna validate` command

Validate MUST require exactly one of explicit artifact arguments or `--all`, rejecting their combination or absence.
Explicit inputs MUST each normalize/validate; `--all` MUST validate every discovered artifact.
Validation MUST check every `donna.lib.run_workflow` call and its target, including recursive calls.
Success MUST emit a success cell.

## `donna new-session` command

New-session MUST create fresh state and emit resulting session cells.

## `donna status` command

Status MUST report concise session state, including idle versus pending action requests.
`queued_work_units` MUST count work across all workflows.
`can_continue` MUST indicate whether the active workflow has queued work.
When the active workflow awaits a retry, the summary MUST give the full artifact section id in `failed_operation_id` and direct the caller to `donna continue`.
Otherwise it MUST omit `failed_operation_id`.

## `donna details` command

Details MUST emit the session summary followed by one action request cell for each pending action request.

## `donna continue` command

Continue MUST run the active workflow's queued work until finish, failure or an action request and emit the resulting cells.
Failed operations MUST stay queued with their saved values until a new `continue` command starts with their workflow active.

Only on that retry MAY the caller use `--var` to set any variable declared by the workflow or failed operation, even outside `contract.inputs`.
At workflow entry, only workflow variables are in scope.
Assignments MUST be well formed, use distinct names in scope and match the declared types.
Donna MUST reject invalid assignments without changing the session or running any operation.
Before retrying the same visit, Donna MUST save all assignments together and leave omitted variables unchanged.
The assignments MUST persist even if the retry fails.

## `donna run` command

Run MUST normalize/load `WORKFLOW` before starting it in the current session and execute until finish, failure, or an agent action request.
Run MUST perform the [validation checks](#donna-validate-command) before starting the workflow.

Depth MUST count every unfinished workflow in the session, including repeated runs of the same artifact.
If a new run would exceed the [depth limit](config.md#workflow-depth), Donna MUST report the attempted depth and limit without logging a start or changing the session.

## `donna complete-action-request` command

The command MUST:

- validate the request id.
- normalize `NEXT_OPERATION` as an artifact-section id.
- verify that `NEXT_OPERATION` belongs to the same artifact as the operation that issued the request.
- verify that the issuing operation allows the transition to the selected section.
- validate assignments against the selected operation's input names and types.
- complete the request.
- queue the operation and its inputs for the workflow that issued the request.
- if that workflow is active, continue immediately until finish, failure or another action request.

For a suspended workflow, Donna MUST return session details without running any operation.
The queued operation MUST run when that workflow resumes.

An invalid transition or input MUST leave the request pending and the session unchanged.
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
