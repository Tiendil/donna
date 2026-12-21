
![How Donna works](./docs/images/explanation.jpg)

# Donna

**A CLI tool that helps agents keep long-running work on a predefined path.**

Donna exists because agent work has a control-flow problem:

1. Most development work is repetitive on the meta level: "run this tool, do something with the output, run another tool" or "implement function A, implement tests for function A, implement function B, …".
2. Some parts of that work require advanced reasoning, others do not.
3. Agents are ~~almost~~ good at reasoning, but not so good at keeping the whole process in mind, remembering what they did, etc.
4. Therefore, we should separate the reasoning part from the control flow part — let agents focus on what they are good at, and keep the control flow to traditional automation tools.

**Donna runs predefined workflows as deterministic state machines, so the agent can focus on reasoning, code generation, and other agentic work.**

You define a workflow in a single readable Markdown file. The agent asks Donna to guide it through the workflow, and Donna keeps the session state, chooses the next operation, and tells the agent what to do or report next.

Workflows can start child workflows, be generated on the fly, or be modified while executing. For example, you can have a workflow that guides the agent through the planning process, and at the final step, the agent can generate a new workflow with a detailed plan to execute and run it immediately.

As a bonus, **Donna saves tokens** because the agent does not need to reason about control flow or how to execute particular CLI commands and other automation tools.

## Features

- **Pure CLI tool** — No API keys, hosted services, or separate agent instances required.
- **Deterministic control flow** — Donna follows explicit workflow transitions instead of relying on the agent's memory.
- **Agent-aware automation** — Scripted steps run automatically; agent work is requested when needed.
- **Nested workflows** — Workflows can start child workflows, generate new ones, or delegate workflow selection to the agent.
- **Readable workflow sources** — Each workflow is a single Markdown file with a clear structure.
- **Built-in help for agents** — Your agent can run `donna skill` to get detailed docs written for agents.
- **Local session state** — Workflow progress stays inspectable and resumable inside the project.
- **Progress journaling** — Live console messages keep agents informed during long operations; an optional command forwards them externally.

## Example

I use Donna to develop Donna itself — you can find real examples of workflows in the [./workflows](./workflows) folder of this repository. You can start with [./workflows/polish.donna.md](./workflows/polish.donna.md) that loops over fixing issues found by formatters, linters, type checkers and tests until the codebase is polished.

Below you'll find a simplified workflow that checks the current time, asks the agent whether it is time to drink tea, and branches according to the agent's answer.

Here is its schema:

```
[Get Current Time]
          |
          v
   [Ask About Tea]
          |
     +----+----+
     |         |
    yes        no
     |         |
     v         |
  [Turn On     |
   Kettle]     |
     |         |
     +----+----+
          |
          v
       [Finish]

```

Actual workflow code:

````markdown
# Is it time to drink tea?

```toml donna
[vars.current_time]
type = "string"
```

This workflow checks the current time, asks the agent whether it is tea time,
and branches on the answer.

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

The workflow is complete. You are a good butler.
````

<details>
  <summary>How it works</summary>

How to read workflow's source:

- The H1 section gives Donna the workflow title and summary that appear in `donna list`. It also declares `current_time` so one operation can save the time and another can read it.
- Each H2 section is an operation section. Donna runs operations in the order selected by the workflow state machine.
- `toml donna` blocks configure section id, type and behavior. Here, the operation types are `donna.lib.run_script`, `donna.lib.request_action`, and `donna.lib.finish`.
- `Get Current Time` runs the shell script from the project root. `capture.current_time = "stdout"` saves its standard output in `current_time` on every exit. Donna calls `ask_about_tea()` on success and `finish()` on failure.
- `Ask About Tea` is a `request_action` operation. The agent will see a request for action with the rendered current time, the question, and the two allowed transitions: `turn_on_kettle` or `finish`.
- `donna.lib.task_variable("current_time")` is rendered as the value captured from the script output.
- `donna.lib.goto(...)` shows the local operation id in the instructions. Donna groups the completion commands below them and fills in the request id.
- `Turn On Kettle` is another `request_action` operation. The agent will see the instruction to turn on the kettle and then complete the action request with the `finish` transition.
- `Finish` is a `finish` operation. The agent will see the final workflow message, and Donna will complete the workflow task.

Here is an excerpt of LLM output showing the session status and the `Ask About Tea` action request.
`<project>` stands for the project directory; generated ids vary between runs.

````markdown
--DONNA-CELL OuP2T9brQYmvESMHsbrDlw BEGIN--
kind=session_state_status
media_type=text/markdown
can_continue=False
pending_action_requests=1
queued_work_units=0
tasks=1

The session is AWAITING YOUR ACTION. You have pending action requests to address.

- If the developer asked you to start working on a new task, you MUST ask if you should start a new session
  or continue working on the current action requests.
- Otherwise, you MUST address the pending action requests before proceeding.
--DONNA-CELL OuP2T9brQYmvESMHsbrDlw END--

