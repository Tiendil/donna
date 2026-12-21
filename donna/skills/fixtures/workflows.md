# `donna` Workflows

Donna workflows are Markdown artifacts that describe finite-state machines for agent work.

Use this document when you need to create, review, debug, or change a `*.donna.md` workflow file.

A workflow does not do the agent's job. It defines control flow:

- which operation starts the work;
- which deterministic steps Donna can run by itself;
- where Donna must stop and ask the agent to act;
- which next operations are valid after each stop;
- when the workflow is complete.

The agent still reads project instructions, edits files, runs tools, uses judgment, and reports results. Donna keeps the process explicit, resumable, and validated.

## Workflow Files

Donna discovers workflow artifacts under the directories configured in `donna.toml:workflow_dirs`. For configuration details, defaults, and directory selection guidance, read `donna -p llm skill configuration`.

Only files ending with `.donna.md` are workflow artifacts.

Relative and absolute paths are accepted by Donna CLI commands when they resolve inside the Donna project root, but `@/` paths are stable from any current working directory.

## File Shape

A workflow file is a Markdown document with exactly one H1 section for the workflow, followed by zero or more H2 sections.

## IDs

Donna uses three related ids when working with workflows.

A workflow artifact id identifies the workflow file. Use project-root anchored artifact ids in workflow instructions and notes:

```text
@/workflows/do-work.donna.md
@/.session/donna/plans/implement-feature.donna.md
```

A section id identifies one section inside a workflow artifact. For workflow operations, it is the `id` field in the operation's config block:

```toml
id = "finish"
```

A full artifact section id identifies one section in one artifact by appending `:<section_id>` to the artifact id:

```text
@/workflows/do-work.donna.md:finish
```

Use full artifact section ids when completing action requests. Use local section ids in workflow config fields and `goto` directives inside the same workflow.

## Minimal Workflow

````markdown
# Example Workflow

```toml donna
[vars.current_time]
```

This workflow checks the current time, asks the agent whether it is tea time, and branches on the answer.

## Get Current Time

```toml donna
id = "get_current_time"
kind = "donna.lib.run_script"
outputs_to = { stdout = "current_time" }
goto_on_success = "ask_about_tea"
goto_on_failure = "finish"
```

```bash donna script
#!/usr/bin/env bash
date +%H:%M
```

## Ask About Tea

```toml donna
id = "ask_about_tea"
kind = "donna.lib.request_action"
```

The current time is:

```text
{{ donna.lib.task_variable("current_time") }}
```

Is it time to drink tea?

1. If yes, `{{ donna.lib.goto("turn_on_kettle") }}`.
2. If no, `{{ donna.lib.goto("finish") }}`.

## Turn On Kettle

```toml donna
id = "turn_on_kettle"
kind = "donna.lib.request_action"
```

Turn on the kettle, then `{{ donna.lib.goto("finish") }}`.

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
```

The workflow is complete. Report the result to the developer.
````

## Markdown Parsing Rules

Donna's Markdown parser uses only H1 and H2 headings as section boundaries.

- The first heading must be H1.
- There can be only one H1.
- H2 starts a tail section.
- H3 and deeper headings stay inside the current H1 or H2 section body.
- Text before the first H1 is invalid.

Donna removes `donna` config and script code fences from the rendered section description. Ordinary code fences remain visible to the agent.

Each section may have at most one config block. Donna uses TOML for section configuration.
Mark the code fence with `toml donna` or `toml donna config`. Both forms mean the same thing.

````markdown
```toml donna
id = "operation_id"
kind = "donna.lib.request_action"
```
````

For a script block, use the script language followed by `donna script`.

````markdown
```bash donna script
#!/usr/bin/env bash
echo "hello"
```
````

A `donna.lib.run_script` operation must have exactly one script block.

## Section Config

Unknown fields are invalid.
Parser line numbers start at the first line inside the config block.

In both H1 and H2, put top-level fields such as `id`, `kind`, `start_operation_id` and `next_operation_id` before the first TOML table.
Fields after a table heading belong to that table until the next heading.

Common fields:

- `id`: local section id. The H1 defaults to `primary`; H2 sections without `id` get generated unstable ids. Set explicit ids for all operation sections.
- `kind`: primitive path that tells Donna how to interpret the section. The H1 defaults to `donna.lib.workflow`; H2 sections default to `donna.lib.text`.
- `fsm_mode` — Optional operation mode. Possible values are `start`, `normal`, and `final`. The default is `normal`. For `kind = "donna.lib.finish"`, the default and only allowed value is `final`.

Section ids and variable names are case-sensitive.
Start each with an ASCII letter or underscore.
The remaining characters can be ASCII letters, digits, underscores, hyphens or dots.
Use lowercase snake case for readability.

```toml
id = "review_changes"
```

Do not rely on `fsm_mode = "start"` to choose the start operation. Donna starts from the H1 `start_operation_id` when it is set, otherwise from the first H2 section. `fsm_mode = "start"` is metadata.

## Workflow Section

Only the H1 section can use `donna.lib.workflow`. It describes the whole workflow and optionally chooses the first operation.

````markdown
```toml donna
id = "primary"
kind = "donna.lib.workflow"
start_operation_id = { id = "start", inputs_from = { z = "y" } }

