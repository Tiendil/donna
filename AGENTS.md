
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

When choosing between approaches, you MUST evaluate their merits independently of whether a restricted operation requires permission.
If your preferred approach requires a restricted operation that the developer has not authorized, you MUST ask for permission before choosing an alternative.
You MUST NOT choose an inferior approach solely to avoid asking for permission.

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

### Backward compatibility

When planning, implementing or reviewing any change to Donna, agents MUST ignore backward compatibility unless the developer explicitly requests it.

### Introducing changes

You MUST distinguish implementation from final validation.

- **Implementation:** the planned changes are still in progress. Use focused checks permitted by the project to guide the work.
- **Final validation:** the planned changes are complete and ready for review. Perform the final validation required by the project before reporting completion.

Final validation may require corrections. Make those corrections and repeat the validation required by the project or active workflow for the resulting state.

Task permissions do not override the project's rules about when to run a task.

You MUST NOT report work as complete while required validation has failed or remains incomplete. Report any validation that could not be completed.

#### Donna validation

Run Polish only during final validation.
If the changes can affect Polish itself or the application code, tests or checks it covers, you MUST run `mise run donna:cli -- -p llm run @/workflows/polish.donna.md` to successful completion.
This includes changes to dependencies or configuration that affect those checks.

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

- `specs/architecture/errors.md` — how Donna handles expected failures, internal errors and warnings.
- `specs/architecture/modules_and_roles.md` — Donna’s module responsibilities, file roles and dependency rules.
- `specs/architecture/tests.md` — Donna’s test environment, test ownership and coverage requirements.
- `specs/behavior/cli.md` — Donna's command-line interface.
- `specs/behavior/config.md` — Donna's project configuration contract.
- `specs/behavior/diagrams.md` — how Donna represents workflow control flow and the current session stack in Mermaid source.
- `specs/behavior/file_paths.md` — Donna artifact identifiers and how project paths apply to CLI inputs, artifact-relative references, and template names.
- `specs/behavior/skill_fixtures.md` — packaged Markdown documentation printed by `donna skill`.
- `specs/dictionary.md` — project-specific terminology shared by multiple specifications.
- `specs/documentation/changelog.md` — requirements for changelog documentation.
- `specs/documentation/readme.md` — the root README's content, structure, and tone.
- `specs/documentation/skill_fixtures.md` — how to select, organize, and illustrate information in skill fixtures for coding agents.
- `specs/meta/content.md` — general requirements for the content and abstraction level of specification contracts.
- `specs/meta/dictionary.md` — conventions for project-level dictionaries and shared project terminology.
- `specs/meta/directories.md` — conventions for organizing specification files into subject areas.
- `specs/meta/format.md` — the structure and style conventions for specifications in this project.
- `specs/meta/language.md` — language conventions for project documentation, specifications, and written communication among agents and with the developer.
- `specs/meta/project_areas.md` — the specification areas Donna adds to the shared catalog.
- `specs/programming/code.md` — conventions for program implementations.
- `specs/programming/content.md` — content requirements for programming specifications.
- `specs/programming/dto.md` — the responsibilities and ownership of data transfer objects in a DTO-centric architecture.
- `specs/programming/errors.md` — language-independent conventions for classifying, representing, propagating, and reporting failures and non-fatal problems.
- `specs/programming/modules_and_roles.md` — how projects organize source files and code elements by module and role.
- `specs/programming/tests.md` — conventions for organizing automated software tests and verifying program behavior.
- `specs/python/errors.exceptions.md` — the representation and propagation of failures through typed Python exceptions.
- `specs/python/errors.results.md` — the representation and propagation of expected failures through typed results, separately from raised internal exceptions.
- `specs/python/language.md` — language-level implementation conventions for Python source code.
- `specs/python/libs/pydantic.dto_foundation.md` — how projects use a shared Pydantic base class for their DTOs.
- `specs/python/libs/pydantic.md` — conventions for defining and using Pydantic models.
- `specs/python/libs/pytest.md` — conventions for writing Python tests with pytest.
- `specs/python/tests.md` — conventions for writing and organizing Python tests.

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
For an action request, choose one command from the completion block. Keep its request id and destination unchanged.
For both startup and completion, replace typed placeholders with values. Omit unused optional arguments and remove square brackets around the ones you supply.
Donna logs significant workflow events to Taskwarrior.

