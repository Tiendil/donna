# `donna` Configuration

`donna.toml` tells `donna` where a project's workflow virtual machine stores state, where it finds workflow artifacts and Jinja templates, which fallback Markdown section config values to use, and how to forward workflow journal records.

The configuration file has three main parts:

- Top-level workspace settings configure schema version, session storage, workflow depth, artifact discovery, and template lookup.
- `defaults` configures fallback config for Markdown artifact sections. Most projects can omit this section.
- `journal` configures optional forwarding of Donna journal records to an external command.

The directory containing the active configuration file is the project root.

## Configuration version

Donna supports configuration format version `1`. The `donna -p llm version` command reports the installed Donna release, which is versioned separately.
Before upgrading an existing configuration, run `donna -p llm skill migrations`.

A minimal TOML file can specify just the version.

```toml
version = 1
```

If `version` is omitted, Donna treats the configuration as schema version `1`.

## Starter configuration

`donna init` writes these settings along with commented examples of optional settings.

```toml
version = 1

session_dir = ".session/donna"

# max_workflow_depth = 32

workflow_dirs = [
    "./workflows",
    "./.session/donna",
]

# template_dirs = ["./templates"]
```

Top-level fields:

- `version`: optional integer, currently `1`.
- `session_dir`: optional relative path to Donna's session directory.
- `max_workflow_depth` limits the number of unfinished workflows in a session.
- `workflow_dirs`: optional list of relative directories scanned for `.donna.md` workflow artifacts.
- `template_dirs` sets the optional search path for Jinja templates.
- `defaults`: optional fallback config for Markdown artifact sections.
- `journal`: optional journal forwarding config.

Unknown top-level fields are invalid.

## Session Directory

`session_dir` points to Donna's temporary session directory. Donna stores runtime state there.

```toml
session_dir = ".session/donna"
```

Fields:

- `session_dir`: optional relative project path, default `.session/donna`.

The path is resolved from the Donna project root.

Use a directory ignored by version control unless the project intentionally tracks session artifacts.

## Workflow Depth

Set `max_workflow_depth` to a positive integer at the top level of `donna.toml`. The default is `32`.

```toml
max_workflow_depth = 2
```

This allows a parent and one child. The limit applies to both `run` and `donna.lib.run_workflow`, even when they start the same workflow file again.
Lowering the limit to `1` still lets the child and parent finish.

## Workflow Directories

`workflow_dirs` controls where Donna searches for workflow artifacts. Donna recursively scans each configured directory and recognizes only files ending with `.donna.md`.

```toml
workflow_dirs = [
    "./workflows",
    "./.session/donna",
]
```

Fields:

- `workflow_dirs`: optional list of relative project paths, default `["./workflows", "./.session/donna"]`.

Each path is resolved from the Donna project root.

Missing directories are ignored.

Use narrower directories when you want Donna to ignore unrelated `.donna.md` files elsewhere in the project.

## Template Directories

`template_dirs` defaults to `[]`. Each directory is relative to the Donna project root.

```toml
template_dirs = ["./templates/project", "./templates/shared"]
```

For `{% include "review/checklist.md" %}`, Donna uses the first directory containing `review/checklist.md`. Put project overrides before shared templates in the list.

A canonical `@/` path selects a file directly from the project root, even when the list is empty. These lookup rules also apply to `import` and `extends`. Run `donna -p llm skill templates` for examples of reusable template libraries.

## Markdown Section Defaults

Donna artifacts are Markdown files ending with `.donna.md`. Each artifact is split into a primary H1 section and zero or more tail H2 sections. A fenced `toml donna` block configures the section that contains it.

`defaults` supplies missing config values during Markdown artifact construction:

```toml
[defaults]
tail_section_kind = "donna.lib.text"
primary_section_kind = "donna.lib.workflow"
primary_section_id = "primary"
```

Fields:

- `tail_section_kind`: default primitive path used for H2 sections without explicit `kind`.
- `primary_section_kind`: default primitive path used for the H1 section without explicit `kind`.
- `primary_section_id`: default section id used for the H1 section without explicit `id`.

Primitive is a Python object that is used to interpret the content of an artifact section.

Read `donna -p llm skill workflows` for a deeper explanation.

Explicit section config always wins over these defaults.
Both explicit and inherited kinds must support the section's heading level.

Most projects should not change `defaults`. Change these fields only when a project intentionally uses custom Donna primitives or a different artifact convention.

## Journal

`journal.cmd` forwards Donna journal records to an external command. Omit `cmd` to disable forwarding.

```toml
[journal]
cmd = [
    "./bin/journal-tool.sh",
    "record",
    "{timestamp}",
    "{actor_id}",
    "{current_task_id}",
    "{current_operation_id}",
    "{message}",
]
```

Fields:

- `cmd`: optional non-empty list of command arguments.

Common whole-argument placeholders:

- `{timestamp}`: ISO-8601 record timestamp.
- `{actor_id}`: actor that created the record.
- `{message}`: journal message.
- `{current_task_id}` identifies the task for this event, if any. For action completion, Donna uses the task that issued the request, even when that task is suspended.
- `{current_work_unit_id}`: current work unit id, if any.
- `{current_operation_id}`: current operation artifact section id, if any.

Placeholders use the journal record's fields. Missing or null values, including unknown field names, become empty arguments without removing their positions in the command.

Placeholders are recognized only when the whole argument starts with `{` and ends with `}`. For example, `{message}` is a placeholder, but `message:{message}` is a literal argument.

The command runs directly without a shell. The `{message}` argument and automation output keep the original whitespace and line breaks. Compact console journals trim the message edges and escape internal line breaks to fit on one line.

Only explicit journal messages are forwarded.

Donna still prints newly created journal records through the selected output protocol even when `journal.cmd` is omitted.

## Recommendations

Keep project-owned workflows in a dedicated workflow directory such as `./workflows`.

Keep temporary or generated workflows under the configured `session_dir` and include that directory in `workflow_dirs` when those workflows should be executable.

Keep default section settings unchanged unless the project has custom primitives and a clear convention for using them.

Configure `journal.cmd` only when the project has a stable journal tool.

## Validation

After editing `donna.toml`, run:

```bash
donna -p llm list
donna -p llm validate --all
```

If Donna cannot load the project config, inspect the reported configuration error and fix the TOML before continuing workflow work.