[vars.x]
default = "hello"

[vars.y]
type = "integer"
default = 42

[contract]
inputs = ["x"]
outputs = ["y"]
```
````

Fields:

- `id`: optional, defaults to `primary`.
- `kind`: optional, defaults to `donna.lib.workflow`.
- `start_operation_id` selects the first operation and optionally supplies its inputs.
- `vars` holds optional workflow variable declarations.
- `contract` lists the workflow's inputs and outputs.

Omit `start_operation_id` to enter the first H2 section without bindings.
Use a bare id such as `start_operation_id = "start"` to select an operation without bindings.
The destination must be an H2 operation in either case.
In the example, `start` requires a local input `z` with no default.
The binding `z = "y"` copies the value of workflow variable `y` into `z`.

Write the H1 body as a concise summary. It is what `donna -p llm list` shows for the workflow.
Put input and output descriptions on the variable declarations. Use `donna -p llm describe @/workflows/example.donna.md` to check the contract and run command that callers see.

### Variables and the Workflow Contract

The optional `[contract]` table can go before or after the `[vars.NAME]` tables.

In the example, `[contract]` marks `x` as an input and `y` as an output.
Each list defaults to empty and keeps the order you specify.
Each name must match a declaration in `vars` and may occur once per list.
The same variable can be both an input and an output.
Quote a name containing dots in the table heading, as in `[vars."a.b"]`.

Each declaration can specify a `type`, a text `description` and a `default`.
The supported types are `string`, `integer`, `float`, `decimal`, `date` and `datetime`.
`x` uses the implicit `string` type.
Donna checks defaults when loading the workflow. Quote fractional decimal defaults, for example `default = "12.3400"`, to preserve precision.

Only names in the H1 `contract.inputs` accept values at startup.
Pass `--var NAME=VALUE` once for each input you supply. Donna parses each value using its declared type.
Supply every input without a default, even if the first operation does not read it.
For a `date` or `datetime` input, use calendar text such as `2026-12-17` or `2026-12-17T09:30`, respectively.
Donna interprets numeric values such as `20261217` as Unix timestamps in seconds, in UTC.

For the H1 above, this command overrides `x` and leaves `y` at `42`.

```bash
donna -p llm run @/workflows/example.donna.md --var 'x=hello world'
```

Omitting `--var x=...` keeps `hello`. Passing `--var x=` assigns an empty string.
Donna initializes workflow defaults once at task creation, including defaults for variables outside `contract.inputs`.
The first operation can read these values with `donna.lib.task_variable`. Later visits keep the latest assignments.

At workflow entry, every source in `inputs_from` must be a workflow input or have a default.
The same rule applies when the first operation lists a workflow variable in `contract.inputs` without a binding.
`donna validate` checks these bindings without caller values.
If `donna run` rejects the inputs, it leaves the session unchanged. Correct the assignments and retry `run`.
`donna continue` reuses saved values. Changing a workflow default only affects new tasks.

## Operation Sections

Each operation is an H2 section with a config block. The H2 title becomes the operation title. The body becomes the operation instructions, output text, or script host depending on `kind`.

Standard operation kinds are:

- `donna.lib.request_action`: stop and ask the agent to do work.
- `donna.lib.run_script`: run a deterministic shell script from the project root.
- `donna.lib.run_workflow` calls a child workflow and continues when it finishes.
- `donna.lib.output`: add information to the command output, then continue automatically.
- `donna.lib.finish`: add final information to the command output and finish the workflow task.

`donna.lib.text` is not an operation. It can be used for unreachable notes in an artifact, but a reachable workflow section must be an operation or validation fails.

### Local Variables and Operation Inputs

Use `[vars.NAME]` in an H2 operation's config block to declare a local variable.
The same rules for names, types, descriptions and defaults apply as in H1.
Two operations may each declare `[vars.z]`. Neither may declare it if the workflow already declares `z`, even without a default.

In an operation, the optional `[contract]` table lists variables that can receive an assignment on entry.
With the H1 defaults above, `start` keeps the workflow value `x = "hello"` and receives `42` from `y` as its local input `z`.

```toml
id = "start"
kind = "donna.lib.finish"