Read `mise run donna:cli -- -p llm skill usage` before listing, describing or running workflows for the first time in a session, creating or modifying a workflow, or performing an unfamiliar operation.
Use `mise run donna:cli -- -p llm list` to discover the workflows available in the current checkout and session.
Check `mise run donna:cli -- -p llm status` before starting a workflow.
Before starting the selected workflow, use `mise run donna:cli -- -p llm describe WORKFLOW` to check its inputs, declared outputs and run command.
Run `mise run donna:cli -- -p llm new-session` only when the developer explicitly requests a new Donna session.

After adding, editing, moving, or deleting a Donna workflow, run `mise run harness:generate` and review the regenerated `AGENTS.md`.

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

This document describes project-specific terminology shared by multiple specifications.

## Scope

The scope of this specification is limited to project-specific terminology.

The following topics are out of scope:

- detailed behavior.
- implementation requirements.
- configuration schemas.

## Terms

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

This document describes the specification areas Donna adds to the shared catalog.

## Scope

This specification applies to the subject areas under `specs/` in the Donna repository.

## Additional areas

Donna extends the area catalog in `specs/meta/directories.md` with two areas.

- `architecture` — Donna’s internal structure, module responsibilities and implementation constraints.
- `behavior` — Donna’s observable contracts with tool users and library callers.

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

<!-- BEGIN SPECIFICATION: specs/programming/code.md -->

# Programming code conventions

## Goal of the document

This document describes conventions for program implementations.

## Scope

This specification applies to program source code in all programming languages.
It also covers retroactive application of programming specifications to existing implementations and artifacts.
The content of programming specifications is out of scope.

## Applying specifications to code

Programming specifications MUST be applied to newly written code.
Existing implementations and artifacts MUST NOT be changed retroactively to conform to a programming specification unless the developer explicitly requests the change.
This restriction applies regardless of how the change is made, including when it is carried out by newly written code.

## Naming

These conventions apply to names chosen by the project.

Names of code elements SHOULD identify the concepts they represent or the responsibilities they own.
Names SHOULD use established project terms.
Names SHOULD be unambiguous in the context where they are used, including in relation to language and framework concepts.
Module and source-file names SHOULD identify durable responsibilities rather than incidental implementation techniques.

Type names SHOULD be singular when each instance or enum member represents one concept.
Plural type names SHOULD identify collections or groups of related values.
Enum member names SHOULD describe the meaning of the values they represent.

Names that form part of a public interface or a persisted or externally exchanged representation SHOULD remain stable while the concepts they identify remain unchanged.
Changes to those names MUST follow the applicable compatibility contract.

**Example:** A type named `Shipment` represents one shipment, while `Shipments` can represent a collection of shipments.
Both can belong to a module named `shipments`.

## Enums for closed sets

Project-owned closed sets of named values MUST use enums instead of primitive values or constants.
Primitive values or constants MAY be used when exact literal values are required by a third-party interface or when the values do not represent independently named project concepts.

**Rationale:** Enums make allowed values discoverable and help tools detect invalid member references.
They also simplify refactoring.

### Enum values

Enums MAY omit underlying values only when the language supports enums without them and architectural contracts explicitly require that approach.

Unless an established contract explicitly requires value generation, project-owned enum members with underlying values MUST define those values explicitly and MUST NOT use value generators, such as `enum.auto()` in Python.

**Rationale:** Explicit values keep member identities independent from declaration order or generated naming rules.
They also allow names to change without changing stored or externally exchanged values.

Assigned persisted values MUST NOT be changed or reused for a different enum member.

Enum values used in external compatibility contracts MUST NOT be changed or reused without an explicit compatibility transition.

Deprecated enum members SHOULD be marked using the language's native deprecation mechanism or a `DEPRECATED` comment in the language's comment syntax, including the reason for deprecation.

