# `donna` Usage

`donna` is a command line tool that helps agents run predefined workflows in a deterministic way.

Treat Donna as a small workflow virtual machine for agents. A workflow is a state machine stored in project-local Donna artifacts. Donna maintains the active session state, runs workflow operations, asks the agent to apply judgment or perform work when fully deterministic execution is not enough, and waits for the agent to report which operation to run next.

Donna does not replace the agent. The agent is still responsible for reading project instructions, doing the requested work, running tools, making code changes, and reporting results. Donna serves the control-flow role: it keeps the workflow path explicit, validated, resumable, and less dependent on the agent remembering every process step.

## This Documentation

This output is built-in skill-style documentation printed by:

```bash
donna -p llm skill usage
```

Use it as the first reference for agent-side command usage in a session. Use the other built-in skill documents for narrower tasks:

- `donna -p llm skill configuration` explains `donna.toml` and identifies the supported configuration format version.
- `donna -p llm skill initialization` explains project initialization.
- Run `donna -p llm skill migrations` before upgrading an existing configuration.
- `donna -p llm skill workflows` explains Donna workflow format, layout, execution and creation best practices.
- `donna -p llm skill templates` explains Jinja includes, macros, and reusable workflow libraries.
- `donna -p llm skill usage` prints this document.

## Output Protocols

Donna supports three protocol modes:

- `llm`: structured cell output intended for agents.
- `human`: compact terminal output intended for people.
- `automation`: JSON Lines output intended for programs.

Use `llm` when invoking `donna` as a coding agent. It is the normal choice for this documentation's examples.

Use `human` for compact terminal inspection by a person.
Human output shows readable metadata and content without cell borders or generated IDs. Errors start with `Error:` and warnings with `Warning:`.

Without `--protocol`, `skill` uses `llm` and other commands use `human`. An explicit protocol overrides these defaults.

Alongside command results, Donna prints journal records: short progress messages that let you follow ongoing operations, such as when a script starts and finishes. Each record includes a timestamp and execution identifiers when available.
If the project forwards records to an external command, Donna prints each record after the command succeeds. See `donna -p llm skill configuration` for journal forwarding settings.

Use `automation` when an agent or another program needs automatic processing of Donna output. Automation output is JSON Lines: each stdout line is one JSON object representing one Donna output cell or journal record.

Journal records appear as work happens. Ordinary result cells appear when the command completes successfully.

Example automation command:

```bash
donna -p automation list
```

Example automation output:

```jsonl
{"actor_id":"automation","current_operation_id":null,"current_task_id":null,"current_work_unit_id":null,"message":"List artifacts","timestamp":"2026-10-20T10:00:00Z"}
{"artifact_id":"@/workflows/polish.donna.md","artifact_kind":"donna.lib.workflow","artifact_title":"Polishing Workflow","content":"Initiate operations to polish and refine the codebase.","id":"WxVlGyfwTs-vnaTh6c46ww"}
{"artifact_id":"@/workflows/rfc/request.donna.md","artifact_kind":"donna.lib.workflow","artifact_title":"Create a Request for Change","content":"This workflow creates a Request for Change document.","id":"gPY_FHlISKu7HOphsyj-kQ"}
```

Global options go before the subcommand:

```bash
donna -p llm --config /path/to/project/donna.toml status
```

The global `--cache-dir DIRECTORY` option selects the cache location for one invocation. It leaves the project's session directory unchanged.

## Project Root

Most commands need a Donna project. If `--config` is omitted, Donna discovers the project root by searching upward from the current working directory for `donna.toml`.

Use `--config PATH` when running from outside the intended project tree or when there is any ambiguity. The path points to the active `donna.toml`; the project root is the directory that contains it:

```bash
donna -p llm --config /path/to/project/donna.toml list
```

Donna uses project-root anchored ids for workflow artifacts. The `@/` prefix means "from the Donna project root":

```bash
donna -p llm run @/workflows/some-workflow.donna.md
```