--DONNA-CELL fxh3PDZ1Qy-c3zvai_T5Qw BEGIN--
kind=action_request
media_type=text/markdown
action_request_id=AR-11-l

**This is an action request for the agent. You MUST follow the instructions below.**

The current time is:

```text
19:31

```

Is it time to drink tea?

1. If yes, `turn_on_kettle`.
1. If no, `finish`.

## Complete the action request

Execute exactly one command below.

```text
### turn_on_kettle

donna -p llm --config '<project>/donna.toml' complete-action-request AR-11-l @/workflows/examples/time_to_drink_tea.donna.md:turn_on_kettle

### finish

donna -p llm --config '<project>/donna.toml' complete-action-request AR-11-l @/workflows/examples/time_to_drink_tea.donna.md:finish
```
--DONNA-CELL fxh3PDZ1Qy-c3zvai_T5Qw END--

````

</details>

Since Donna is a CLI tool, you can run the workflow manually in the terminal.

```bash
uv tool install donna

# Example workflow is a part of Donna repository
# git clone git@github.com:Tiendil/donna.git
# cd donna

donna run @/workflows/examples/time_to_drink_tea.donna.md

# Follow Donna commands to finish the workflow.
```

## Installation

```bash
uv tool install donna

# or
# python -m pip install donna
```

Ask your agent to initialize Donna in the project:

```
1. Run `donna skill`
2. Initialize Donna in this project.
3. Add instructions on when and how to use Donna to the AGENTS.md file.
```

Or install Donna manually:

```bash
# from the root of your project
donna init
```

`donna init` will create a configuration file `donna.toml`, review it and edit if needed.

## Configuration

You can get detailed documentation by running `donna skill configuration` or asking your agent to do that.

A Donna project is configured by a TOML file named `donna.toml`. If `--config` is omitted, Donna searches upward from the current working directory until it finds `donna.toml`; the directory containing that file is the project root.

Minimal configuration:

```toml
version = 1
```

The starter configuration generated by `donna init` includes the default session directory and workflow discovery directories:

```toml
version = 1

session_dir = ".session/donna"

workflow_dirs = [
    "./workflows",
    "./.session/donna",
]
```

A coding agent can help create or adapt workflow files after the project layout and desired workflows are clear.

The session directory stores Donna runtime state. Workflow directories are scanned recursively for `.donna.md` files; missing workflow directories are ignored.

By default, Donna allows up to 32 unfinished workflows in a session, including suspended parents.
To change the limit, set `max_workflow_depth` to a positive integer at the top level of `donna.toml`. A limit of `1` disables nesting.

Detailed configuration behavior is specified in [./specs/behavior/config.md](./specs/behavior/config.md). Command behavior is specified in [./specs/behavior/cli.md](./specs/behavior/cli.md).

Project agent instructions can include a short Donna rule like this:

```markdown
Use Donna only when explicitly instructed by a developer, by project instructions, or by Donna itself.
Before using Donna in a session, read `donna -p llm skill usage`.
Use `donna -p llm ...` for agent-facing command output.
Use `donna -p llm list` to find workflows.
Before starting one, use `donna -p llm describe WORKFLOW` to check its inputs, declared outputs and run command.
```

## Quick Usage

**In most cases your agent should be capable of using Donna by itself without your intervention.**

You can get detailed documentation by running `donna skill usage` or asking your agent to do that.

Detailed CLI interface is described in [./specs/behavior/cli.md](./specs/behavior/cli.md).

Create a starter configuration:

```bash
donna init
```

List discovered workflow artifacts:

```bash
donna list
```

Before starting a workflow, inspect its inputs, declared outputs and run command.

```bash
donna describe @/workflows/polish.donna.md
```

`describe` leaves the session unchanged. In the printed command, replace typed placeholders with values.
Remove the brackets around optional arguments you supply. Omit an optional argument to use its default.

Validate all discovered workflows:

```bash
donna validate --all
```

Preview a workflow:

```bash
donna render --mode view @/workflows/examples/time_to_drink_tea.donna.md
```

`render` emits a protocol cell containing the rendered Markdown.

Start a fresh session, resetting any existing session state:

```bash
donna new-session
```

Workflows can use the current session; run `new-session` only when you intend to start fresh.

Start a workflow in the current session:

```bash
donna run @/workflows/polish.donna.md
```

For workflows that declare inputs, append `--var NAME=VALUE` for each input you supply. Inputs without defaults are required.

For workflows started with `donna run`, the command that finishes the workflow returns its declared outputs separately from the final message.
If an output is missing, supply it with `donna continue --var NAME=VALUE` to retry `finish` without repeating earlier operations in that workflow.

Inspect the current session:

```bash
donna status
```

Continue queued workflow execution:

```bash
donna continue
```

If an operation fails, `donna status` and `donna details` identify it when its workflow is active.
Use `donna continue` to retry with the saved values. Retrying a script can repeat its external effects.
On retry, you can set any variable declared by the workflow or the failed operation, even outside `contract.inputs`.
For example, `donna continue --var x=42` sets `x` before the retry. Donna checks each value against its declared type.