When choosing types for enum values, consider the enum’s architectural role.

- API-boundary enums SHOULD use values required by the API contract.
- Storage-bound enums SHOULD use values that provide performance and storage efficiency.
- Domain-bound enums SHOULD use values that make runtime semantics clearer, simplify conversion to other representations, and avoid degrading performance.

All other things being equal:

- API-boundary enums SHOULD use human-readable representations, for example, strings.
- Storage-bound enums SHOULD use compact representations, for example, integers.

When converting between enum representations, such as between domain logic and an API boundary, code SHOULD use explicit conversion instead of relying on shared underlying values.

### Enum processing

Code that branches over an enum SHOULD prefer `match` or `switch` statements over `if`/`elif`/`else` chains when the language supports them, to make case handling easier to read and review.

Code that dispatches on an enum MUST handle every member permitted at that point by the operation's contract.
Code SHOULD use static exhaustiveness checking to verify that coverage when supported by the language or type checker.

## Interface contracts

Callers MUST NOT rely on behavior outside the interface’s contract, including implementation details they can see in the source code or observe at runtime.

A module MAY expose a public interface before it has production callers if a current requirement calls for the capability and direct tests verify the interface’s documented contract.

### Default values

Function parameters, method parameters and data fields SHOULD require explicit values.
A default SHOULD be provided only when omission has a defined meaning in the interface's contract.
Defaults SHOULD NOT be introduced solely to simplify construction, shorten calls or reduce changes to existing callers.
When several layers pass the same value, the default SHOULD be defined only at the boundary that owns its meaning.

### Visibility

A code element's visibility MUST follow its intended interface contract.
Private visibility MUST express an intentional restriction on use outside the element's owning scope.
The absence of current external callers MUST NOT by itself justify private visibility.

## Types at module boundaries

Where the language supports distinct types, structured application values MUST have explicit types before crossing a module boundary.
Untyped mappings MUST NOT be used for those values unless the data is already being prepared as a serialized representation.

### Semantic primitive types

Where the language supports distinct types, primitive values with a distinct domain meaning MUST use a type specific to that meaning before crossing a module boundary.
Data model fields and public function signatures MUST use the corresponding semantic types for these values.

Raw primitive types MAY be used at the following boundaries where external data is converted into or out of project types.

- parsing.
- rendering.
- storage.
- serialization.

Raw primitive types MAY be used inside local helper code when the value has already been validated or when adding a semantic type would not improve module-boundary clarity.

## Runtime type validation

Functions called through project-controlled typed interfaces SHOULD treat declared parameter types as caller contracts.
They SHOULD NOT perform runtime checks solely to verify that arguments match their declared types.

Runtime validation remains appropriate at untyped or external boundaries, including the following examples.

- HTTP input.
- CLI input.
- configuration.
- deserialized database rows.
- third-party responses.
- plugin data.

Code that parses external input SHOULD validate it during parsing, before constructing typed application values.

The callee SHOULD NOT perform runtime validation of semantic constraints that the interface contract requires the caller to guarantee.
The callee MUST validate the remaining semantic constraints.
Such constraints include the following.

- non-empty identifiers.
- timezone awareness.
- numeric ranges.
- configured values.
- valid cross-field combinations.

Code that constructs a semantically specific typed value from raw or untyped data MUST validate the semantic invariants of that type at the construction boundary.
Functions and methods that receive the constructed typed value MUST assume those invariants hold and MUST NOT repeat their validation.

## Validation and resolution

Validation functions and methods MUST only verify invariants.
They MUST return no data on success, apart from any validation status required by their contract, and MUST signal failure through the error mechanism defined by their contract.

Validation SHOULD stop at the first failure unless the operation's contract requires further checks.

Each validation function, method, or hook SHOULD enforce one cohesive invariant or one closely related family of constraints.
Independent concerns SHOULD use separate validators.
A single validator MAY examine multiple values when they jointly define one invariant.
Separating independent validation concerns keeps invariants locally understandable, independently testable, and easier to diagnose.

Validation functions and methods MUST NOT return information obtained merely as a by-product of validation through any of the following operations.