[contract]
inputs = ["x", "z"]

[vars.z]
type = "integer"
```

Each input must name a variable declared in the workflow or in this operation.
The list defaults to empty, preserves order and rejects duplicate names.
Listing `x` here leaves the workflow's startup inputs unchanged.
Only the workflow can declare `outputs`.

Each visit has its own local values.
Reusing a local name in two operations does not pass its value between them.
Every transition initializes the destination's local defaults, including defaults for variables outside `contract.inputs`.
An explicit assignment overrides the default for this visit.
Omitting a workflow variable keeps its current value.

### Automatic Transitions

For workflow entry, `run_script`, `run_workflow` and `output`, use a local operation id to continue without passing values, or a table with `id` and `inputs_from` to pass values.
Each key in `inputs_from` names a destination input. Its value names a variable in the current operation or workflow.
The source and destination input must have the same type.
Only a script can also use its built-in streams as sources.

Supply a binding for each local input that has no default.
If the destination lists a workflow variable in `contract.inputs`, you can omit its binding when the variable already has a value or a default.
Donna reads all sources before assigning any inputs. An explicit binding needs a source value even if the destination has a default.

### `request_action`

Use `donna.lib.request_action` when the next step needs agent judgment, file edits, research, tool use, or communication with the developer.

````markdown
```toml donna
id = "review_changes"
kind = "donna.lib.request_action"
```
````

Donna emits the section body as an action request and waits. The agent must complete the request by choosing one of the transitions declared in the action request body.

Declare transitions with `{{ donna.lib.goto("<next_operation_id>") }}`:

```markdown
1. Review the changes.
2. If fixes are needed, `{{ donna.lib.goto("fix_changes") }}`.
3. If no fixes are needed, `{{ donna.lib.goto("finish") }}`.
```

Each `goto` declares an allowed transition from the current request action to the target operation.

Rules:

- A reachable `request_action` operation must contain at least one `goto`.
- `request_action` cannot use `fsm_mode = "final"`.
- The next operation passed to `complete-action-request` must be one of the operation's declared `goto` targets.
- Use explicit result-based choices in the text so the agent knows which transition to select.

Explain when to choose each destination. Put input descriptions on the variable declarations.
Donna generates one completion command per destination in order of its first `goto`.
The command lists only the selected destination's `contract.inputs`, in the configured order.
Square brackets mark optional arguments. Donna shows the value it will keep or the local default it will use.
For example, suppose `finish` accepts a workflow variable `x` and a local integer `z` with no default.

```bash
donna -p llm complete-action-request AR-12-m @/workflows/example.donna.md:finish --var 'x=all done' --var z=42
```

The agent can omit `x` if it already has a value in this workflow.
The agent must supply `z` on every visit to `finish`.
The destination can read both values with `donna.lib.task_variable`.
Donna checks all assignments before completing the request. A rejected submission leaves the request and variables unchanged.

### `run_script`

Use `donna.lib.run_script` for deterministic checks or commands that Donna can run without agent judgment.

#### Passing values to a script

Use the optional `arguments_from` and `environment_from` fields in the script's H2 config to pass values without inserting them into the script source.
Both fields can read variables declared in H1 or in this H2, including variables outside `contract.inputs`.
This example uses the declarations from [Workflow Section](#workflow-section).

```toml
arguments_from = ["y", { "--label" = "x" }]
environment_from = { LABEL = "x" }
```

With the default `y = 42` and `--var 'x=hello world'`, a shell script receives `42` in `"$1"`, `--label` in `"$2"` and `hello world` in both `"$3"` and `"$LABEL"`.

- In `arguments_from`, a variable name contributes one argument. A table with one entry contributes the option and its value as two arguments. Donna preserves order and repetitions.
- In `environment_from`, each key names an environment variable to add or replace for the script and its descendants. The rest of the environment is inherited.

Donna formats each value as text and preserves empty strings, whitespace, quotes and shell characters.
If a value is unassigned or contains a NUL character, Donna stops before launching the script.
Use [retry assignments](#retrying-a-failed-operation) to supply a corrected value for the same visit.

#### Script outputs and transitions

Each script produces two built-in strings, `stdout` and `stderr`. They belong to the current visit.
Use them directly in the script's output or transition bindings.
Donna reserves these names in the workflow's H1 variables, the script's H2 variables and the script's `contract.inputs`.

- To pass a stream on one route, set `inputs_from` on that transition. The key names the destination input.
- To save a stream in a workflow variable on every exit, set `outputs_to` on the script. The key names the stream.

This excerpt passes the error output to `fix_tests` only on failure. It omits the `finish` operation.

````markdown
# Check the project

## Run Tests

```toml donna
id = "run_tests"
kind = "donna.lib.run_script"
goto_on_success = "finish"
goto_on_failure = { id = "fix_tests", inputs_from = { output = "stderr" } }
timeout = 120
```

```bash donna script
#!/usr/bin/env bash
./bin/test.sh
```

## Fix Tests

```toml donna
id = "fix_tests"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```text
{{ donna.lib.task_variable("output") }}
```