Complete an action request with the id and next operation printed by Donna:

```bash
donna complete-action-request AR-11-l @/workflows/examples/time_to_drink_tea.donna.md:finish
```

If the selected operation accepts inputs, replace the typed placeholders in its `--var` arguments.
Square brackets mark optional arguments. Remove the brackets to supply a value, or omit the whole argument to keep the current workflow value or use the local default.

Use `donna details` to see pending requests and their choices. Donna reads each workflow's current input declarations and keeps the original request text.
Completing a suspended workflow's request queues its next operation without advancing the active workflow.
Donna runs that operation automatically when its workflow resumes.

Read the built-in usage documentation:

```bash
donna skill usage
```

### Output protocols

Select the output protocol with the global `-p` option before the subcommand:

- `human` — Compact terminal text for people.
- `llm` — Framed cells for coding agents.
- `automation` — JSON Lines for programs.

For example:

```bash
donna -p llm status
```

Without `-p`, `skill` uses `llm` and other commands use `human`.

Ordinary results appear after successful command completion.
Journal messages appear as work happens, even without an external journal command; warnings appear last.
Expected failures discard pending results and exit nonzero.
All output cells, including errors, go to stdout; framework argument-parsing diagnostics may still use stderr.

## Workflow Files

**In most cases your agent should be capable of creating and managing workflows by itself without your intervention.**

You can get detailed documentation by running `donna skill workflows` or asking your agent to do that.

Donna workflow artifacts are Markdown files ending with `.donna.md`. Donna discovers them by recursively scanning the configured `workflow_dirs`.

A workflow file has one H1 section for the workflow and H2 sections for operations. Section config is written in fenced `toml donna` code blocks. Transitions are declared in operation config or request text, depending on the operation kind, and validated before execution.

Common built-in operation kinds:

- `donna.lib.request_action` pauses and asks the agent to perform work.
- `donna.lib.run_script` runs a script from the project root. Use `arguments` for command-line arguments and `env` for environment variables.
- `donna.lib.run_workflow` calls a child workflow, for example `child = "./child.donna.md(text=draft)"`.
- `donna.lib.output` prints information and continues.
- `donna.lib.finish` finishes the workflow task.

Write automatic transitions as quoted calls. Use `next = "finish()"` for a call without arguments or `on_failure = "fix(problem=stderr)"` to pass the script's error output to `fix` on failure.
Use `capture` to keep a script stream or child result in a workflow variable.

Workflow text can use directives such as `donna.lib.goto(...)` for transitions, `donna.lib.task_variable(...)` for workflow and local values, and `donna.lib.path(...)` for normalized project paths.
Before starting a workflow, Donna checks that the workflow or operation declares each variable referenced directly through `task_variable`.
This check covers operation text and the `donna script` block in `run_script`.
When Donna reaches that operation, it checks that each referenced variable has a value. If one is missing, use `donna continue --var NAME=VALUE` to retry the operation.

Jinja filters format values for the surrounding text. For example, `{{ donna.lib.task_variable("current_time") | quote("md_fence", "text") }}` puts the captured time in a Markdown code block.
Run `donna skill templates` for quoting, escaping, date formatting, document conversion and text encoding.

## Specifications

The documents in [`specs/`](./specs/) define Donna’s behavior and architecture.
See the [specification index in `AGENTS.md`](./AGENTS.md#specifications) for a brief description of each document.

## Development

Run mise on the host from the repository root. The development tasks use Docker Compose.

Build the development image on first use and after changing Docker configuration or dependencies.

```bash
mise run docker:build
```

Run the full test suite, select tests by path, or run a command in the development container.

```bash
mise run donna:test
mise run donna:test -- donna/cli/tests
mise run donna:run -- python --version
```

The `donna:cli` task runs this checkout with uv on the host so [workflows](./workflows) can invoke Docker. Install Taskwarrior on the host for the project journal configured in [donna.toml](./donna.toml).

```bash
mise run donna:cli -- --help
mise run donna:cli -- list
```

When a workflow prints a command starting with `donna`, replace that first word with `mise run donna:cli --` to keep using this checkout. If the local CLI fails, fix it before resuming the workflow.

### Shared harness

The [shared harness](https://github.com/Tiendil/harness) provides reusable agent instructions, specifications, skills, and Polish workflow fragments.
Ordinary development tasks do not require its checkout.

All `harness:*` tasks require the checkout. Prepare it from the repository root.

```bash
mise bootstrap repos apply
mise run harness:lock:check
```

The checkout lives in `.vendor/shared-harness` and uses the repository and reference configured in [`.harness/config.toml`](./.harness/config.toml).

For an approved update, run `mise run harness:load`, then `mise run harness:install`.

Run `mise run harness:generate` to regenerate [AGENTS.md](./AGENTS.md), [Codex configuration and roles](./.codex) from local copies.
After reviewing the update, run `mise run harness:lock:record` and then `mise run harness:lock:check`.