- retrieval.
- resolution.
- transformation.
- extraction.

They MAY perform such operations internally when required to verify invariants.
Callers that need the resulting information MUST obtain it separately, unless the operation explicitly acts as a validating constructor.

Functions and methods that return whether a condition holds SHOULD use predicate-based names, such as names with `is`, `has`, or `can` prefixes in the implementation language's naming style, to make their boolean result clear to callers.
Functions and methods whose names express predicates SHOULD return boolean results and MUST NOT signal an error for an ordinary negative result.

A validation function or method MAY return a constructed value when it intentionally serves as a constructor paired with validation.
Constructing and returning that value MUST be part of the operation's explicit contract; this exception does not permit returning dependencies resolved or information incidentally extracted during validation.

Framework validation hooks whose protocols require returning the validated value or instance are exempt from the success-result restriction.

## Data structure conventions

Input whose order is significant SHOULD be represented with ordered collections.

Sets MAY be used internally for de-duplication.
Externally visible output order MUST be produced explicitly according to the relevant behavior or API specification.

Value objects whose equality is based on their data SHOULD be immutable after construction when practical.
Objects used for de-duplication SHOULD be hashable when practical.

Outgoing serialized representations MUST be created at protocol boundaries.
Domain logic SHOULD operate on the corresponding typed application values.

Structured log data MUST use stable keys and MUST NOT contain presentation formatting.

## Function boundaries

A separate function or method MAY be introduced, including at a single call site, when it provides a meaningful boundary, for example by:

- representing a meaningful domain operation.
- centralizing an invariant.
- sharing logic between call sites.
- materially simplifying non-trivial control flow.

Trivial code used at only one call site MUST remain inline when extraction would merely isolate an implementation step without providing a meaningful boundary.
Code is trivial when its intent is clear from its operations and it neither enforces a separate invariant nor contains non-obvious control flow.

## Interchangeable components

When each member of a small, closed family of interchangeable components has meaningful behavior of its own, each implementation SHOULD live in a separate file, module, or package.
Code that groups the implementations SHOULD be limited to definitions and behavior common to the family, plus code that selects or iterates over its members.

## Temporary implementation code

Production code intentionally introduced as a temporary bridge MUST include an adjacent `TODO` comment.
Keeping the explanation next to the bridge makes the exception discoverable during maintenance and review and couples its removal to the code it qualifies; a separate tracked work item alone does not preserve that local context.
The comment MUST explain why the temporary code is currently necessary and identify the concrete condition, milestone, or tracked work item after which it MUST be removed.
Vague comments such as "remove later" are insufficient.
The comment MUST be removed together with the temporary code.

<!-- END SPECIFICATION: specs/programming/code.md -->

<!-- BEGIN SPECIFICATION: specs/architecture/modules_and_roles.md -->

# Donna modules and roles

## Goal of the document

This document describes Donna’s module responsibilities, file roles and dependency rules.

## Scope

This specification applies to Python source files under `donna/`, their import boundaries and the ownership of packaged resources.
Repository utilities and user-visible command behavior are outside its scope.

## File and package layout

Donna MUST follow the layout contract in `specs/programming/modules_and_roles.md`.
Donna application code MUST live under `donna/`.
Each module MUST use the Python package corresponding to its fully qualified name.

## Modules

The root module `donna` owns the package namespace.
The following modules are its direct children.

- `donna.core` owns Donna’s error bases and domain-independent utilities.
- `donna.domain` owns universal Donna concepts, data structures and pure logic.
  It MUST remain independent of subsystem rules and workspace loading.
  It MUST NOT depend on CLI behavior or rendering.
- `donna.skills` owns skill document definitions and packaged Markdown in `donna/skills/fixtures/`.
- `donna.protocol` owns Donna’s output values and projections, including its journal cells.
- `donna.presentation` owns shared section presentation settings, supported shapes and their aliases.
  It resolves presentation defaults and overrides independently of workflow execution and diagram generation.
