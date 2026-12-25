
![How Donna works](https://raw.githubusercontent.com/Tiendil/donna/main/docs/images/explanation.svg)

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
- **Mermaid diagrams** — Preview the paths through a workflow or see what’s waiting in the current session.
- **Built-in help for agents** — Your agent can run `donna skill` to get detailed docs written for agents.
- **Local session state** — Workflow progress stays inspectable and resumable inside the project.
- **Progress journaling** — Live console messages keep agents informed during long operations; an optional command forwards them externally.

## Example

I use Donna to develop Donna itself — you can find real examples of workflows in the [./workflows](./workflows) folder of this repository. You can start with [./workflows/polish.donna.md](./workflows/polish.donna.md) that loops over fixing issues found by formatters, linters, type checkers and tests until the codebase is polished.

Below you'll find a simplified workflow that checks the current time, asks the agent whether it is time to drink tea, and branches according to the agent's answer.

From the repository root, preview [`time_to_drink_tea.donna.md`](./workflows/examples/time_to_drink_tea.donna.md) without running it.

```bash
donna diagram workflow @/workflows/examples/time_to_drink_tea.donna.md
```

The default `human` output is [Mermaid source](#mermaid-diagrams).
A blue border marks the start and an orange border marks the finish.
In this flowchart, the rectangle marks a script that Donna runs automatically. The inverted trapezoids mark steps where Donna waits for the agent.

**Get Current Time** saves the script’s standard output in `current_time`. Both arrows show this as *stdout → current_time*.

- **Success** — At **Ask About Tea**, the agent chooses **Turn On Kettle** for “yes” or **Finish** for “no”.
- **Failure** — Donna skips the question and goes straight to **Finish**.

```mermaid
---
config:
  flowchart:
    wrappingWidth: 400
---
flowchart TB
    w_0(["Is it time to drink tea?"])
    w_1["Get Current Time"]
    w_2[\"Ask About Tea"/]
    w_3[\"Turn On Kettle"/]
    w_4(["Finish"])
    w_0 --> w_1
    w_1 -->|"`Success
*stdout → current_time*`"| w_2
    w_1 -->|"`Failure
*stdout → current_time*`"| w_4
    w_2 --> w_3
    w_2 --> w_4
    w_3 --> w_4
    classDef start stroke:#1F81DE,stroke-width:3px
    class w_0 start
    classDef finish stroke:#C56A00,stroke-width:3px
    class w_4 finish
```

<details>
  <summary>How it works</summary>

### Workflow source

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

### How to read the workflow

- The H1 section is the workflow section. It gives Donna the workflow title and summary that appear in `donna list`. Here we also declare `current_time` as a string.
- Each H2 section is an operation section. Donna runs operations in the order selected by the workflow state machine.
- `toml donna` blocks configure section id, type and behavior. Here, the operation types are `donna.lib.run_script`, `donna.lib.request_action`, and `donna.lib.finish`.
- `Get Current Time` is a `run_script` operation. Donna runs the shell script from the project root and saves its standard output (`stdout`) in `current_time`. It calls `ask_about_tea()` on success or `finish()` on failure. The agent doesn't need to do anything here.
- `Ask About Tea` is a `request_action` operation. The agent will see a request for action with the rendered current time, the question, and the two allowed transitions: `turn_on_kettle` or `finish`.
- `donna.lib.task_variable("current_time")` is rendered as the value captured from the script output.
- `donna.lib.goto(...)` renders the operation id. The agent completes the action request by running the matching command below the instructions.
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
version = 2
```

The starter configuration generated by `donna init` includes the default session directory and workflow discovery directories:

```toml
version = 2

session_dir = ".session/donna"

workflow_dirs = [
    "./workflows",
    "./.session/donna",
]
```

A coding agent can help create or adapt workflow files after the project layout and desired workflows are clear.

The session directory stores Donna runtime state. Workflow directories are scanned recursively for `.donna.md` files; missing workflow directories are ignored.

Detailed configuration behavior is specified in [./specs/behavior/config.md](./specs/behavior/config.md). Command behavior is specified in [./specs/behavior/cli.md](./specs/behavior/cli.md).

Project agent instructions can include a short Donna rule like this:

```markdown
Use Donna only when explicitly instructed by a developer, by project instructions, or by Donna itself.
Before using Donna in a session, read `donna -p llm skill usage`.
Use `donna -p llm ...` for agent-facing command output.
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

See what inputs a workflow takes, what it returns and how to run it.

```bash
donna describe @/workflows/polish.donna.md
```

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

Add `--var NAME=VALUE` to `donna run` for each input you want to pass. When the workflow finishes, Donna returns its declared outputs.

Inspect the current session:

```bash
donna status
```

Continue queued workflow execution:

```bash
donna continue
```

If `donna status` shows `failed_operation_id`, `donna continue` retries that operation with its saved values. You can correct a value with `donna continue --var NAME=VALUE`.
Before retrying a script, check what it already did. Donna will run it again.

Complete an action request with the id and next operation printed by Donna:

```bash
donna complete-action-request AR-11-l @/workflows/examples/time_to_drink_tea.donna.md:finish
```

You can see all pending action requests with `donna details`. Choose the command that matches your answer and fill in any required inputs.

Read the built-in usage documentation:

```bash
donna skill usage
```

### Mermaid diagrams

Preview [`time_to_drink_tea.donna.md`](#example) or inspect the current session.
Neither command runs a workflow or changes the session.

```bash
donna diagram workflow @/workflows/examples/time_to_drink_tea.donna.md -o tea.mmd
donna diagram session
```

- `diagram workflow` shows possible paths, including loops. Add `--depth 1` to [expand direct child workflows](./specs/behavior/diagrams.md#nested-workflows).
- `diagram session` shows active and suspended workflows, pending requests and queued steps.

Both commands print Mermaid source by default. `-o tea.mmd` writes it to a file, replacing any previous contents.

Operation IDs are hidden by default. `--ids` adds them and shows file paths for child workflows in a preview or for each run in a session.

Use `--direction LR` for a left-to-right flowchart or `--syntax agentflow` for [Agentflow](https://mermaid.js.org/syntax/agentflow.html#declaring-a-diagram) (Mermaid 12.3 or later).

Donna generates source without a Mermaid installation. To render an image, use [Mermaid CLI](https://github.com/mermaid-js/mermaid-cli).

```bash
mmdc -i tea.mmd -o tea.svg
mmdc -i tea.mmd -o tea.png
```

With Node.js 20 or later, pipe Donna’s output to [Mermaid 13](https://mermaid.js.org/config/mermaidCLI) for a terminal preview.
In this preview, both scripts and action requests appear as rectangles.

```bash
donna diagram workflow @/workflows/examples/time_to_drink_tea.donna.md \
  | npx mermaid@13 render --format ascii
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

Give every operation and hint a unique `id` within the file. Donna uses headings as diagram labels unless you [override them in `[diagram]`](./specs/behavior/diagrams.md#section-overrides).

Common built-in operation kinds:

- `donna.lib.request_action` pauses and asks the agent to perform work.
- `donna.lib.run_script` runs a deterministic shell script from the project root.
- `donna.lib.run_workflow` calls a child workflow and waits for its results.
- `donna.lib.output` prints information and continues.
- `donna.lib.finish` finishes the workflow task.

One operation can pass values to the next. For example, `on_failure = "fix(problem=stderr)"` tells Donna to call `fix` if the script returns a nonzero exit code. The `problem` input gets the script's error output.

Workflow text can use directives such as `donna.lib.goto(...)` for transitions the agent can choose, `donna.lib.task_variable(...)` for workflow and local variables (including captured script output), and `donna.lib.path(...)` for normalized project paths.
See `donna skill templates` for Jinja filters and reusable templates.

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
