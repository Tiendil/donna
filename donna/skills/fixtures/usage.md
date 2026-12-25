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

Use `describe` to see the workflow's inputs, outputs and run command without changing the session.

```bash
donna -p llm describe @/workflows/summarize.donna.md
```

This is the full LLM output for the example in `donna -p llm skill workflows`. The timestamp and cell id vary.

````text
2026-12-22T10:50:47.868771+00:00 [-] <agent> [-] [-] Describe workflow `@/workflows/summarize.donna.md`
--DONNA-CELL R3jffrjTTT2IG2K7vFMSXA BEGIN--
kind=workflow_description
media_type=text/markdown
artifact_id=@/workflows/summarize.donna.md
artifact_kind=donna.lib.workflow
artifact_title=Summarize

## Run command

Replace each typed placeholder with a value. Keep each assignment as one shell argument.
Remove the brackets around optional arguments you supply. Omit unused arguments and any trailing backslash.

```text
donna -p llm --config /project/donna.toml run @/workflows/summarize.donna.md \
    --var 'draft=<string>' \
    [--var 'limit=<integer>']

# Inputs
#   draft  <string>   [required]
#       Text to summarize.
#   limit  <integer>  [default: 50]
#       Maximum words in the summary.

# Outputs
#   summary  <string>
#       The agent's summary.
```
--DONNA-CELL R3jffrjTTT2IG2K7vFMSXA END--
````

Follow the same instructions for `run` and `complete-action-request`. Here the caller supplies the required draft and lowers the word limit to 10.

```bash
donna -p llm run @/workflows/summarize.donna.md --var 'draft=The tests passed.' --var limit=10
```

Omitting an optional input uses the value marked `[default: …]` or keeps the workflow value marked `[current: …]`.
Passing `--var draft=` sets an empty string. Donna splits the assignment at the first `=`.
Pass only startup inputs to `run`.

If startup validation fails, correct the inputs or workflow and repeat `run`.
Once started, Donna runs until it finishes, fails or requests an action. Some operations may take time because they run scripts, validators, formatters, tests, or other tools. Wait for the command to finish and read all emitted cells before deciding what to do next.

When Donna needs you to act, it prints an `action_request` with instructions and a choice of completion commands.
Before the request, you may see a `hint` with extra guidance, such as project conventions.
Read every hint that lists the request's `action_request_id` in `action_request_ids`.

Do the work and choose one completion command for the request. Hints need no reply.
Keep the request id and destination as printed. This example passes the summary to `finish`.

```bash
donna -p llm complete-action-request AR-12-m @/workflows/summarize.donna.md:finish --var 'summary=Tests passed.'
```

