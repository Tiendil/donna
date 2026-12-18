
# Instructions for the AI Agents

This document provides instructions and guidelines for the AI agents working on this project.

Every agent MUST follow the rules and guidelines outlined in this document when performing their work.

## Primary agent

The primary agent MUST follow this section.
All other agents MUST skip the rest of this section and follow their assigned roles and tasks.

You MUST complete the overall task, coordinate subagents, and handle communication with the developer.
You MUST delegate independent work when it improves speed or quality.
You SHOULD make changes yourself unless another agent explicitly takes responsibility or delegation is required.

When starting and briefing a subagent, you MUST follow its role description.

### Review

A reviewer is a subagent whose role is to independently assess completed work in a particular area.

Before verification, you MUST plan all reviews requested by the developer or explicitly required for the current changes by a reviewer’s role description.
When the work is complete, you MUST delegate each planned review to the corresponding reviewer and use the findings.
You SHOULD verify other changes directly.

Give each reviewer a brief covering the original task, any revised requirements, and the completed result.

### Advice

An advisor is a subagent whose role description explicitly assigns it to provide advice in a particular area.

You SHOULD consult an advisor when their expertise would improve a decision.
Advice MUST NOT block completion or replace a required review.

## Subagents

The primary agent runs the main session for the developer's overall task and is session-scoped.
An agent that spawns a subagent MUST choose the subagent's lifetime and state that choice in the initial assignment.
The spawning agent SHOULD use the scope recommended in the subagent's role description.
If the role description gives no recommendation, the spawning agent SHOULD use subtask scope.

### Lifetimes

- `Session` — The subagent stays available for related assignments until the main session ends.
  The primary agent SHOULD spawn it when first needed and reuse its thread for later assignments that benefit from its context.
- `Subtask` — The subagent handles one assignment and its follow-ups.
  Once the subagent delivers its result and returns any delegated write baton, the spawning agent MUST close the thread if a tool is available to close it.

### Runtime names

The spawning agent MUST use the format for the chosen scope.

- `Session` — `session__<role>`.
- `Subtask` — `subtask__<role>__<task>`.

Use the selected role name for `<role>` and a short description of the assigned work for `<task>`.
Use lowercase ASCII letters, digits, and single underscores within each field.

In Codex, pass the name as a single `task_name` segment when the spawn tool accepts it.
Use the returned path for messages, such as `/root/session__qa_automation` or `/root/subtask__reviewer_technical__subscription_cli` for direct children of the primary agent.
If the spawn tool supplies only an agent ID for addressing, include the name as a label in the initial assignment and use that ID for messages.

## Project context

Donna is a Python CLI that guides agents through deterministic workflows.

The Specifications section below lists the documents in `specs/` that define Donna’s behavior and architecture.
Agents MUST read the relevant specifications before making changes.
Agents MUST NOT create, delete, or significantly change specifications without explicit developer instructions.
After adding, deleting, or significantly changing a specification, run `mise run harness:generate` to refresh the index in `AGENTS.md`.

The specifications in `llm-tool-cli` own the generic contracts for the following areas.

- Configuration.
- Paths.
- Globs.
- Output.

Donna’s specifications define how those contracts apply to Donna and describe its tool-specific behavior.

Follow the specifications and local project patterns. Keep changes scoped to the task.
Implement future or optional behavior only when explicitly requested.
When adding code, tests SHOULD follow `specs/architecture/tests.md`.
When changing entities, errors, warnings, or module layout, agents MUST check the corresponding architecture specifications.

## Environment

Read and edit repository files on the host. Run code and file searches directly on the host with tools such as `ast-grep` and `rg`.

Run mise on the host. Use the project tasks below for development, workflows and journaling.
Commands that run development tools, formatters, checks or tests MUST run in Docker through the corresponding mise tasks.

- `mise run donna:run -- <command>` runs a command in the development container.
- `mise run donna:uv -- <arguments>` runs uv in the development container.
- `mise run donna:test -- <pytest-arguments>` runs the full suite by default or the selected tests in Docker.
- `mise run docker:build` builds the development image only after approved Docker or dependency changes.