- `donna.diagram` builds workflow and session diagrams from control flow descriptions and session state supplied by `donna.machine`.
  It owns diagram elements, labels, edge styles and Mermaid source generation for both syntaxes.
  It MUST NOT execute operations, access workspace storage directly or depend on output protocols.
- `donna.machine` owns workflow execution and session state transitions.
  It exposes control flow through the primitive interface and MUST NOT depend on `donna.diagram`.
  It defines the operation and primitive interfaces, execution context and shared artifact rendering context.
  It exposes one bound collection of typed cache interfaces for artifacts, primitives and session state.
- `donna.workspaces` owns the configuration schema and starter template.
  It handles file operations, artifact discovery and loading, and session storage.
- `donna.context` implements the machine’s cache interfaces.
- `donna.primitives` implements the built-in artifact, section and directive families.
  Each section kind owns its specialized presentation settings and describes its control flow without formatting diagram elements.
- `donna.lib` exposes constructed primitive instances under stable names for configurations and workflows.
- `donna.runtime` coordinates the session lifecycle and workflow execution.
  It also coordinates artifact rendering and result submission.
  It MUST remain independent of CLI argument parsing and output formatting.
- `donna.cli` owns application startup, argument parsing and runtime invocation.
  It integrates shared project setup, output delivery and error handling.

### Entity references

Code SHOULD pass and store references to entities by ID whenever possible.

The session state owns its tasks and stores them directly.
A change that sets a task variable stores the task ID so the machine can find the task in the current session state.

A validator can accept a rendered section directly when it needs to check that exact rendering.
Looking up the section by ID could return a different rendering.

## Roles

Paths are relative to the owning module’s package directory.
Single filenames refer to files directly in that directory.

- **Tests** — Files under a directory named `tests` at any depth and all `conftest.py` files contain tests or test support code.
- **Package interface** — The module’s own `__init__.py` defines its package interface.
- **Entities** — `entities.py` defines the module’s types, semantic identifiers and entities.
- **Errors** — `errors.py` defines its error values and internal exceptions.
- **Implementation** — All remaining Python files implement the module’s responsibilities, including initialization of its internal subpackages.

Donna follows the DTO-centric architecture in `specs/programming/dto.md`.

A rich domain entity owns application operations or state transitions beyond pure operations on its fields.
Introducing a rich domain entity or converting a DTO into one MUST have explicit developer approval before implementation.

The following specifications govern these concerns wherever they occur.

- `specs/architecture/errors.md` governs error definitions.
- `specs/architecture/tests.md` and the shared Python test conventions it adopts govern tests and their support modules.

### Submodules

Component families follow the interchangeable component rules in `specs/programming/code.md`.
`utils.py` SHOULD contain only pure or local technical helpers without a more specific owner.
`fixtures` holds reusable configuration, documentation or data.
`make.py` MAY appear only in a `tests` package.

## Permitted module and role pairs

The root module uses only the Package interface role.
Every child module MAY use Package interface, Implementation and Tests.
A child module that owns entity definitions MAY also use Entities.
A child module that owns errors MAY also use Errors.
`donna.lib` MUST NOT define errors.

## Module kinds

The following kinds are ordered from highest to lowest dependency layer.

- **Entry point** — `donna.cli` adapts external invocations to application operations.
- **Coordination** — `donna.runtime` coordinates operations across modules.
- **Built-in primitives** — `donna.lib` and `donna.primitives` provide the configured workflow components.
- **Workspace access** — `donna.context` and `donna.workspaces` provide cached and persistent access to project data.
- **Diagram generation** — `donna.diagram` builds diagrams and generates Mermaid source.
- **Execution** — `donna.machine` advances workflow state independently of concrete caches and storage.
- **Projection** — `donna.protocol` represents Donna data for delivery through the shared output infrastructure.
- **Presentation settings** — `donna.presentation` defines and resolves the shared section settings.
- **Foundations** — `donna.domain`, `donna.skills` and `donna.core` provide universal concepts, independent resources and common technical services.

The namespace module `donna` is outside these kinds.

## Module dependencies

The module dependency graph covers direct production imports, including imports used only for type checking.
Resolving a configured primitive at runtime does not establish a source import.