If Donna rejects the inputs, correct them and resubmit the same request.
Once Donna accepts the request, it queues the chosen operation and continues if the workflow is active. It may finish the workflow, emit another action request, or run more deterministic operations before returning.
If that operation fails, [retry it with `continue`](#continue-workflow).

### Workflow Results

If `describe` lists outputs, the command that finishes the workflow started with `run` returns them in a `workflow_result` cell.
In this example, the result is `summary (string) = "Tests passed."`.

After the workflow finishes, check the session status. If `tasks=0`, the session is idle.
Otherwise, follow [Continue Workflow](#continue-workflow) to handle pending action requests or run queued work.

```bash
donna -p llm status
```

When the workflow is finished, report the result to the developer before starting unrelated work.

### Nested Workflows

Starting a child suspends its parent. Only the newest unfinished workflow is active.
`status` counts both active and suspended workflows in `tasks`.

#### Automatic calls

`donna.lib.run_workflow` starts a child automatically. Handle its requests as usual. Donna passes the selected outputs directly to the parent and resumes it without a separate child result cell.

#### Starting a child with `run`

If a request asks you to start a child with `run`, keep the parent request id. Record the child's result before completing the parent request. The parent's variables stay unchanged until you assign them.

`donna -p llm details` lists pending requests oldest first. Completing a suspended parent's request queues its next operation until the child finishes. A previously failed parent operation still needs a separate `continue` once the parent is active.

### Automation Fields

- `describe` returns the summary in `content` and ordered `inputs` and `outputs` arrays.
- A record with `type = "hint"` contains `hint_id`, `title` and Markdown `content`. Its `action_request_ids` array identifies the requests it applies to.
- To complete a request, choose an entry in `transitions`. Use the request's `action_request_id` and the entry's `next_operation` and `inputs`. The record's `id` identifies the cell.
- Each variable has a `name`, `type` and optional `description`. Only optional inputs have a `default`, the text used on omission.
- For `workflow_result`, read names from `output_order` and look up each `type` and text `value` in `outputs`.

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

Inspect the selected workflow.

```bash
donna -p llm describe @/workflows/summarize.donna.md
```

Fill in the printed `run` command as shown in [Workflow Execution](#workflow-execution).

### Continue Workflow

Donna has queued work units, pending action requests, a workflow command tells you to continue, or the developer asks you to continue the current Donna workflow.

Inspect the current session:

```bash
donna -p llm status
```

If `can_continue=False`, check pending requests with `donna -p llm details`. Queued work may belong to a suspended workflow.
If `can_continue=True`, advance the active workflow.

```bash
donna -p llm continue
```

When `failed_operation_id` appears, `continue` retries that operation with its saved values. Check for side effects before repeating a script.
Only on retry can you change variables declared by the workflow or failed operation, including those outside `contract.inputs`.

```bash
donna -p llm continue --var limit=20
```

Donna saves all valid assignments together before retrying and keeps them even if the retry fails. If any assignment is invalid, nothing changes.

Strictly follow every instruction Donna gives you after that. If Donna finishes the workflow or tells you to report back, do so before doing anything else.

### Create or Edit a Workflow

When a developer or an active workflow asks you to write a workflow, first read the authoring guide.

```bash
donna -p llm skill workflows
```

Create or edit the workflow source file directly. Choose the target location by this priority:

1. Use the explicitly specified filepath when the developer, project instructions, or parent workflow provides one.
2. For a temporary workflow, use a directory configured for temporary files or session artifacts.
3. For a temporary workflow if no directory for temporary files or session artifacts is configured, use the donna session directory, you can find it in `donna.toml`.
4. For a permanent workflow, use one of the directories where project-owned workflows are stored. Check `donna.toml` when the project-owned workflow directories are not obvious.

Write each action request's instructions in its body, even when you include them from a file.
Use a hint for guidance that several requests share or that should stay up to date while a request is pending.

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

Donna creates a session as needed. If none exists, `diagram session` shows `Idle` without creating one.

Create a fresh session:

```bash
donna -p llm new-session
```

`new-session` creates or **resets** Donna session state. Use it only when starting fresh work is intended.

Show concise session status, including whether Donna is idle, has queued work units, or is awaiting action:

```bash
donna -p llm status
```

Show pending requests, including those from suspended workflows.

```bash
donna -p llm details
```

Donna keeps the original instructions and refreshes hints and completion commands.
If several requests share a hint, Donna shows it once before the first of them and lists all their IDs.
If the hint's title or text differs between requests, Donna shows each version separately.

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
Fill in the inputs as shown in [Workflow Execution](#workflow-execution).

## Workflow Commands

Donna discovers `*.donna.md` files under the configured workflow directories. Workflow ids are project-root anchored paths such as `@/workflows/polish.donna.md`. Section ids append `:section_id`, for example `@/workflows/polish.donna.md:finish`.

List available workflows and their summaries:

```bash
donna -p llm list
```

Inspect a workflow's inputs, outputs and run command.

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

## Mermaid Diagrams

`diagram workflow` shows the paths a workflow defines. It needs no inputs and runs no operations.

```bash
donna -p llm diagram workflow @/workflows/summarize.donna.md
```

- `--depth 0` (default) shows each `run_workflow` call as one step. `--depth 1` expands direct children. Recursive calls stay collapsed.
- `--no-bindings` hides the italic mappings on arrows. For example, `stdout → log` means `log` receives the script’s standard output.
  - Script inputs and captured outputs appear on every outgoing arrow. Arguments to the next operation appear only on the paths that pass them.
  - Collapsed calls show child inputs and outputs on the arrow to the next operation.
  - Expanded calls show inputs on the arrow into the child and outputs on each return arrow.
- `--no-hints` hides hint titles and their notes. `--no-notes` hides all notes.

For diagram customization in workflow files, read `donna -p llm skill workflows`.

`diagram session` shows pending requests, queued operations and retries for each unfinished workflow without changing the session.

```bash
donna -p llm diagram session
```

The newest workflow is active. Only its queue determines whether `continue` can advance the session.
Use `donna -p llm details` for pending requests and completion commands.

### Display and output for both commands

The default is a top-to-bottom flowchart (`--syntax flowchart --direction TB`). Use `--syntax agentflow` for Agentflow or `--direction LR` for left to right.

The default YAML header sets `wrappingWidth` to `400`.
Use `--no-frontmatter` if a tool expects the source to start with `flowchart` or `agentflow`.

Both commands hide operation IDs and workflow paths by default (`--no-ids`).

- `diagram workflow --ids` shows operation IDs and each child workflow’s file path.
- `diagram session --ids` shows operation IDs and the workflow path for each run. Task and request IDs are always visible.

If you specify both forms of a flag, Donna uses the last one.

LLM output wraps the source in a `mermaid` code fence. Automation returns it in `content` with `type` set to `workflow_diagram` or `session_diagram`.

`-o FILE` or `--output FILE` saves raw UTF-8 Mermaid source. The extension does not select an image format.
Choose a separate output file, using an absolute path or one relative to the current directory. Donna replaces existing output and reports success in place of the diagram.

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

Success exits with `0`. Invalid arguments such as duplicate `--var` names use `1`, configuration errors use `2` and other environment errors, including invalid workflow inputs, use `3`.
When several errors occur, the highest status wins. Framework argument-parsing errors retain status `2` and may use plain-text stderr diagnostics.