Relative artifact paths passed to CLI commands are resolved from the process current working directory, then normalized to project-root anchored ids. Absolute artifact paths are accepted only when they point inside the Donna project root. Prefer `@/` paths in agent notes and workflow instructions because they are independent of the current working directory.

Artifact section ids append `:section_id` to an artifact id:

```bash
donna -p llm complete-action-request AR-12-m @/.session/donna/workflow.donna.md:next_step
```

`donna skill ...`, `donna version`, and `donna init` do not require an existing Donna project config.

## Agent Safety Rules

1. Read the project's own agent instructions before using Donna.
2. Use `-p llm` unless a human explicitly asks for human output or a program needs automation output.
3. Run `status` before deciding what to do with a session.
4. If Donna says the session is awaiting your action, address the pending action requests before unrelated work.
5. If the developer asks for new work while Donna has pending work units or action requests, ask whether to continue the current session or start a new one.
6. Run workflows only when explicitly instructed by the developer, project instructions, or Donna.
7. Use the action request id and next operation id exactly as Donna provides them. Do not invent operation ids.
8. Do not run `new-session` unless you understand the consequence and the developer or project instructions allow it.

## Usage Patterns

### Workflow Execution

Before starting a workflow, use `describe` to check its startup inputs, declared outputs and run command.
This reads the selected workflow without starting it or changing the session.

```bash
donna -p llm describe @/workflows/inputs.donna.md
```

Human and LLM output includes a `run` command even for a workflow with no inputs.
For example, a workflow with a required string `x`, an optional integer `y` and a declared output `z` could show this command.

```text
donna -p llm --config /project/donna.toml run @/workflows/inputs.donna.md \
    --var 'x=<string>' \
    [--var 'y=<integer>']

# Inputs
#   x  <string>   [required]
#       Text to check.
#   y  <integer>  [default: 1]
#       Number of attempts.

# Outputs
#   z  <string>
#       Check summary.
```

In both startup and action completion commands, replace each typed placeholder with a value.
Keep each `NAME=VALUE` assignment as one shell argument.
Supply every input marked `[required]`. Remove the brackets around optional arguments you supply.
To keep a default, omit the entire bracketed argument and remove any trailing backslash.

For example, this command supplies both inputs.

```bash
donna -p llm --config /project/donna.toml run @/workflows/inputs.donna.md --var 'x=one = two' --var y=42
```

Donna splits at the first `=`, so `x` receives `one = two`. Use `--var x=` for an empty string.

In automation output, `describe` keeps the workflow summary in `content`. The `inputs` and `outputs` arrays follow the order of the corresponding lists in the workflow contract.
Each entry gives its `name`, `type` and any declared `description`. Only optional inputs have a `default`, expressed as text.
Pass only startup inputs to `run`.

`run` validates the workflow, the workflows it calls and all supplied inputs before starting it in the current session.
If startup validation fails, Donna leaves existing work unchanged. Correct the workflow or the assignments and retry `run`.
`continue` advances work that was already queued.

Once the workflow starts, Donna executes operations until it needs agent work, finishes, or reports an error. Some operations may take time because they run scripts, validators, formatters, tests, or other tools. Wait for the command to finish and read all emitted cells before deciding what to do next.

When Donna emits an action request, perform the requested work. Choose one destination that matches the result.
In human and LLM output, the completion block gives one command for each destination. Each command already includes the request id and the full destination id.
For example, a destination with a required string `x` and an optional integer `y` might have this template.

```text
### next_step

donna -p llm --config /project/donna.toml complete-action-request AR-12-m @/workflows/example.donna.md:next_step \
    --var 'x=<string>' \
    [--var 'y=<integer>']

# Inputs
#   x  <string>   [required]
#       Explain the result.
#   y  <integer>  [default: 1]
#       Number of attempts.
```

Fill in the command for the chosen destination just as you would for `run`.

```bash
donna -p llm --config /project/donna.toml complete-action-request AR-12-m @/workflows/example.donna.md:next_step --var 'x=one = two' --var y=42
```