Fix the failure, then `{{ donna.lib.goto("run_tests") }}`.
````

Fields:

- `goto_on_success` selects the required transition for exit code `0`.
- `goto_on_failure` selects the required fallback transition for non-zero exit codes.
- `goto_on_code` optionally maps specific non-zero exit codes to transitions.
- `outputs_to` optionally maps one or both streams to distinct string variables declared in H1. The default is an empty mapping.
- `timeout`: optional timeout in seconds, default `60`.
- `fsm_mode`: optional, default `normal`.

For example, the following setting saves both streams on success, failure and timeout.
Declare `log` and `diagnostics` in H1. Neither needs to appear in `contract.inputs`.

```toml
outputs_to = { stdout = "log", stderr = "diagnostics" }
```

Donna checks every route before running the script. Invalid bindings prevent the workflow from starting.
Donna prepares the `outputs_to` assignments before reading the selected route's sources.
A binding can replace a workflow value just assigned by `outputs_to`.

Example with exit-code-specific routing:

```toml
goto_on_success = "finish"
goto_on_failure = "fix_failure"

[goto_on_code]
"124" = "fix_timeout"
"2" = "fix_usage"
```

Exit code `0` must not be placed in `goto_on_code`; use `goto_on_success`.

Execution behavior:

- Donna ignores whitespace before the shebang and writes the rest of the script unchanged to a temporary executable file.
- The script runs from the Donna project root.
- Stdin is closed.
- Donna decodes only streams used by `outputs_to` or the selected transition. They must be valid UTF-8.
- Donna preserves whitespace and line endings. An empty stream supplies an empty string, even when the target has a default.
- A timeout returns exit code `124`.
- Donna queues the selected next operation automatically.

If decoding fails or a source has no value after the script runs, Donna leaves the script queued without applying its `outputs_to` or transition assignments.
Donna keeps any values accepted through `continue --var` before the script ran.
Running `donna -p llm continue` repeats the script and can repeat its external effects.
The receiving operation can read its own input or the saved workflow variable with `donna.lib.task_variable`.
Pending action requests preserve the rendered text.

### `run_workflow`

Use `donna.lib.run_workflow` when the parent always calls the same child and continues at the same operation.
Set `workflow` to a visible workflow under a configured workflow directory.
Relative paths start in the calling workflow's directory. You can also use a project path such as `@/workflows/child.donna.md`.
Use `donna -p llm describe @/workflows/child.donna.md` to check the child's inputs, defaults and outputs.

Suppose `child.donna.md` lists a string `x` in both `contract.inputs` and `contract.outputs`.
The parent can use the same variable to supply the initial value and receive the result.

````markdown
# Parent

```toml donna
[vars.y]
default = "draft"
```

## Call child

```toml donna
id = "call_child"
kind = "donna.lib.run_workflow"
workflow = "./child.donna.md"
inputs_from = { x = "y" }
outputs_to = { x = "y" }
next_operation_id = { id = "after_child", inputs_from = { z = "y" } }
```

