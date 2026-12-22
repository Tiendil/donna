# Configuration

## Goal of the document

This document describes Donna's project configuration contract.

## Scope

Configuration-file behavior; the following are out of scope:

- CLI invocation.
- output formatting.
- workflow operations.
- artifact syntax.
- session schemas.
- module ownership.

Requirements govern semantics without prescribing implementation strategy.

## Dictionary

- `configuration file` — one project's TOML configuration, canonically `donna.toml`.
- `project root` — active configuration's containing directory.
- `session directory` — runtime state and session-created artifacts.
- `workflow directory` — recursively scanned project directory.
- `template directory` — project directory searched for Jinja templates.
- `section default` — fallback for omitted artifact-section configuration.
- `journal command` — optional external journal destination.

## Configuration file discovery

Donna MUST use the file selection, resolution, loading and initialization contracts in `specs/behavior/config.md` of the `llm-tool-cli` version pinned in `pyproject.toml`.
The default filename MUST be `donna.toml`.
Workspace commands MUST follow the library’s *Project scopes* contract using the invocation working directory and optional `--config` path.
Project-independent commands MUST NOT require or load workspace configuration.

## TOML structure

Only these top-level fields MAY appear; unknown fields MUST fail:

- `version` — Schema version.
- `session_dir` — Runtime storage.
- `max_workflow_depth` — Maximum number of unfinished workflows in one session.
- `workflow_dirs` — Discovery directories.
- `template_dirs` — Jinja template directories.
- `defaults` — Artifact-section fallbacks.
- `journal` — External forwarding.

Donna MUST require the top-level `version` field to be the integer `2`.
Version validation and diagnostics MUST follow the library’s *Version* contract.
For migration, an unversioned configuration accepted by Donna 0.5.4 counts as version `1`.

**Example:** A minimal configuration is `version = 2`.

## Session directory

Optional `session_dir` MUST default to `.session/donna` and follow the Session directory contract in `specs/behavior/config.md` in `llm-tool-cli`.
Its path MUST resolve from project root; session commands MUST store runtime state there.
Runtime MAY create the directory lazily.

## Workflow depth

The optional `max_workflow_depth` MUST be a positive TOML integer and MUST default to `32`.
Donna MUST apply the limit only when [starting a workflow](cli.md#donna-run-command).

## Directory lists

Both `workflow_dirs` and `template_dirs` MUST be lists of literal directory paths.
Each path MUST follow the *Relative project paths* contract in `specs/behavior/paths.md` in `llm-tool-cli`.
Donna MUST resolve these paths from the project root under the [project path rules](file_paths.md#shared-project-paths).
Donna MUST remove duplicate paths within each list, keeping the first occurrence.
Examples SHOULD use readable `./` prefixes.

### Workflow directories

Optional `workflow_dirs` MUST default to `["./workflows", "./.session/donna"]`.
Discovery MUST recursively enumerate files in configured directory order under the library’s *File enumeration* contract and select only `.donna.md` files.
Donna MUST propagate enumeration failures.

### Template directories

Optional `template_dirs` MUST default to `[]`.
Donna MUST search `template_dirs` in order for ordinary template names and select the first matching file.

## Defaults

Optional `defaults` MUST be a table with only these optional fields and effective defaults:

```toml
[defaults]
tail_section_kind = "donna.lib.text"
primary_section_kind = "donna.lib.workflow"
primary_section_id = "primary"
```

These respectively configure H2 kind, H1 kind, and H1 id.
Unknown fields MUST fail; primitive paths MUST be valid Python-path-like Donna identifiers and the id MUST be a valid section id.
Explicit section configuration MUST override defaults.
Projects SHOULD change them only for intentional custom primitives/artifact conventions.

## Journal

Optional `journal` MUST be a table with only optional `cmd`; unknown fields MUST fail.
Absent/null `cmd` MUST disable external execution while retaining console journals.
A present command MUST be a nonempty string-argument list.
External journal delivery MUST process each event once under the *Output delivery* contract in `specs/behavior/protocol.md` in `llm-tool-cli`.
That contract governs argument substitution, command execution and diagnostics.
Message arguments MUST preserve the complete journal message, including surrounding whitespace and line breaks.

### Journal placeholders

Donna workflow journal events MUST provide the following fields for substitution.

- `{timestamp}` — ISO-8601 creation time.
- `{actor_id}` — Actor or empty string.
- `{message}` — Message.
- `{current_task_id}` — Task or empty string.
- `{current_work_unit_id}` — Work unit or empty string.
- `{current_operation_id}` — Operation artifact-section id or empty string.

Unknown placeholders MUST NOT cause configuration validation to fail.

```toml
[journal]
cmd = ["./bin/journal-tool.sh", "record", "{timestamp}", "{actor_id}", "{current_task_id}", "{current_operation_id}", "{message}"]
```

## Starter configuration

The [init command](cli.md#donna-init-command) MUST create a valid TOML file containing the following settings and examples.

- version `2`.
- `session_dir = ".session/donna"`.
- `workflow_dirs = ["./workflows", "./.session/donna"]`.
- a commented `template_dirs` example.
- commented `defaults` examples.
- commented `journal.cmd` examples.

## Compatibility rules

Compatibility SHOULD preserve:

- filename.
- version semantics.
- top-level/nested field names.
- session/workflow directory defaults.
- journal placeholder meanings.

New optional fields, versions, and placeholders MAY be compatible additions.
Breaking changes MUST be specified before implementation.