`[current: VALUE]` means omission keeps the workflow's current value. `[default: VALUE]` means omission uses the local default for this visit.
If Donna rejects the assignments, correct them and retry the same request id.

In automation output, read the request's `transitions` array in order. Each entry gives the full `next_operation` and its `inputs`.
Pass `action_request_id` and the selected `next_operation` to `complete-action-request`. The record's `id` identifies the output cell.
Each input gives its `name`, `type` and any declared `description`. An optional input also includes `default`, the text Donna uses on omission. An empty string counts as a value.

On acceptance, `complete-action-request` removes the request and queues the selected operation with its inputs for the workflow that issued it.
If that workflow is active, Donna continues immediately. It may finish the workflow, emit another action request, or run more deterministic operations before returning.
If the operation fails, use `donna -p llm continue` to retry it with the saved values. The request remains complete.

### Workflow Results

Read the output of the command that finishes the workflow. It can be `run`, `complete-action-request` or `continue`.
If you started the workflow with `run` and `describe` listed outputs, Donna returns their final values in a separate `workflow_result` cell after the finish message.
For example, the workflow above could return `z (string) = "All checks passed"`.
Donna quotes strings so you can see empty strings, surrounding spaces and line breaks.

In automation output, look for `"type":"workflow_result"`. Read the names in `output_order` and look up each name in `outputs`.
For example, `outputs.z` could be `{"type":"string","value":"All checks passed"}`. The `value` field is text even for numbers.

If an output is missing or has the wrong type, Donna keeps `finish` queued and returns no partial result.
Retry with the same global options. For example, this command supplies `z` without repeating earlier operations in that workflow or reopening a completed request.

```bash
donna -p llm --config /project/donna.toml continue --var 'z=All checks passed'
```

Workflows without declared outputs finish with a message alone. Use `donna -p llm status` to check for remaining tasks.
When the workflow is finished, report the result to the developer before starting unrelated work.

### Nested Workflows

Only one workflow runs at a time. Starting a child workflow suspends its parent until the child finishes.
The `tasks` count in `status` includes the active workflow and all suspended parents.

#### Automatic calls

`donna.lib.run_workflow` starts the child automatically with the parent's selected values and the child's remaining defaults.
If the call fails because a source has no value, the parent stays active. Retry with the parent's variable name.
For example, if the parent supplies a string `y` to child input `x`, use `donna -p llm continue --var y=draft`.