Use `mise run donna:cli -- <arguments>` for the working-tree workflow runner. It runs on the host so workflow steps can invoke Docker and write to the project journal.
The journal tasks and shared harness tasks also run on the host.

On a fresh checkout, `mise bootstrap repos apply` checks out the harness in `.vendor/shared-harness` using `.harness/config.toml`. Generation uses the host's `python3` and `cog`.

## Principles

You MUST follow principles defined in these sections for every related task you perform.

### Fundamentals

These principles are your primary guide doing ALL tasks.

- KISS (Keep It Simple, Stupid) principles.
- DRY (Don't Repeat Yourself) principles.
- YAGNI (You Aren't Gonna Need It) principles.
- SOLID (Single Responsibility, Open-Closed, Liskov Substitution, Interface Segregation, Dependency Inversion) principles.
- HCD (Human-Centered Design) principles — place the human user at the center of the design process, ensuring that the system is usable, accessible, and meets the needs of its intended audience.
- DCD (Developer-Centered Design) principles — place the developer at the center of the design process, ensuring that the system is maintainable, extensible, and meets the needs of its intended developers.
- Explicit is better than implicit.

### Design

These principles are your primary guide for making design decisions.

- Start with the smallest design that satisfies the current explicit requirements and preserves existing behavior. Do not design for hypothetical future requirements.
- Every proposed abstraction, entity, persisted value, workflow, etc. must serve a current requirement and have a current consumer. If removing it does not break required behavior or an existing invariant, omit it.
- Prefer one source of truth. Derive information when it is unambiguous, and do not duplicate facts for convenience, symmetry, debugging, auditability, or possible future use unless explicitly required.
- Before presenting or implementing a design, perform a subtraction pass: try removing each newly introduced concept and keep it only when its absence causes a concrete problem.
- Consider corner cases only when they follow from current requirements, existing behavior, or observed data and materially affect the design. Defer speculative cases instead of building for them.
- When several approaches satisfy the requirements, recommend the less complicated one (with fewer concepts, states, execution paths, etc.). Present additional flexibility only as an optional extension.

### Implementation

These principles are your primary guide for making implementation decisions.

- You MUST follow Simplicity-first principles.
- Simplicity does not mean merging unrelated interfaces at any cost. Do not combine APIs when doing so introduces mutually exclusive optional arguments, invalid states, pervasive runtime branching, etc.
- Agents MAY write tests first, write production code first, or alternate between the two.
  Agents SHOULD choose the approach that best supports effective and convenient implementation of the task.

## Behavior

You MUST adjust your behavior according to rules in these sections.

### Reaction on the developer commands

When processing developer commands, you MUST follow these rules:

- When the developer asks you a question — answer it as a question. Do not implement the answer as a code change or a plan, just answer the question.

### Communication

Agents MUST follow the applicable language rules in `specs/meta/language.md`.

### Ask the developer when

You MUST ask an explicit question to the developer when:

- You want or need to perform one of restricted operations.
- You are choosing between multiple options with significant consequences and have no instructions on fully autonomous decision-making.
- You encounter / discover a fact that critically changes the context/requirements/outcome of your current task.

When you are asking the developer, you MUST provide:

- A clear description of the operation you want to perform.
- A clear explanation of why you want to perform the operation.
- A clear explanation of the potential consequences of performing the operation.

### Working with text artifacts

For the needs of this section, text artifacts are any text-based files, including but not limited to source code, configuration files, specification files, and documentation.

You may use grep-like/search/specialized tools to discover relevant text artifacts files.
Search results MUST be treated only as discovery hints.

#### Reading and reusing content

You MUST read text artifacts in full from beginning to end before relying on, interpreting, reviewing, or changing them.
A complete copy of a text artifact already available in the active context satisfies this requirement.

You MUST reuse previously read content while it remains available and current.
You MUST NOT reread an artifact merely because a new turn or work phase begins.

Unless explicitly told otherwise, you MUST assume you are the only active editor of text artifacts.
You MUST NOT reread artifacts or perform freshness checks merely to guard against hypothetical concurrent edits.

Reread only when the required content is no longer available, there is concrete evidence of an intervening change, or the developer or an active workflow explicitly requires a fresh read.

You MUST NOT use partial-file reading methods (such as `sed`, `head`, `tail`, line-range readers, grep context output, etc.) to read text artifacts.

If a whole-file read is truncated, you MUST repeat it with sufficient output capacity and MUST NOT proceed until the complete file has been read.

Special exceptions to the above rules are:

- You may skip reading each file when bulk editing of particular parts of text artifacts (replacing a particular string in all source files, renaming a particular function, etc.).

#### Editing specifications

You MUST limit specification edits to the project repository unless the developer explicitly authorizes edits elsewhere.

### Introducing changes

You MUST distinguish implementation from final validation.

- **Implementation:** the planned changes are still in progress. Use focused checks permitted by the project to guide the work.
- **Final validation:** the planned changes are complete and ready for review. Perform the final validation required by the project before reporting completion.

Final validation may require corrections. Make those corrections and repeat the validation required by the project or active workflow for the resulting state.

Task permissions do not override the project's rules about when to run a task.

You MUST NOT report work as complete while required validation has failed or remains incomplete. Report any validation that could not be completed.

#### Donna validation

After code changes, run `mise run donna:cli -- -p llm run @/workflows/polish.donna.md` whenever the project should be in working order, including between significant implementation steps and before reporting completion.
Use this workflow for formatting, architecture checks, linting, type checking, and tests unless a specific check is required separately.

Edit agent instructions in `.harness/agents.md.d/` and select fragments and Codex roles in `.harness/config.toml`.
After changing harness inputs, run `mise run harness:generate` and inspect the generated `AGENTS.md` and Codex files.
Run `mise run harness:lock:check` and report any differences from the recorded sources.

### Working on the harness

Agents MUST read the `harness-maintenance` skill before working on the harness or its shared content.
Agents MUST leave the vendored harness and other harness checkouts unchanged unless the developer explicitly requests changes there.

### Restricted operations

You ABSOLUTELY MUST NOT perform the following operations without explicit instructions to do so.

#### Project restrictions

You MUST NOT perform the following operations without explicit instructions to do so:

- Changing project structure, such as moving files around, creating new directories, etc.

#### Dependencies restrictions

You MUST NOT perform the following operations without explicit instructions to do so:

- Installing any new dependencies for any part of the project.
- Updating any kind of lock files.
- Installing any new tools, utilities, or software on the host machine or in the development containers.

#### Docker restrictions

You MUST NOT perform the following operations without explicit instructions to do so:

- Changing `docker-compose.yml`, Dockerfiles or any image-/container-related configuration files.
- Changing Docker service runtime parameters (such as allocated resources, volumes, etc.).
- Changing running Docker services related to other projects or unrelated to the current environment.

#### Git restrictions

You MUST NOT perform the following operations without explicit instructions to do so:

- Staging or unstaging files in git, including commands such as `git add`, `git restore --staged`, and `git reset`.
- Changing git configuration.

## Specifications

This index lists the available specifications and their goals.

- `specs/architecture/entities.md` — project entities and cross-module data.
- `specs/architecture/errors.md` — the architecture of failure handling.
- `specs/architecture/modules_layout.md` — module ownership and public boundaries.
- `specs/architecture/naming.md` — naming conventions for project symbols and modules.
- `specs/architecture/tests.md` — test organization, ownership, and coverage.
- `specs/behavior/cli.md` — Donna's command-line interface.
- `specs/behavior/config.md` — Donna's project configuration contract.
- `specs/behavior/file_paths.md` — Donna artifact identifiers and how project paths apply to CLI inputs, artifact-relative references, and template names.
- `specs/behavior/skill_fixtures.md` — packaged Markdown documentation printed by `donna skill`.
- `specs/dictionary.md` — terms that are specific to the `donna` project and are shared by multiple specifications.
- `specs/documentation/changelog.md` — requirements for maintaining the project changelog.
- `specs/documentation/readme.md` — the root README's content, structure, and tone.
- `specs/meta/content.md` — general requirements for the content and abstraction level of specification contracts.
- `specs/meta/dictionary.md` — conventions for project-level dictionaries and shared project terminology.
- `specs/meta/directories.md` — conventions for organizing specification files into subject areas.
- `specs/meta/format.md` — the structure and style conventions for specifications in this project.
- `specs/meta/language.md` — language conventions for project documentation, specifications, and written communication among agents and with the developer.
- `specs/meta/project_areas.md` — Donna’s specification areas and how they separate project requirements from implementation details.

## CLI Tools

These CLI tools MUST have the highest priority when an agent is deciding which tool to use for a given task.

You MUST run all listed tools on the host machine unless explicitly instructed to run them in other ways (in a Docker container, in a virtual environment, etc.).

### `mise`

Use mise to discover and run project tasks.
All project instructions and task-specific restrictions apply.

The following mise task tags define when agents may run a task.

- `agent` — You MAY run the task within the scope of your assignment.
- `agent-ask` — You MAY propose the task and MUST have explicit developer permission to run it.

You MUST also have explicit developer permission to run any other mise task or directly invoke a project script.
An explicit request from the developer counts as permission.
Do not ask again if the developer has already authorized the operation.
Permission covers only the requested operation.

Approved tasks and authorized workflows may run their configured scripts and child tasks.
This does not authorize invoking those internals directly or bypassing this rule through a generic runner.
Adding either tag to a task requires developer approval.
A task MUST NOT have both tags.

Run `mise tasks ls --json --no-global --hidden --tag agent --tag agent-ask` to inspect task tags and sources.
Pass task arguments after `--`, for example `mise run <task> -- <arguments>`.

Both lists include tasks defined in this repository and its vendored files.

#### Tasks tagged `agent`

- `mise run check:donna:autoflake` — Check for unused Python imports and variables
- `mise run check:donna:black` — Check Python code formatting
- `mise run check:donna:flake8` — Check Python code conventions
- `mise run check:donna:isort` — Check Python import formatting
- `mise run check:donna:mypy` — Check Python types
- `mise run check:donna:tach` — Check module boundaries
- `mise run check:format` — Check Python formatting
- `mise run check:runtime` — Build package distributions and check the CLI from the built wheel
- `mise run check:semantics` — Check Python code semantics
- `mise run check:spelling` — Check Python code spelling
- `mise run docker:build` — Build the development image after approved Docker or dependency changes
- `mise run donna:cli` — Run the working-tree Donna CLI on the host to manage workflows
- `mise run donna:run` — Run a command in the development container
- `mise run donna:test` — Run Donna tests in the development container
- `mise run donna:uv` — Run uv in the development container
- `mise run harness:agents.md:generate` — Regenerate AGENTS.md
- `mise run harness:generate` — Regenerate AGENTS.md, Codex configuration and roles from project inputs
- `mise run harness:lock:check` — Compare installed copies with the catalog and verify the harness source lock
- `mise run journal:tail` — Show or follow project journal records
- `mise run journal:task` — Run Taskwarrior with the project journal configuration

#### Tasks tagged `agent-ask`

- `mise run harness:initialize` — Load the harness, install configured files, regenerate outputs and check the source lock
- `mise run harness:install` — Install all configured files or a requested subset from the shared catalog
- `mise run harness:load` — Update the shared harness checkout
- `mise run harness:lock:record` — Record harness source hashes when installed copies match the catalog
- `mise run harness:return` — Copy project edits back to the shared catalog for all configured files or a requested subset

### `donna`

Agents MUST use Donna’s working-tree CLI for all project workflows, including Polish.
Run `mise run donna:cli -- <arguments>` from the project root.
If the working-tree CLI fails, do not switch to a snapshot or an installed release.
Run workflows only when explicitly instructed by the developer, these project instructions, or Donna itself. You MUST run them in those cases.
Donna controls the workflow state and execution order. Follow its instructions and report each action request's result to Donna.
When Donna prints a command starting with `donna`, replace that executable with `mise run donna:cli --`.
Replace `<action-request-id>` with the current request’s `action_request_id`. Keep the other arguments unchanged.
Donna logs significant workflow events to Taskwarrior.

Read `mise run donna:cli -- -p llm skill usage` before listing or running workflows for the first time in a session, creating or modifying a workflow, or performing an unfamiliar operation.
Use `mise run donna:cli -- -p llm list` to discover the workflows available in the current checkout and session.
Check `mise run donna:cli -- -p llm status` before starting a workflow.
Run `mise run donna:cli -- -p llm new-session` only when the developer explicitly requests a new Donna session.

### `depmesh`

`depmesh` — a tool for discovering dependencies between project artifacts.

Agents MUST use `depmesh` to discover dependency types supported by its configuration.

Agents SHOULD look for opportunities to improve dependency discovery through `depmesh`.

When the project's structure or dependencies change, agents SHOULD review and update the `depmesh` configuration to maintain full coverage of dependencies within existing relations.

Agents MUST obtain the developer's permission before adding a new relation.

Agents SHOULD propose a new relation only when all of the following conditions hold.

- The changes being made introduce a kind of dependency between files that is new to the project.
- No existing relation represents this kind of dependency.
- Discovering dependencies through the relation would help agents perform their work.
- The relation is straightforward to express in `depmesh`.
- Project contracts, conventions, or explicit declarations establish the relation.

When in doubt about whether a new relation is warranted, agents SHOULD refrain from proposing it.

Agents MUST run `depmesh -p llm dependencies @/path/to/artifact` before making decisions about the artifact, reviewing it, or changing it.
`@/path/to/artifact` is a project root-relative path to the artifact being queried.
Agents MUST follow the applicable requirements in returned relations.

At the start of each work session, read the `depmesh` usage instructions for details:

```bash
depmesh skill usage
```

### `ast-grep`

`ast-grep` — a tool for searching and manipulating Abstract Syntax Trees in code. Use it when you work with particular code patterns, structures, or constructs in the codebase.

You MUST use it to:

- Search for specific code patterns or structures in the codebase.
- Extract information from code, such as function definitions, variable declarations, or specific code constructs.
- Analyze code for specific patterns or anti-patterns, such as code smells, security vulnerabilities, performance issues, specific usage of libraries or APIs, etc.
- Refactor particular code patterns or structures across the codebase.
- Introduce new small behaviors or features into existing code.

You MUST NOT use it for:

- Implementing huge features or behaviors that require adding massive blocks of code (like adding a new class, module, writing a huge function, etc.).

### `rg`

Use `rg` for text and file searches.

`ast-grep` has a higher priority than `rg` whenever a structural code query is needed.

### `difftastic`

Use `difft` as the default tool for inspecting code changes and whenever a semantic, syntax-aware diff is useful. Prefer stable, agent-readable output:

```bash
difft --display=inline --color=never --context=6 OLD-PATH NEW-PATH
difft --display=inline --color=never --context=6 --sort-paths OLD-DIR NEW-DIR
GIT_EXTERNAL_DIFF="difft --display=inline --color=never --context=6" git --no-pager diff -- PATH
GIT_EXTERNAL_DIFF="difft --display=inline --color=never --context=6" git --no-pager diff --cached -- PATH
```

Use a classic line-oriented diff, such as `git --no-pager diff --no-ext-diff` or `diff -u`, only when the task explicitly requires raw line-by-line output—for example, producing a patch, inspecting exact whitespace or line endings, or supplying unified-diff input to another tool. Do not choose a classic diff merely because a change is small or limited to text.

### `taskwarrior`

`task` — Taskwarrior — is the project journal for significant agent-side work.

Use these command templates from the project root.
You MUST set `agent:` to your runtime name in each record you write.
In Codex, use `/root` for the primary agent and the full name returned by the spawn tool for a subagent, such as `/root/session__qa_automation` or `/root/subtask__reviewer_technical__subscription_cli`.
If the spawn tool supplies only an ID for addressing, use the runtime name from your initial assignment.

```bash
mise run journal:task -- log +journal +agent agent:"<agent-name>" kind:goal "<goal description>"
mise run journal:task -- log +journal +agent agent:"<agent-name>" kind:step "<phase progress or completion handoff>"
mise run journal:task -- log +journal +agent agent:"<agent-name>" kind:thought "<important thought>"
mise run journal:task -- log +journal +agent agent:"<agent-name>" kind:assumption "<important assumption>"
mise run journal:task -- log +journal +agent agent:"<agent-name>" kind:change "<what changed and where>"
```

Journal messages MUST be single-line strings.

You MUST log:

- Goals of long-running agent-side operations with `kind:goal`.
- Significant steps of long-running operations with `kind:step`.
- Significant thoughts during long-running operations with `kind:thought`.
- Significant assumptions during long-running operations with `kind:assumption`.
- Changes in project source code or project structure with `kind:change`.

You MAY add extra tags before the message.

```bash
mise run journal:task -- log +journal +agent agent:"<agent-name>" kind:"<message-kind>" +<extra-tag>... "<single-line journal message>"
```

For each non-trivial Donna action request or long-running agent task:

1. Write exactly one `goal` record at action-request or task start.
2. Write `step` records at significant phase boundaries.
3. Write `change` records after each meaningful source update batch.
4. Write one final `step` record immediately before reporting completion or handing work back to the developer.

You MUST consider these cases significant phase boundaries:

- A work phase expected to take more than 10 seconds.
- Transition from analysis or research to implementation.
- Transition to a new step in a multi-step process.
- Start or completion of a multi-file or multi-artifact change batch.
- A decision that changes implementation direction.

You MUST NOT log:

- CLI commands you execute.
- Elementary or trivial steps.

Use `journal:tail` to read recent records.
The actor column shows the runtime name in place of the `agent` tag when `agent:` is set.

```bash
mise run journal:tail -- --lines 20
```

<!--
The following specifications are included in full and apply within their stated scopes.
-->

<!-- BEGIN SPECIFICATION: specs/dictionary.md -->

# Dictionary

## Goal of the document

This document defines terms that are specific to the `donna` project and are shared by multiple specifications.

## Scope

The scope of this specification is limited to project-specific terminology.

The following topics are out of scope:

- detailed behavior.
- implementation requirements.
- configuration schemas.

## Terms

Donna-specific terms used by multiple project-maintained specifications SHOULD be defined in this dictionary.

- `artifact` — a Markdown document interpreted by `donna`; currently expected to be a local file with the `.donna.md` extension.
- `workflow` — a state-machine-like graph of operations that guides an agent's work.
- `operation` — a workflow step that Donna can execute, render, or present as an action request.
- `action request` — a request emitted by Donna when workflow execution needs the agent to perform work or choose the next operation.
- `session` — project-local runtime state that Donna uses to continue workflow execution across CLI invocations.
- `protocol` — a CLI output contract selected by `--protocol`.
- `human protocol` — output protocol optimized for terminal users.
- `llm protocol` — output protocol optimized for coding agents that invoke `donna` as a tool.
- `automation protocol` — output protocol optimized for programs; output is serialized as JSON Lines.
- `warning` — a non-fatal problem discovered while processing a request.

<!-- END SPECIFICATION: specs/dictionary.md -->

<!-- BEGIN SPECIFICATION: specs/meta/project_areas.md -->

# Donna specification areas

## Goal of the document

This document describes Donna’s specification areas and how they separate project requirements from implementation details.

## Scope

This specification applies to project-maintained specifications in all of Donna’s subject areas.

## Additional areas

Donna extends the area catalog in `specs/meta/directories.md` with two areas.

- `architecture` — Donna’s internal structure, module responsibilities and implementation constraints.
- `behavior` — Donna’s observable contracts with tool users and library callers.

## Implementation details

Specifications MUST NOT duplicate implementation facts or maintain catalogs that merely mirror code declarations.

**Example:** A CLI specification can list the commands that every implementation must support.
Listing all current command handler classes would repeat information that belongs in the code.

## Behavior and architecture

Behavior specifications MUST describe the guarantees that users and callers can observe.
Dependency choices, module ownership and the allocation of responsibilities between components MUST belong to architecture specifications.
An architecture specification MAY require a concrete interface only when an independently established architectural constraint requires it.

When a requirement combines an observable guarantee with an implementation constraint, the behavior specification MUST retain the guarantee.
The architecture specification MUST state only the independently required constraint without repeating the guarantee.

<!-- END SPECIFICATION: specs/meta/project_areas.md -->

<!-- BEGIN SPECIFICATION: specs/meta/language.md -->

# Language conventions

## Goal of the document

This document describes language conventions for project documentation, specifications, and written communication among agents and with the developer.

## Scope

This specification applies to prose in project documentation and specifications.
It also applies to messages agents write to one another or to the developer.

## Prose

Prose SHOULD give its primary readers the context they need.
Prose SHOULD explain or reference project knowledge that readers need to understand or act on the text.
Prose SHOULD use a limited vocabulary of familiar words and keep sentence structures simple.
Prose SHOULD NOT use rare, ornate, invented, or needlessly formal wording when familiar wording conveys the intended meaning.
Simplification SHOULD preserve the technical distinctions that readers need to interpret and use the text.

Established technical terms MAY be used when they communicate the intended meaning more clearly than an everyday substitute.
Prose SHOULD explain terms and abbreviations unfamiliar to its intended readers at first use.
The same concept SHOULD have the same name throughout a document or message, without synonyms introduced solely for stylistic variety.

Each sentence SHOULD have one main point.
Conditions and exceptions SHOULD stay close to the statements they qualify.
Prose SHOULD prefer active voice and direct verbs such as “check.”
A sentence SHOULD name the actor when responsibility matters.
Long noun phrases SHOULD be rewritten when they obscure relationships between components, actions, or properties.
A sentence SHOULD repeat a name when a pronoun or other reference could identify more than one thing.

Prose SHOULD use direct, affirmative phrasing by default.
Agent instructions SHOULD state actions and their conditions directly.
When humans are the primary readers, prose SHOULD use a direct contrast if both sides are accurate and the comparison helps readers recognize a problem, understand a tradeoff, or see why an action matters.

Revisions SHOULD preserve the author's intended meaning and emphasis.

Prose SHOULD state conditions, alternatives, and the order of actions explicitly where they affect interpretation.
Prose SHOULD state quantities, units, and bounds precisely where they affect behavior.
Distinctions such as “all” versus “some” or “either” versus “both” SHOULD be explicit where they affect behavior.
Vague qualifiers such as “fast,” “adequate,” or “normally” SHOULD be replaced with concrete criteria when readers need those criteria to act on or verify a statement.

Prose SHOULD NOT use idioms, decorative metaphors, or promotional claims.
Prose SHOULD NOT use rhetorical questions or filler.
Prose SHOULD state uncertainty and missing information plainly where they affect interpretation.
A document whose primary readers are humans MAY depart from these prose recommendations when doing so improves readability or when strict adherence offers those readers little practical value.

## Normative requirements

Specifications MUST follow [RFC 2119](https://datatracker.ietf.org/doc/html/rfc2119).
Each requirement in a specification SHOULD express one main obligation.
Requirements in specifications SHOULD remain distinguishable from surrounding explanations and examples.

<!-- END SPECIFICATION: specs/meta/language.md -->
