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
- `diagram workflow [OPTIONS] WORKFLOW` — Generate Mermaid source for workflow transitions.
- `diagram session [OPTIONS]` — Generate Mermaid source for unfinished workflows and pending work.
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
- workflow-diagram and session-diagram cells.
- workflow-result cells.
- rendered-artifact cells.
- hint cells.
- action-request cells.
- session-state cells.

Journaling MUST use explicit events.

Commands MAY emit multiple cells.
Consumers MUST NOT treat generated ids as deterministic.

### Workflow results

`finish` MUST check all declared outputs, including those of child workflows.
If any outputs are missing or have the wrong type, Donna MUST list them, withhold the result and keep `finish` queued for [retry](#donna-continue-command).

The command that finishes a workflow MUST emit one `workflow_result` cell if the workflow was started with `run` and declares outputs.
It MUST omit this cell for all other workflows.
If several workflows finish in one command, Donna MUST emit their results in the order they finish.

Human and LLM output MUST show each name, type and final value in `contract.outputs` order.
Automation output MUST set `type` to `workflow_result` and list names in that order in the `output_order` array.
`outputs` MUST map each name to its declared `type` and final `value` as text.

### Variable descriptions

`describe` and action requests MUST list variables in the order they appear in `contract.inputs` or `contract.outputs`.
Each entry MUST include the variable's `name`, `type` and any `description`.

In human and LLM output, each suggested command MUST include one shell-quoted `--var` assignment per input.
The placeholder for each value MUST show its type, as in `--var 'limit=<integer>'`.
Donna MUST enclose optional arguments in square brackets.

For each optional input, automation output MUST include `default`, the text Donna uses when the caller omits that input.
It MUST omit `default` for required inputs and outputs.

### Action requests

Action requests MUST show the saved instructions and list each destination once, in order of its first `goto`.
`goto` MUST display the local id in view and execution modes.
Donna MUST use each destination's current input declarations and the issuing workflow's values.

Human and LLM output MUST group completion commands in one block after the instructions and distinguish current workflow values from local defaults.
Each command MUST include the request id and full destination id.
Automation output MUST list each destination's full `next_operation` id and `inputs` array in a `transitions` array.

### Action request hints

A `hint` cell provides guidance for one or more action requests.
Donna MUST render hints with current workflow values each time it displays a request.
Donna MUST show each hint before the first request it applies to.
Hints shown together MUST follow the order of their sections in the workflow.
Requests in the same output MUST share one `hint` cell when the same workflow section renders the same title and content.
The hint's `action_request_ids` MUST list each applicable request's `action_request_id` once, in request order.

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

Describe MUST list only the workflow's [declared inputs and outputs](#variable-descriptions).
For each input, it MUST show the default value or mark the input as required.
Human and LLM output MUST include a `donna run` command with the selected protocol, configuration path and normalized workflow id.
Automation output MUST include the summary in `content` and both `inputs` and `outputs` arrays, even when empty.

## `donna diagram` command group

Both commands MUST follow the [Mermaid diagram specification](diagrams.md) for options and source generation.
They MUST NOT start or modify workflows, run operations, or create or change a session.

By default, the commands MUST emit one result cell, `workflow_diagram` for a workflow or `session_diagram` for a session.

- Human output MUST show the Mermaid source as plain text.
- LLM output MUST enclose the source in a `mermaid` code fence.
- Automation output MUST put the cell type in `type` and the raw source in `content`.
  For workflow diagrams, it MUST also include the normalized `artifact_id`.

With `-o FILE` or `--output FILE`, Donna MUST save raw UTF-8 Mermaid source regardless of the filename extension.
Donna MUST reject the session state file, files with other hard links and `.donna.md` paths in configured workflow directories.
After writing `FILE`, Donna MUST replace the diagram cell with a success cell.
If generation fails, Donna MUST leave `FILE` untouched.
If writing fails, the command MUST fail.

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
`queued_work_units` MUST count queued work across all workflows.
`can_continue` MUST indicate whether the active workflow has queued work.
If the active workflow awaits a retry, the summary MUST show the full artifact section id in `failed_operation_id` and direct the caller to `donna continue`.
Otherwise it MUST omit `failed_operation_id`.

## `donna details` command

Details MUST emit the session summary followed by one action request cell for each pending action request.

## `donna continue` command

Continue MUST advance queued work for the active workflow until finish, failure, or an agent action request, and emit the resulting cells.
A failed operation MUST stay queued with its saved values until the caller runs `continue` while that workflow is active.

Callers MAY use `--var` only when retrying a failed operation.
They MAY set any variable declared by the workflow or the failed operation, even if it is not listed in `contract.inputs`.
If `failed_operation_id` identifies the workflow section (H1), only workflow variables are in scope.

Each assignment MUST use `NAME=VALUE` with a variable in scope and a value of its declared type.
Callers MUST NOT assign the same variable twice in one command.
Donna MUST reject invalid assignments without changing the session or running an operation.

Before retrying, Donna MUST save all assignments together and keep the saved values of variables the caller omitted.
Donna MUST retry the failed operation without repeating the call that supplied its inputs.
The assignments MUST persist even if the retry fails.

## `donna run` command

Run MUST normalize/load `WORKFLOW` before starting it in the current session and execute until finish, failure, or an agent action request.
Run MUST [validate](#donna-validate-command) the workflow before starting it.

Each unfinished workflow in the session MUST count toward the [depth limit](config.md#workflow-depth), including repeated runs of the same artifact.
If starting a workflow would exceed the limit, Donna MUST report both the attempted depth and the limit.
It MUST NOT log a workflow start or change the session.

## `donna complete-action-request` command

The command MUST:

- validate the request id.
- normalize `NEXT_OPERATION` as an artifact-section id.
- verify that `NEXT_OPERATION` belongs to the same artifact as the operation that issued the request.
- verify that the issuing operation allows the transition to the selected section.
- validate assignments against the selected operation's input names and types.
- complete the request.
- queue the selected operation and its inputs for the workflow that issued the request.
- if that workflow is active, immediately continue until finish, failure, or another action request.

For a suspended workflow, Donna MUST return session details without running any operation.
The queued operation MUST run when that workflow resumes.

If Donna rejects the transition or any input, the action request MUST remain pending and the session MUST remain unchanged.
If a subsequent operation fails, the action request MUST remain completed.
The failed operation MUST remain queued with its inputs for `donna continue`.

## `donna skill` command

The command MUST follow the Skill command contract in `specs/behavior/cli.md` in `llm-tool-cli` and offer:

- `usage`: commands.
- `configuration`: configuration.
- `initialization`: project initialization.
- `migrations` — Configuration version identification and migration guidance.
- `migration-1-to-2` — Migration from configuration version 1 to 2.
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