Once the child starts, handle any action requests from the child as usual.
Donna queues the parent's next operation only after the child finishes successfully.
While the child waits for an action, `status` can show `tasks=2`, `queued_work_units=0` and `pending_action_requests=1`.
Donna shows the child's messages and checks its declared outputs without emitting a `workflow_result` cell for the child.
When the child finishes, Donna copies the outputs selected by the parent and runs the parent's next operation in the same command.
If the child's `finish` fails, the parent keeps its previous values.
To [retry a missing output](#workflow-results), use the child's output name in `donna -p llm continue --var NAME=VALUE`.
If the parent's next operation fails, `continue` retries that operation with the returned values and skips the completed child.
If the call exceeds the project's depth limit, the parent stays at `run_workflow`. Once the limit permits the call, retry with `donna -p llm continue`.

#### Starting a child with `run`

Keep the parent's request id when starting a child, especially when both runs use the same workflow file.
`donna -p llm details` lists pending requests from oldest to newest.
When the active workflow is waiting for an action, its request appears last. Earlier requests belong to suspended parents.
When `failed_operation_id` is present, all pending requests belong to suspended parents.

If another `run` would exceed the project's depth limit, Donna rejects it and leaves the session unchanged.
Once the limit allows the requested workflow, repeat the original `run` command. The rejected start queues no work for `continue`.

If you have finished the work for a suspended request, you can report completion while the child is active.
Donna applies the assignments to the parent, saves its next operation and returns the session details without running any operation or retrying a failed child script.
When the child finishes, Donna automatically runs the operation you selected for the parent. This can run a script.

If you started the child after a parent operation failed, finishing the child leaves that operation waiting.
Even if `continue` finished the child, retrying the parent requires a separate `donna -p llm continue` with the parent active.

If you need the child's result, leave the parent request pending until you have recorded that result.
If a queued parent operation fails in the same command that finishes the child, Donna discards the buffered child result. The child stays finished.
For example, if the parent asks you to run a check in a child workflow, start the child with `donna -p llm run ...`.
When the child finishes, record its result and use it to choose the parent's next operation.
If both workflows return outputs in the same command, the child's result comes first.
Starting a child with `run` leaves the parent's variables unchanged.

### Start Workflow

A developer or project instruction explicitly asks you to run a Donna workflow, and Donna has no active work that must be continued first.

Read project instructions and this usage document if you have not already:

```bash
donna -p llm skill usage
```

Inspect the current session before starting anything:

```bash
donna -p llm status
```

If Donna reports pending work units or action requests, do not start unrelated work silently. Ask whether to continue the current session or start a new one.

List available workflows if you have not been given a specific workflow to run:

```bash
donna -p llm list
```

Inspect the selected workflow, even when you already know its id.

```bash
donna -p llm describe @/workflows/example.donna.md
```

Fill in the printed `run` command and follow the [workflow execution instructions](#workflow-execution).

### Continue Workflow

Donna has queued work units, pending action requests, a workflow command tells you to continue, or the developer asks you to continue the current Donna workflow.

Inspect the current session:

```bash
donna -p llm status
```

Check `can_continue` before using `continue`. The `queued_work_units` count includes operations queued on suspended workflows.
When `can_continue=False`, `continue` has no work to run. If `pending_action_requests` is greater than zero, use `donna -p llm details` to see the requests.
When `can_continue=True`, `donna -p llm continue` runs the active workflow's queued work.
If `status` or `details` shows `failed_operation_id`, `continue` retries that operation with its saved values.
Check what a failed script already did before retrying it. Running it again can repeat its external effects.

```bash
donna -p llm continue
```

Use `continue --var` only when `failed_operation_id` is present.
Check the workflow's H1 and the failed operation's H2 for `[vars.NAME]` declarations.
You can set any of those variables, including ones outside `contract.inputs`. At workflow entry, only H1 variables are available.
For example, if the workflow declares an integer `x` and the failed operation declares a string `y`, you can retry with both values.

```bash
donna -p llm continue --var x=42 --var 'y=ready for review'
```

Donna checks each name and type before saving any changes. If it rejects an assignment, it skips the retry and leaves the session unchanged.
Omitted variables stay unchanged. If execution fails again, Donna keeps the accepted values and waits for another `continue`.

Strictly follow every instruction Donna gives you after that. If Donna finishes the workflow or tells you to report back, do so before doing anything else.

### Creating New Workflow

A developer or an active Donna workflow asks you to create or modify a workflow.

Read the workflow creation instructions if you have not already:

```bash
donna -p llm skill workflows
```

Create or edit the workflow source file directly. Choose the target location by this priority:

1. Use the explicitly specified filepath when the developer, project instructions, or parent workflow provides one.
2. For a temporary workflow, use a directory configured for temporary files or session artifacts.
3. For a temporary workflow if no directory for temporary files or session artifacts is configured, use the donna session directory, you can find it in `donna.toml`.
4. For a permanent workflow, use one of the directories where project-owned workflows are stored. Check `donna.toml` when the project-owned workflow directories are not obvious.

Validate the workflow:

```bash
donna -p llm validate @/workflows/example.donna.md
```

If the workflow should be discoverable, list workflows and confirm it appears with the expected summary:

```bash
donna -p llm list
```

## Session Commands

All workflow execution happens in the active session. Session state and session-created artifacts live under the configured session directory.

Donna automatically creates empty session state when a session-aware command needs it and no session state exists.

When loading a session, `status`, `details`, `run`, `continue` and `complete-action-request` check every pending action request against its workflow.
All destinations must be valid, even when you choose a different one.
If a workflow, operation or destination is missing, Donna reports the first affected request before changing the session or running operations.
Restore or fix the workflow, then use `donna -p llm details` to check the pending requests.

Create a fresh session:

```bash
donna -p llm new-session
```

`new-session` creates or **resets** Donna session state. Use it only when starting fresh work is intended.

Show concise session status, including whether Donna is idle, has queued work units, or is awaiting action:

```bash
donna -p llm status
```

Show detailed session state and pending action requests. Donna preserves the original instructions and reads the current workflow to describe each request's choices.

```bash
donna -p llm details
```

Continue queued workflow execution and emit the next action request if a workflow reaches one:

```bash
donna -p llm continue
```

Run a workflow artifact in the current session:

```bash
donna -p llm run @/workflows/polish.donna.md
```

Complete an action request:

```bash
donna -p llm complete-action-request AR-12-m @/.session/donna/workflow.donna.md:next_step
```

The first argument is the action request id. The second argument is an artifact section id in `artifact:section` form.
Use the command for your chosen transition and fill in its inputs as described in [Workflow Execution](#workflow-execution).

## Workflow Commands

Donna discovers `*.donna.md` files under the configured workflow directories. Workflow ids are project-root anchored paths such as `@/workflows/polish.donna.md`. Section ids append `:section_id`, for example `@/workflows/polish.donna.md:finish`.

List available workflows and their summaries:

```bash
donna -p llm list
```

Check the selected workflow's startup inputs, declared outputs and run command.

```bash
donna -p llm describe @/workflows/polish.donna.md
```

Render a workflow to debug how Donna sees it:

```bash
donna -p llm render @/workflows/polish.donna.md --mode view
```

Use `render` when a workflow does not validate, an operation displays unexpected instructions, or a directive does not behave as expected.

Render modes:

- `view`: Use to preview workflow text and generated agent-facing instructions. Runtime values such as task variables appear as placeholders.
- `execute`: Use to inspect execution-mode rendering. The standalone `render` command does not supply a current task, even when a session exists, so task-variable directives fail here. During workflow execution, Donna supplies that context.
- `analysis`: Use when inspecting machine-readable directive behavior, workflow transitions, and validation-related rendering.

Validate all discovered workflows:

```bash
donna -p llm validate --all
```

Validate specific workflows:

```bash
donna -p llm validate @/workflows/polish.donna.md
```

Workflow arguments accept root-anchored ids, relative paths, and absolute paths inside the project root. Prefer root-anchored ids in notes and agent instructions because they remain stable when the current directory changes.

## Project Commands

Initialize Donna in the current directory:

```bash
donna -p llm init
```

Initialize Donna in an explicit directory:

```bash
donna -p llm --config /path/to/project/donna.toml init
```

`init` creates Donna project configuration. If the target file already exists, the command reports an error and leaves the file unchanged. Read `donna -p llm skill initialization` and project instructions before using it in an existing repository.

The following command reports the installed Donna release. The configuration format has a separate version.

```bash
donna -p llm version
```

## Warnings And Errors

Donna writes results, journal records, errors and warnings to stdout. Warnings appear last and leave results and exit status unchanged. A failed command drops pending results and reports errors before any warnings.

In LLM and automation output, error cells contain `type = error`, a diagnostic `code`, context fields, and the formatted message in `content`. Human output shows the message and corrective guidance first, followed by diagnostic fields. Read the message and any corrective guidance before continuing.

Success exits with `0`. Explicit invalid arguments, such as malformed or duplicate `--var` assignments, use `1`.
Configuration errors use `2`. Other environment errors use `3`, including workflow validation failures and missing, unexpected or incorrectly typed workflow or operation inputs.
When several errors occur, the highest status wins. Framework argument-parsing errors retain status `2` and may use plain-text stderr diagnostics.
