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

Use one H1 section to define the workflow's properties.
The heading gives the workflow its title. The body can include a summary and a configuration block.
Use H2 sections for operations, notes and [hints for the agent](#action-request-hints).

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
type = "string"
```

This workflow checks the current time, asks the agent whether it is tea time, and branches on the answer.

## Get Current Time

```toml donna
id = "get_current_time"
kind = "donna.lib.run_script"
capture.current_time = "stdout"
on_success = "ask_about_tea()"
on_failure = "finish()"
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

Each section may have at most one config block. Mark it with `toml donna`.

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

Put top-level fields such as `id` and `start` before the first TOML table heading.

Common fields:

- `id` is required for every operation and hint. The H1 defaults to `primary`. Text sections can omit `id`.
- `kind` gives the Python import path of the section kind. The H1 defaults to `donna.lib.workflow` and H2 sections default to `donna.lib.text`.
- `fsm_mode` — Optional operation mode. Possible values are `start`, `normal`, and `final`. The default is `normal`. For `kind = "donna.lib.finish"`, the default and only allowed value is `final`.

Each id must be unique within the file.
Section ids and variable names are case-sensitive. Start with an ASCII letter or `_`, then use ASCII letters, digits, `_`, `-` or `.`.
Use lowercase snake case for readability.

```toml
id = "review_changes"
```

Choose the first operation with `start` in H1. `fsm_mode = "start"` is metadata.

## Diagram Settings

Unless the developer explicitly requests customization, omit `[diagram]` when creating workflows and leave existing diagram settings untouched when editing workflows.
When the developer requests customization, change only the requested settings.

Donna uses headings for titles and validated transitions for routes.
The operation kind and `fsm_mode` determine the default shape. Every `request_action` defaults to a rounded rectangle, regardless of how many choices it offers.
Donna shows script outcomes separately and draws one edge per distinct `goto` destination in order of first use.
Diagram settings affect presentation only. The session diagram uses only title overrides.

An optional `[diagram]` table belongs inside the existing `toml donna` block of a workflow, operation or hint.
Text sections must omit `[diagram]`, even when the table is empty.

- `label` replaces the workflow, operation or hint title.
- `note` adds an annotation linked by a dotted line.
- `shape` overrides an operation's shape using a [Mermaid shape name or alias](https://mermaid.js.org/syntax/flowchart.html#shape-reference), such as `"hex"`.
- `[diagram.choices]` labels existing `request_action` edges by local destination id. Quote ids containing dots.

Use a nonempty string for `label`, `note` and each value in `[diagram.choices]`.

For example, if the developer asks for Yes and No on the [tea workflow](#minimal-workflow) branches, the only addition to `ask_about_tea` is this table.

```toml
[diagram.choices]
turn_on_kettle = "Yes"
finish = "No"
```

See `donna -p llm skill usage` for diagram commands and display options.

## Workflow Section

Only the H1 section can use `donna.lib.workflow`. It describes the whole workflow and optionally chooses the first operation.
In `summarize.donna.md`, put this block under `# Summarize`.

````markdown
```toml donna
id = "primary"
kind = "donna.lib.workflow"
start = "review(text=draft)"

[vars.draft]
type = "string"
description = "Text to summarize."

[vars.limit]
type = "integer"
default = 50
description = "Maximum words in the summary."

[vars.summary]
type = "string"
description = "The agent's summary."

[contract]
inputs = ["draft", "limit"]
outputs = ["summary"]
```
````

Fields:

- `id`: optional, defaults to `primary`.
- `kind`: optional, defaults to `donna.lib.workflow`.
- `start` calls an H2 operation. Omit it to call the first H2 without arguments.
- `hints` lists the IDs of [hints](#action-request-hints) to show with every `donna.lib.request_action` in this workflow.
- `vars` declares workflow variables.
- `contract` lists the inputs callers can supply and the outputs they receive.

Here, `review(text=draft)` copies the workflow's `draft` into the `text` input of `review`.

Write the H1 body as a concise summary. It is what `donna -p llm list` shows for the workflow.
Use `donna -p llm describe @/workflows/summarize.donna.md` to check what callers see.

### Variables and the Workflow Contract

Declare each variable in `[vars.NAME]` with a `type` and optional `default` and `description`.
Quote names containing dots, as in `[vars."a.b"]`.

- Use `string`, `integer`, `float` or `decimal` for text and numbers. Quote fractional decimal defaults to preserve precision, as in `default = "12.3400"`.
- For `date` and `datetime`, use values like `2026-12-17` and `2026-12-17T09:30`. Donna treats numbers as Unix timestamps in seconds.

Each contract list defaults to empty. List declared names once per list, in display order. A variable can be both an input and an output.
At startup, callers must supply inputs without defaults. Here, `draft` is required and `limit` defaults to 50.

```bash
donna -p llm run @/workflows/summarize.donna.md --var 'draft=The tests passed.'
```

Donna sets workflow defaults once. Workflow values persist across operations.
Any workflow value the first call needs must come from an input or a default.

## Operation Sections

Each operation is an H2 section with a config block. The H2 title becomes the operation title. The body becomes the operation instructions, output text, or script host depending on `kind`.

Standard operation kinds are:

- `donna.lib.request_action`: stop and ask the agent to do work.
- `donna.lib.run_script`: run a deterministic shell script from the project root.
- `donna.lib.run_workflow` calls a child workflow and waits for it to finish.
- `donna.lib.output`: add information to the command output, then continue automatically.
- `donna.lib.finish`: add final information to the command output and finish the workflow task.

Use `donna.lib.text` for notes. A text section cannot be the first operation or a transition target.

### Local Variables and Operation Inputs

Declare local variables in the operation's H2 using the same `[vars.NAME]` syntax.
Local values start fresh on each visit. Different operations can reuse a local name, but it must differ from every workflow variable name.

List the workflow and local variables callers can set in the operation's `contract.inputs`. Only the workflow can declare `outputs`.
Omitted workflow inputs keep their current values. Omitted local inputs use their defaults. Supply any input that would otherwise have no value.

Here is the first operation in `summarize.donna.md`.

````markdown
## Review

```toml donna
id = "review"
kind = "donna.lib.request_action"

[vars.text]
type = "string"

[contract]
inputs = ["text"]
```

Summarize the following draft in at most {{ donna.lib.task_variable("limit") }} words.

{{ donna.lib.task_variable("text") | quote("md_fence", "text") }}

Send the summary to `{{ donna.lib.goto("finish") }}`.
````

### Automatic Calls and Captures

Write automatic calls as quoted strings with parentheses, even without arguments, as in `next = "finish()"`.
Use `input=source` for each argument. The destination must declare the input, and the source must be a variable with a value of the same type.
Each input can appear once per call.

Use `capture` to save a script stream or child output before the next call.
Donna applies all captures together, then reads all arguments before assigning the destination's inputs.

### `request_action`

Use `donna.lib.request_action` when the next step needs agent judgment, file edits, research, tool use, or communication with the developer.

````markdown
```toml donna
id = "review_changes"
kind = "donna.lib.request_action"
```
````

Donna emits the section body as an action request and waits. The agent must complete the request by choosing one of the transitions declared in the action request body.

Use `goto` with a local operation id.

```markdown
1. Review the changes.
2. If fixes are needed, `{{ donna.lib.goto("fix_changes") }}`.
3. If no fixes are needed, `{{ donna.lib.goto("finish") }}`.
```

Each `goto` declares an allowed transition from the current request action to the target operation.

Rules:

- Every `request_action` needs at least one transition in its body.
- `request_action` cannot use `fsm_mode = "final"`.
- The next operation passed to `complete-action-request` must be one of the declared destinations.
- Use explicit result-based choices in the text so the agent knows which transition to select.

To collect a value from the agent, declare it as an input of the destination.
For example, the final operation in `summarize.donna.md` accepts the workflow variable `summary`.

````markdown
## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"

[contract]
inputs = ["summary"]
```

Summary ready.
````

Donna includes `--var 'summary=<string>'` in the completion command. See `donna -p llm skill usage` for how to fill it in.

### Action request hints

A hint is a separate block of guidance that Donna shows before an action request.
In the [tea workflow](#minimal-workflow), the same kitchen hours apply to `ask_about_tea` and `turn_on_kettle`.
Define the rule once at the end of the workflow.

````markdown
## Kitchen hours

```toml donna
id = "hours"
kind = "donna.lib.hint"
```

Use the kettle only between 08:00 and 18:00.
````

Choose which requests show the hint.

- **All requests** — Add `hints = ["hours"]` to the H1 config before `[vars.current_time]`.
- **Selected requests** — Add `hints = ["hours"]` to each `donna.lib.request_action` that needs it.

Both lists default to `[]`. Use each ID once per list.
Donna combines the workflow and operation lists and shows each hint once, in H2 order.
Child workflows use their own hints. Custom operations decide which hints to show.

Keep instructions specific to one request in its body, including text from `donna.lib.include`.
Use a hint even for one request if the text should stay current. When you run `donna -p llm details`, Donna shows the original request body and renders the hints again.

A hint can read workflow variables that have a value when Donna displays the request.
Keep operation-local variables and directives that declare transitions, such as `goto`, in the request body.
A hint cannot be a transition target. If the first H2 is a hint, set `start` to an operation.

### `run_script`

Use `donna.lib.run_script` for deterministic checks or commands that Donna can run without agent judgment.

Pass workflow or local values to the script with `arguments` and `env`.
For example, a script can use the draft and word limit from [Workflow Section](#workflow-section).

```toml
arguments = ["$draft", "--words", "$limit"]
env = { WORD_LIMIT = "limit" }
```

Donna passes each item in `arguments` as one argument, even if it contains spaces.
An item starting with `$` must name a variable, as in `$draft`. Donna passes other strings literally.
In `env`, use the variable name without `$`.

With the default limit, `"$1"` holds the draft, `"$2"` is `--words` and both `"$3"` and `"$WORD_LIMIT"` are `50`.
The script inherits the rest of the environment.

#### Script Outputs and Transitions

Reserve `stdout` and `stderr` for script output in the workflow and script declarations.
To save a stream on every exit, capture it in a workflow string, as in `capture.log = "stdout"`.
In this example, only `fix_tests` receives `stderr`.

````markdown
# Check the project

## Run Tests

```toml donna
id = "run_tests"
kind = "donna.lib.run_script"
on_success = "finish()"
on_failure = "fix_tests(output=stderr)"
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
type = "string"

[contract]
inputs = ["output"]
```

{{ donna.lib.task_variable("output") | quote("md_fence", "text") }}

Fix the failure, then `{{ donna.lib.goto("run_tests") }}`.

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
```

Tests passed.
````

Both `on_success` (exit code `0`) and `on_failure` (other exit codes) are required.
Use `on_exit.CODE` to override `on_failure` for a specific nonzero code.
For example, a timeout (60 seconds by default) uses code `124`. This override passes the error output to `handle_timeout`.

```toml
on_exit.124 = "handle_timeout(reason=stderr)"
```

Execution behavior:

- Donna ignores whitespace before the shebang and writes the rest of the script unchanged to a temporary executable file.
- The script runs from the Donna project root.
- Stdin is closed.
- Streams used by the selected call or a capture must be UTF-8. Donna preserves whitespace and empty strings.
- Donna queues the selected next operation automatically.

If Donna cannot decode a stream or read an argument after the script runs, it saves no captures or inputs. [Retrying](#retrying-a-failed-operation) runs the script again, so check for side effects first.

### `run_workflow`

Use `child` to call a workflow and `next` to resume the parent. Give the child's path relative to the parent file or from `@/`.
Use `donna -p llm describe` to check the child's inputs and outputs.

For example, a parent with a string variable `report` can ask the child to summarize it and pass the result to `show_context`.

```toml
id = "summarize"
kind = "donna.lib.run_workflow"
child = "./summarize.donna.md(draft=report)"
next = "show_context(summary=child:summary)"
```

Supply every required child input. Here the child uses its default word limit.
Only `next` can read `child:NAME` directly. To keep the result, use the bare output name in `capture`.

```toml
capture.report = "summary"
next = "show_context(summary=report)"
```

This replaces `report` before calling `show_context`. A child capture can also target a local variable of the calling operation.

### `output`

Use `donna.lib.output` when Donna should add information to the command output and then continue automatically.

````markdown
```toml donna
id = "show_context"
kind = "donna.lib.output"
next = "next_step()"
```
````

Every `output` needs a `next` call. It can pass workflow or local values.

To display the child result from the previous example, add this input to the `show_context` configuration.

```toml
[vars.summary]
type = "string"

[contract]
inputs = ["summary"]
```

Put `{{ donna.lib.task_variable("summary") | quote("md_fence", "text") }}` on its own line in the section body.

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

Every `finish` must have a correctly typed value for each workflow output, even if a parent ignores it.
To collect an output from the agent at this step, include it in the operation's `contract.inputs` as in [`request_action`](#request_action).

For workflows started with `run`, Donna returns declared outputs in a `workflow_result` cell.
For automatic calls, Donna passes the selected outputs directly to the parent.

Use the finish body to tell the agent what to report:

```markdown
Workflow completed. Report the files changed, verification performed, and remaining risks.
```

## Transitions And Validation

Donna validates all operations, including unreachable ones.
Every non-final operation must lead to at least one H2 operation in the same workflow. Final operations have no transitions.

Each operation declares its destinations as follows.

- `request_action` uses transitions reported by directives in its body, such as `{{ donna.lib.goto("finish") }}`.
- `run_script` uses `on_success`, `on_failure` and any `on_exit.CODE` overrides.
- `output` and `run_workflow` use `next`.
- `finish`: no transitions.

Both `validate` and `run` check each call and its arguments, including recursive child calls.
The workflow depth limit applies when each child starts.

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

1. Donna validates the workflow and its inputs.
2. Donna sets the workflow values and queues the first operation.
3. Donna executes queued work units for the current task.
4. Deterministic operations can queue the next operation immediately.
5. `request_action` creates an action request and pauses.
6. The agent performs the work and submits the chosen destination and inputs with `complete-action-request`.
7. Donna checks the choice and queues the operation for the issuing workflow.
8. `finish` completes the task.

### Retrying a Failed Operation

When `status` shows `failed_operation_id`, `donna -p llm continue` retries that operation with its saved values.
Use `--var` to correct workflow or local variables. Donna does not repeat the incoming call.

For example, once `review(text=draft)` has copied the draft, change the local copy with `donna -p llm continue --var 'text=Revised draft'`.

## Workflow Stack And Child Workflows

Starting a child suspends the parent until the child finishes.

Use [`run_workflow`](#run_workflow) when the workflow can specify the child and the next operation.

Use `request_action` when the agent needs to choose a workflow or decide what to do with its result.

Ask the agent to start the child with `donna -p llm run` and complete the parent request after the child finishes.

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

Donna uses three render modes.

- `view` previews the workflow with placeholders for runtime values.
- `execute` supplies the current task and work unit while an operation runs. The standalone `render --mode execute` command supplies neither.
- `analysis` replaces directive output with markers so Donna can find transitions and variable references. A variable used only in a Jinja condition leaves no marker.

When Donna refreshes hints, it renders the whole workflow again in `execute` mode. It has the current task, but no operation is running.
If your template uses `current_work_unit`, guard that code with `{% if current_work_unit is defined %}`.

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

Use `goto` only in `request_action` instructions. Donna shows the destination id inline and lists completion commands below the instructions.

Example:

```markdown
1. If the check passed, `{{ donna.lib.goto("finish") }}`.
2. If the check failed, `{{ donna.lib.goto("fix_issue") }}`.
```

The argument is a local section id, not a full artifact section id.

### `task_variable`

`{{ donna.lib.task_variable("name") }}` inserts a workflow variable or a local variable from the current operation.

Donna checks direct references in operation text and scripts during validation. A variable must be declared, but only needs a value when the operation runs.

Use `quote("md_fence", "text")` to display script output safely even if it contains backticks.

```jinja
{{ donna.lib.task_variable("test_stdout") | quote("md_fence", "text") }}
```

See `donna -p llm skill templates` for more filters.

Here, `test_stdout` is a workflow string saved by the script.

```toml
capture.test_stdout = "stdout"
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
run_script on_success -> next_step
run_script on_failure -> fix_failure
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

1. Check `start` in the H1 config.
2. Check the target H2 `id`.
3. If no explicit start is set, check that the workflow has at least one H2 section.

If validation says an operation has no outgoing transitions:

1. For `request_action`, add `{{ donna.lib.goto("next") }}` in the request body.
2. For `run_script`, set `on_success` and `on_failure`.
3. For `output` or `run_workflow`, set `next`.
4. For terminal operations, use `kind = "donna.lib.finish"`.

If an action request cannot transition to the chosen operation:

1. Use one of the next operation ids shown in the action request.
2. Check that the `goto` target is local to the same workflow artifact.
3. Re-render in `analysis` mode to confirm Donna detected the transition.

If a script failure output is missing from a later request action:

1. Check the script's exit code and output stream.
2. Match the name in `task_variable` to the selected call's input or capture target.
3. Check that the operation reading the variable runs after the script operation.

## Workflow Checklist

Before considering a workflow ready:

1. The file is under a configured workflow directory and ends with `.donna.md`.
2. The H1 summary explains the workflow outcome.
3. Every operation and hint has a stable `id` and explicit `kind`.
4. The start operation is intentional.
5. Every non-final operation has an outgoing transition.
6. Every final operation is `donna.lib.finish` or has `fsm_mode = "final"` with no transitions.
7. Every `request_action` gives the agent clear completion choices.
8. Every `run_script` has `on_success` and `on_failure` calls.
9. Pass needed script output through an input or a captured workflow variable.
10. `donna -p llm validate <workflow-id>` succeeds.
11. `donna -p llm render <workflow-id> --mode view` is readable by an agent.