## Finish

```toml donna
id = "after_child"
kind = "donna.lib.finish"

[vars.z]

[contract]
inputs = ["z"]
```

The child returned {{ donna.lib.task_variable("z") }}.
````

The call handles the three bindings in order.

1. On the call, `inputs_from` copies `"draft"` from `y` into the child's startup input `x`.
2. When the child finishes, `outputs_to` replaces `y` with the final value of `x`, for example `"ready"`.
3. Inside `next_operation_id`, `inputs_from` copies `"ready"` from `y` into the next operation's local input `z`.

In both `inputs_from` on the call and `outputs_to`, use child names as keys and caller names as values.
The caller can use variables declared in its H1 or the calling H2. Each pair must have the same type.

Bind every child input without a default. Omit an optional binding to use the child's default.
A local source needs a default or a value supplied through the calling operation's `contract.inputs`.
If a bound workflow variable has no value, the call stays queued for [retry](#retrying-a-failed-operation) even when the child input has a default.

Map each selected child output to a distinct caller variable.
Omit `outputs_to` to ignore all child outputs. Donna still checks every declared output at `finish`.
To keep `y` only for this call, move its declaration and default into the `call_child` config. The binding to `z` still copies its value before the visit ends.

Use a bare local id for `next_operation_id` when the next operation needs no assignments.
Before starting the child, Donna checks the inputs of the parent's next operation.
Each source and each unbound workflow input must already have a value or receive one through `outputs_to`.
If the child pauses, the parent waits with its local values intact.
Donna applies the returned values and the next operation's input assignments together. An explicit input binding can replace a workflow value just assigned by `outputs_to`.

### `output`

Use `donna.lib.output` when Donna should add information to the command output and then continue automatically.

````markdown
```toml donna
id = "show_context"
kind = "donna.lib.output"
next_operation_id = "next_step"
```
````

Every `output` operation requires `next_operation_id`. It accepts a local operation id or a table with `id` and `inputs_from`.
The optional `fsm_mode` defaults to `normal`.

For example, a script can send its stdout to `show_report` with this setting.

```toml
goto_on_success = { id = "show_report", inputs_from = { report = "stdout" } }
```

These two operations display the report and pass a copy to `finish` as its local input `summary`.

````markdown
## Show Report

```toml donna
id = "show_report"
kind = "donna.lib.output"
next_operation_id = { id = "finish", inputs_from = { summary = "report" } }

[vars.report]

[contract]
inputs = ["report"]
```

Report from the script

```text
{{ donna.lib.task_variable("report") }}
```

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"

[vars.summary]

[contract]
inputs = ["summary"]
```

Review complete.

```text
{{ donna.lib.task_variable("summary") }}
```
````

If a required value is unavailable at execution, Donna leaves `output` queued with its current values.
It emits no message from that operation and applies no destination assignments.
`donna -p llm continue` retries the same visit.

### `finish`

Use `donna.lib.finish` for the terminal operation.

````markdown
```toml donna
id = "finish"
kind = "donna.lib.finish"
```
````

`finish` is always final. Omit `fsm_mode` or set it to `"final"`.
It adds the section body to the command output and completes the active workflow task. It must not have outgoing transitions.

A workflow can have several `finish` operations. At each one, every variable in the H1 `contract.outputs` must have a value of its declared type.
For a workflow started with `run`, Donna returns those values in a separate `workflow_result` cell in the order listed. It omits the cell if the list is empty.
For example, the workflow in [Workflow Section](#workflow-section) returns `y (integer) = 42` unless an operation changes `y`.
For a child started by `run_workflow`, Donna shows the usual messages and checks every output without emitting a result cell.
The finish message can describe the outcome, but its text does not assign any values.

To collect an output from an agent on the transition to `finish`, list the workflow variable in that operation's `contract.inputs`.
An output assigned earlier needs no entry in that list.
If an output is missing at `finish`, Donna keeps that visit queued for [retry](#retrying-a-failed-operation).

Use the finish body to tell the agent what to report:

```markdown
Workflow completed. Report the files changed, verification performed, and remaining risks.
```

## Transitions And Validation

Donna validates the reachable operation graph starting from the workflow start operation.

An operation is reachable when it is the start operation or it can be reached through outgoing transitions from another reachable operation.

Outgoing transitions come from operation metadata:

- `request_action`: every `{{ donna.lib.goto("...") }}` in the analyzed request body.
- `run_script`: `goto_on_success`, `goto_on_failure`, and all `goto_on_code` values.
- `output` and `run_workflow` both use `next_operation_id`.
- `finish`: no transitions.

Validation rules for the reachable graph:

- Every reachable section must exist.
- Every reachable section must be an H2 operation.
- Every reachable non-final operation must have at least one outgoing transition.
- Every reachable final operation must have no outgoing transitions.

Primitive-specific validation also runs for all sections.
Both `validate` and `run` check all workflows called through `run_workflow` before execution.
Recursive calls are allowed. The workflow depth limit applies when Donna starts each child.

Run validation after every workflow edit:

```bash
donna -p llm validate @/workflows/example.donna.md
```

Render the workflow when transitions or directives look wrong:

```bash
donna -p llm render @/workflows/example.donna.md --mode analysis
```

## Execution Notes

`donna -p llm run @/path/to/workflow.donna.md` starts the workflow in the current session.

Ordinary output, including `output` and `finish` messages, is buffered until the command completes successfully. Journals appear immediately after any configured forwarding succeeds. If a later operation fails, pending output is discarded; completed operations and saved state are not rolled back.

Execution loop:

1. Donna loads the artifact and performs the same checks as `validate` before starting at the primary workflow section.
2. Donna checks the startup inputs and creates the task with the supplied values and remaining defaults. The workflow section prepares the entry bindings and queues the first operation with its local values.
3. Donna executes queued work units for the current task.
4. Deterministic operations can queue the next operation immediately.
5. `request_action` creates an action request and pauses.
6. The agent performs the request and calls `complete-action-request` with the chosen next operation id and any input assignments.
7. Donna validates the transition and its inputs, then queues the next operation for the workflow that issued the request. Execution continues immediately if that workflow is active.
8. `finish` completes the task.

### Retrying a Failed Operation

When `donna -p llm status` shows `failed_operation_id`, `donna -p llm continue` retries the same visit.
You can use `--var` to set any variable declared in H1 or in the failed H2, including variables outside `contract.inputs`.
Donna checks the declared types and saves the assignments together before retrying.
It preserves omitted values and skips the transition that entered the failed operation.

For example, if entry copied workflow variable `y` into local variable `z`, retrying with `--var y=43` leaves `z` unchanged.
Use `donna -p llm continue --var z=43` to change the local copy.

## Workflow Stack And Child Workflows

Only the most recently started unfinished workflow is active.
Starting a child workflow suspends the parent. Finishing the child makes the parent active again.

An agent can complete a suspended parent's request if the requested work is done.
Donna queues the selected operation for that parent, even if the child uses the same workflow file.
The child keeps its current state. When the child finishes, Donna automatically runs the operation selected for the parent.
If the parent's request is still pending, the agent can complete it using its original id.

If a parent operation failed before the child started, it stays queued with its saved values when the child finishes.
Use `donna -p llm continue` with the parent active to retry that operation.

Use [`run_workflow`](#run_workflow) for an automatic call.
Use `request_action` when the agent needs to choose a child, supply values manually or use the result to choose the next operation.
The agent starts the child with `donna -p llm run`. The request can name the child or describe the task.

Example with an explicit child workflow:

```markdown
1. Run the workflow `@/workflows/prepare-release-notes.donna.md`.
2. Complete that child workflow.
3. Return to this action request.
4. If release notes are ready, `{{ donna.lib.goto("verify_release") }}`.
5. If they are blocked, `{{ donna.lib.goto("handle_release_notes_blocker") }}`.
```

Example with task-based child workflow selection:

```markdown
1. Choose the best workflow for preparing release notes.
2. Run that workflow and complete it.
3. Return to this action request.
4. If release notes are ready, `{{ donna.lib.goto("verify_release") }}`.
5. If they are blocked, `{{ donna.lib.goto("handle_release_notes_blocker") }}`.
```

## Directives And Rendering

Donna renders workflow Markdown with Jinja directives.

Directives have two author-facing uses:

- Structural directives define workflow structure that is not convenient to express with static config alone.
- Informational directives insert meaningful runtime information into text shown to the agent.

Donna uses `view` mode for previews, where runtime values such as task variables appear as placeholders. During workflow execution it uses `execute` mode with the current task and work unit. `analysis` mode exposes directive markers for transition discovery and validation.

Workflow authors may use regular Jinja2 constructs such as variables, conditionals, loops, and macros to produce complex agent-facing text.

Use view rendering when debugging what an agent will see:

```bash
donna -p llm render @/workflows/example.donna.md --mode view
```

Do not use templates that add or remove headings, config blocks, or operation ids depending on render context. Workflow structure should stay stable after rendering.

### Reusable Templates

For a simple include, prefer the file's canonical `@/` path from the project root. This works with an empty `template_dirs` list.

```jinja
{% include "@/templates/shared/review/checklist.md" %}
```

To let a project override the fragment, set `template_dirs` in `donna.toml` and use a name relative to those directories, such as `review/checklist.md`.

You can create template libraries of reusable workflow components, including operations, sections, and command snippets.

Run `donna -p llm skill templates` for lookup rules, macro imports, and worked examples of template overrides.

### `goto`

`{{ donna.lib.goto("next_operation") }}` declares an allowed transition from a `request_action` operation to another operation in the same workflow.

Use `goto` only in `request_action` instructions. Both previews and execution show the local id in place, so you can use it in a sentence or a table.
The human and LLM protocols put the commands in a separate block after the instructions.

Example:

```markdown
1. If the check passed, `{{ donna.lib.goto("finish") }}`.
2. If the check failed, `{{ donna.lib.goto("fix_issue") }}`.
```

The argument is a local section id, not a full artifact section id.

### `task_variable`

`{{ donna.lib.task_variable("name") }}` inserts a local value for the current visit or a workflow value.

Use it to show the agent a script's output passed through `inputs_from` or saved through `outputs_to`.

Use `quote("md_fence", "text")` to keep the output in one code block even if it contains backticks.

```jinja
{{ donna.lib.task_variable("test_stdout") | quote("md_fence", "text") }}
```

Run `donna -p llm skill templates` for all filter formats and examples of chaining filters.

Pass a single string with the variable name.
For direct references in an operation body, `donna validate` and `donna run` check that the workflow (H1) or that operation (H2) declares the name.
In `run_script`, this includes the `donna script` block and references passed through Donna filters such as `quote("shell")`.
A local declaration in another operation is outside this scope.
The variable can still be unassigned during validation. Reading it does not require listing it in `contract.inputs`.

Donna checks for values when it reaches the operation. An empty string and zero both count as values.
If a direct reference has no value, Donna stops before executing the operation and keeps the visit queued for [retry](#retrying-a-failed-operation).
For example, if a `request_action` operation reads an unassigned `test_stdout`, Donna creates no action request until the retry succeeds.
If the reference is in a `donna script` block, the script cannot start until the variable has a value.

For a local input, use the key from `inputs_from`, such as `output` in the `fix_tests` example.
For a workflow variable declared in H1, the directive above reads the value saved by this setting.

```toml
outputs_to = { stdout = "test_stdout" }
```

### `path`

`{{ donna.lib.path("<path>") }}` renders a normalized project-root-anchored path.

Use it when workflow instructions reference project files. The path argument may be root-anchored, absolute, or relative to the workflow file that contains the directive.

Assume the project root is `/project` and the current workflow file is `@/workflows/rfc/design.donna.md`.

- `{{ donna.lib.path("specs/design.md") }}` renders `@/workflows/rfc/specs/design.md`.
- `{{ donna.lib.path("../shared.md") }}` renders `@/workflows/shared.md`.
- `{{ donna.lib.path("@/README.md") }}` renders `@/README.md`.
- `{{ donna.lib.path("/project/specs/behavior/file_paths.md") }}` renders `@/specs/behavior/file_paths.md`.
- `{{ donna.lib.path("specs/design.md", mode="absolute") }}` renders `/project/workflows/rfc/specs/design.md`.

The default mode is `project`, which renders root-anchored paths. Use `mode="absolute"` only when the receiving tool needs a filesystem path.

### `include`

Use `{{ donna.lib.include("@/instructions/review.md") }}` to insert an existing UTF-8 file. It uses the same project path rules as `path`. Relative paths start in the calling workflow's directory. The file can be anywhere in the project allowed by those rules, independent of `template_dirs`.

View and execute insert the file text directly. Jinja expressions in the file stay literal, and Donna parses the resulting Markdown when loading the workflow.

Use Jinja's `{% include %}` tag for fragments that define workflow sections, so the same sections appear in every render mode.

## Creating Workflows

Start with the workflow's control-flow shape, then fill operation instructions.

Recommended process:

1. Name the workflow by its outcome, not by a generic process label.
2. Write the H1 summary that `donna list` should show.
3. Add one operation per meaningful state or decision point.
4. Prefer `run_script` for deterministic checks and `request_action` for agent judgment.
5. Add a `finish` operation(s) with clear reporting instructions.
6. Validate the workflow.

Good operation titles stand alone:

- `Run Unit Tests`
- `Fix Formatter Output`
- `Review Deliverables`
- `Check Migration File`

Avoid titles that only make sense by order:

- `Step 1`
- `Part Two`
- `Continue`
- `Do It`

Keep request actions specific. Each request should have enough context for the agent to act and enough transition choices to continue correctly.

Split large request actions when they mix unrelated work. A good split is usually:

- research or inspect;
- implement one bounded change;
- verify the changed behavior;
- decide where to go next.

Remember, you can add references to project-specific specifications in the action request text — no need to repeat all documentation there. Keep action requests short and concise.

## Workflow Design Patterns

Linear workflow:

```text
start -> do_work -> verify -> finish
```

Retry loop:

```text
run_check -> fix_check -> run_check
run_check -> finish
```

Review gate:

```text
implement -> review
review -> implement
review -> finish
```

Decision tree:

```text
classify_request -> simple_path
classify_request -> complex_path
classify_request -> ask_for_clarification
simple_path -> finish
complex_path -> plan_work
ask_for_clarification -> classify_request
```

Classification tree:

```text
check_outlook -> class_play_tennis
check_outlook -> check_humidity
check_outlook -> check_wind
check_humidity -> class_stay_home
check_humidity -> class_play_tennis
check_wind -> class_stay_home
check_wind -> class_play_tennis
class_play_tennis -> finish
class_stay_home -> finish
```

Script with manual repair:

```text
run_script success -> next_step
run_script failure -> fix_failure
fix_failure -> run_script
```

Use loops deliberately. The operation that loops back should say what changed and why rerunning the earlier operation is necessary.

## Debugging Workflows

If a workflow is not listed:

1. Check that the file ends with `.donna.md`.
2. Check that it is under one of `workflow_dirs`.
3. Check that the workflow directory exists.
4. Run `donna -p llm list` from the intended Donna project root or pass `--config /path/to/project/donna.toml`.

If validation says a start operation is missing:

1. Check `start_operation_id` in the H1 config.
2. Check the target H2 `id`.
3. If no explicit start is set, check that the workflow has at least one H2 section.

If validation says an operation has no outgoing transitions:

1. For `request_action`, add `{{ donna.lib.goto("next") }}` in the request body.
2. For `run_script`, set `goto_on_success` and `goto_on_failure`.
3. For `output` or `run_workflow`, set `next_operation_id`.
4. For terminal operations, use `kind = "donna.lib.finish"`.

If an action request cannot transition to the chosen operation:

1. Use one of the next operation ids shown in the action request.
2. Check that the `goto` target is local to the same workflow artifact.
3. Re-render in `analysis` mode to confirm Donna detected the transition.

If a script failure output is missing from a later request action:

1. Check which stream the script wrote to and which route its exit code selected.
2. For `inputs_from`, use the destination input name in `task_variable`. For `outputs_to`, use the workflow variable name.
3. Check that the operation reading the variable runs after the script operation.

## Workflow Checklist

Before considering a workflow ready:

1. The file is under a configured workflow directory and ends with `.donna.md`.
2. The H1 summary explains the workflow outcome.
3. Every operation H2 has a stable `id` and explicit `kind`.
4. The start operation is intentional.
5. Every non-final reachable operation has an outgoing transition.
6. Every final operation is `donna.lib.finish` or has `fsm_mode = "final"` with no transitions.
7. Every `request_action` gives the agent clear completion choices.
8. Every `run_script` has success and failure routing.
9. Script output needed by the agent reaches the correct operation through an input binding or a workflow variable.
10. `donna -p llm validate <workflow-id>` succeeds.
11. `donna -p llm render <workflow-id> --mode view` is readable by an agent.