Production code MAY import from a different module only when both of the following conditions hold.

- The target belongs to the same kind or a lower kind.
- The importing module explicitly lists the target in `depends_on` in `tach.toml`.

The root module MUST NOT depend on its children.
Child modules MUST NOT depend on definitions owned by the root.
Importing a child through `from donna import lib` targets `donna.lib`.

Tach MUST enforce the declared production dependencies and preserve the order of the module kinds.
It MAY impose a finer order within a kind.
Agents MUST NOT relax the dependency rules to silence a finding.

As an exception to the module order, `donna.machine` MAY import `config` from `donna.workspaces.config` only inside the function that reads the active configuration.
Tach MUST place `donna.machine` and `donna.workspaces` in the same layer.
Only the resulting cycle between these modules MAY violate the acyclicity rule in `specs/programming/modules_and_roles.md`.

### Role dependencies

Within a module, production roles MAY import one another subject to their responsibilities.
Across modules, all production roles MUST follow the module dependency rules and use public interfaces.

Test imports are outside the production dependency graph.
Tests MAY use internal definitions of their own module.
Tests MAY use other modules’ public interfaces.
Each module exposes its test helpers for integration tests and for setup that the module owns.

### Public interfaces

Modules MUST expose stable interfaces through their package roots or explicitly declared public submodules.
An initializer SHOULD export commonly used names and declare its public names in `__all__`.
An initializer with no public names MAY be empty or define an empty `__all__`.
A re-exported submodule exposes the public definitions it owns.
Names explicitly re-exported in a public subpackage’s `__all__` form its public facade.
For example, `donna.primitives` exposes the `donna.primitives.directives` subpackage.

Public submodules SHOULD be cohesive.
Public interfaces MUST exclude incidental imports, private helpers and storage details.
Compatibility shims MUST remain private unless intentionally stable.
A `utils` submodule is public only when explicitly declared.
The following interfaces are also public for permitted callers.

- A module’s `errors` submodule exposes its errors.
- The cache implementation submodules of `donna.context` expose cache construction for command setup.
- `donna.machine` exposes its cache binding, journal cell factory and directive context through their defining submodules.
- `donna.lib` exposes the configured names of its primitive instances.

Named imports MUST follow `specs/python/language.md`.

## Integration with llm-tool-cli

Donna MUST follow the consumer contracts in *Package architecture* in the `llm-tool-cli` version pinned in `pyproject.toml`.
Donna MUST import shared result and error types, propagation proxies and `BaseEntity` directly from their owning `llm_tool_cli` modules.
The same rule applies to `OutputCell`, cell errors and helpers for cell construction and metadata.
Donna MUST NOT duplicate shared facilities or add wrappers that only forward calls.

Donna MUST use `llm_tool_cli.core.entities.BaseEntity` as the shared base class under the Pydantic DTO foundation in `specs/python/libs/pydantic.dto_foundation.md`.

The CLI MUST register the library’s project loading scope without a wrapper and construct Donna’s caches directly.
`llm_tool_cli` owns configuration discovery and loading, project preparation and shared path operations.
Donna owns its application settings, artifact semantics and runtime bindings.
`specs/behavior/config.md` and `specs/behavior/file_paths.md` define the configuration and path contracts.

### Output

Machine and runtime operations own the construction of domain payloads.
The CLI MUST NOT assemble them from internal objects.
The CLI MUST NOT inspect cell payloads.
`donna.protocol` owns Donna’s protocol projections and formatting.
Its public domain result cells MUST live in `donna.protocol.logic_cells` and be exported from `donna.protocol`.
Logic cells MUST NOT read runtime state.
The machine owns journal attribution and the journal cell factory.
`donna.protocol.journal` owns Donna’s extension of the shared journal cell.

Only `donna.protocol` and `donna.cli` MAY depend on protocol-specific formatter implementations.
Constructing typed cells does not count as protocol rendering.
The shared emitter owns batch rendering and delivery.
`specs/behavior/cli.md` defines observable output and journal behavior.

<!-- END SPECIFICATION: specs/architecture/modules_and_roles.md -->
