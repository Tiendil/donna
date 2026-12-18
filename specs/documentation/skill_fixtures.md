# Writing Skill Fixtures

## Goal of the document

This document describes how to select, organize, and illustrate information in skill fixtures for coding agents.

## Scope

A skill fixture is a Markdown document that a command-line tool supplies to agents through its built-in skill command.
This specification covers the content and structure of these documents.
The requirements for each kind of fixture apply only when the tool provides it.

## Content selection

Each fixture MUST start with a single h1 identifying the tool and the subject.
Agents MUST be able to use the fixture without consulting the tool's source code or specifications.
Fixtures SHOULD describe stable, implemented behavior in concise Markdown.

Fixtures SHOULD keep details that affect an agent's choices or interpretation of results.
They SHOULD omit syntax variants and corner cases that do not affect either.
When validation already identifies a mistake and explains how to fix it, fixtures MUST NOT repeat that diagnosis or remedy.

**Example:** If `source => target` and `source=>target` mean the same thing, one spelling suffices.
If `*` matches within a directory and `**` crosses directory boundaries, the distinction changes which files an agent selects.

## Examples and instructions

Fixtures SHOULD use short, working examples to show how an action produces a result.
Examples MUST agree with the syntax and behavior of the version they illustrate.
Examples for a historical version MUST identify that version explicitly.
Related examples SHOULD use consistent names and paths so agents can follow the same case across fixtures.

Headings SHOULD name the concept a reference section explains or the action a procedure performs.
The text MUST distinguish steps the agent needs to take from choices made for an example.

**Example:** “In this example, the build reads `src/` and writes to `dist/`” describes a project layout.
“Set the output directory to `dist/`” tells the agent to adopt that layout.

## Fixture responsibilities

When another fixture covers a topic in detail, the referring fixture SHOULD give the command to read it and repeat only what the current task needs.

### Usage

The usage fixture MUST explain how to invoke the tool and interpret its output.
It SHOULD pair representative commands with example output.
It MUST leave decisions about when and why to use the tool to the user or workflow.
When a configuration fixture exists, usage MUST give the command to read it and MUST NOT describe configuration syntax.

Usage MUST include a short section on warnings and errors.
This section MUST identify the output streams for results and diagnostics.
It MUST explain how warnings and failures affect results and exit status.
It SHOULD tell agents how to recognize diagnostics and where to find corrective guidance.

### Initialization

The initialization fixture MUST show the canonical initialization command when the tool provides one.
It MUST explain what initialization creates or changes, where it takes effect, and how it treats existing files.

The fixture SHOULD explain how to choose configuration content from project evidence such as build commands, file layout, or contributor guides.
Examples SHOULD show how choices vary across different kinds of projects and go beyond any starter defaults.
The fixture SHOULD show how to check the resulting configuration against expected project behavior.
When a configuration fixture exists, initialization MUST direct agents to it for syntax and detailed examples.

### Configuration

The configuration fixture SHOULD introduce the overall structure before describing individual settings.
It MUST explain how to express the intended behavior and show the effect of a valid configuration.
It SHOULD explain built-in concepts separately when they differ from user-defined ones.

For an expression language, the fixture SHOULD include a compact grammar.
It MUST accompany formal notation with a plain-language explanation and concrete examples showing where expressions are allowed and what they mean.

### Migrations

The migration index SHOULD keep instructions common to all steps in one place.
It MUST show agents how to select the applicable steps and verify the outcome.
It SHOULD explain how to protect project-specific choices and recover the original configuration.

Each migration step MUST identify its source and target versions and explain the changes to the configuration model.
It MUST give ordered instructions with before-and-after examples and the results agents should check.
It MUST distinguish equivalent transformations from changes in behavior that require a decision.
Historical steps MUST remain usable when the configuration fixture describes a later version.
