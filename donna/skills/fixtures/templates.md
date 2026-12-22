# `donna` Templates

Donna renders workflow Markdown with Jinja before it parses sections and transitions. Use templates to share instructions, generate operations from parameters, and reuse command snippets across workflows.

## Configure Template Lookup

Set `template_dirs` in `donna.toml`. Each directory is relative to the Donna project root, which is the directory containing the active configuration file.

```toml
version = 2
template_dirs = ["./templates/project", "./templates/shared"]
```

Jinja searches these directories in order and uses the first match. For example, `review/steps.jinja` can come from either directory. Includes inside a template use the same search order. Template files use UTF-8 and may have any extension.

Use a canonical `@/` path to select a file directly from the project root, even when `template_dirs` is empty. For example, `@/templates/shared/review/steps.jinja` selects that exact file even when a project override exists. These lookup rules apply to `include`, `import`, and `extends`.

## Include Shared Markdown

Use `include` when a workflow needs a fragment rendered at a particular location. The fragment can use the calling template's variables and Donna directives.

For a simple include of a known file, prefer its canonical `@/` path. This selects the same file regardless of template directory order.

```jinja
{% include "@/templates/shared/review/checklist.md" %}
```

For a checklist embedded in an operation, use body text or an H3 heading. An H2 starts a new Donna section. Put the include on its own line so the surrounding Markdown stays separate from the fragment.

For inserting file text with `donna.lib.include`, see `donna -p llm skill workflows`.

## Reuse Text Within a Workflow

A Jinja macro lets you reuse instructions with different arguments.
For example, two steps might review different parts of a change against the same design.
Define the macro below the workflow's H1, before either step.

```jinja
{% macro review_rules(subject) %}
Check {{ subject }} against the approved design and explain any differences.
{% endmacro %}
```

Call `{{ review_rules("the implementation") }}` in the first step and `{{ review_rules("the documentation") }}` in the second.
Donna saves the expanded text with each action request. For guidance that should update while a request is pending, see “Action request hints” in `donna -p llm skill workflows`.

## Generate an Operation With a Macro

A macro can also generate a complete operation, including its H2 heading, configuration and instructions.
In this example, the workflow supplies the operation's ID, title and next operation.

Save the macro in `templates/shared/review/steps.jinja`.

````jinja
{% macro request_review(id, title, next_id) %}
## {{ title }}

```toml donna
id = "{{ id }}"
kind = "donna.lib.request_action"
```

Review the current changes and summarize any issues.
When the review is complete, use `{{ donna.lib.goto(next_id) }}`.
{% endmacro %}
````

Save the calling workflow in `workflows/review.donna.md`.

````markdown
# Review a Change

```toml donna
start = "review()"
```

{% import "review/steps.jinja" as review with context %}

{{ review.request_review("review", "Review the current changes", "finish") }}

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
```

Report the review results.
````

`import` makes the library's macros available under a name such as `review`. To call one macro by name, use `{% from "review/steps.jinja" import request_review with context %}`. Use `with context` when an imported macro calls a Donna directive or reads caller variables.

Place calls that generate operations at the top Markdown level after the workflow's H1. Give each call a distinct ID. Keep generated headings, IDs, kinds, and transitions consistent across view, execute, and analysis renders. Use runtime values for operation text that can vary during execution.

## Format Values With Filters

Filters run left to right and leave saved values unchanged. This expression displays a JSON report as a YAML code block.

```jinja
{{ donna.lib.task_variable("report") | parse("json") | render("yaml") | quote("md_fence", "yaml") }}
```

- `parse(format)` reads text and `render(format)` writes it. Both support `"json"`, `"yaml"` and `"toml"`. TOML needs a mapping with string keys and cannot represent `null`.
- `quote("shell")` produces one POSIX shell argument. `quote("toml")` produces a TOML string.
- `quote("md_code")` and `quote("md_fence", "text")` choose backticks for inline code and code blocks. The fence language is optional.
- `escape("regex")`, `escape("markdown")` and `escape("html")` escape literal text for each format.
- `strftime("%Y-%m-%d")` formats a date or datetime.
- `encode(format)` and `decode(format)` convert UTF-8 text to and from `"base64"`, `"hex"` or a single `"url"` component.

Donna renders the whole workflow on each visit. Pass JSON to a local `report` input on success and give error text a different name.
For passing values to scripts through `arguments` or `env`, see `donna -p llm skill workflows`.

## Organize Template Libraries

Group reusable templates by the workflows that use them. A review library can include operation macros and a checklist. A release library can define macros for recurring release sections.

```text
templates/
  project/
    review/checklist.md
  shared/
    review/checklist.md
    review/steps.jinja
    release/sections.jinja
    common/commands.jinja
```

Pass workflow-specific values such as IDs, transition targets, and file paths as arguments. Share short command snippets in a command library when several workflows use them. Keep substantial executable logic in project scripts so it can be run and tested directly.

For example, save a command macro in `templates/shared/common/commands.jinja`.

```jinja
{% macro diff_command(summary=false) -%}
git diff{% if summary %} --stat{% endif %}
{%- endmacro %}
```

This macro only uses its arguments, so a workflow can import it without bringing in the calling context.

```jinja
{% import "common/commands.jinja" as commands %}
Review the summary from `{{ commands.diff_command(summary=true) }}`.
```

## Override a Shared Template

A file in an earlier directory replaces a file with the same relative name in a later directory. An override of an imported macro library should provide the macro names and arguments the workflows call. It can import the shared library through its exact `@/` path to reuse individual macros.

Use Jinja blocks when an override needs to change part of an included fragment. Save the shared checklist in `templates/shared/review/checklist.md`.

```jinja
### Review checklist

{% block checks %}
- Confirm the requested behavior.
{% endblock %}
```

Save the override in `templates/project/review/checklist.md`.

```jinja
{% extends "@/templates/shared/review/checklist.md" %}

{% block checks %}
{{ super() }}
- Check that the change follows the project conventions.
{% endblock %}
```

Use a name relative to the template directories when a workflow should pick up the override.

```jinja
{% include "review/checklist.md" %}
```

Jinja selects the project checklist. The exact `@/` path in `extends` selects the shared base, and `super()` inserts its original checklist item.

## Preview and Validate

Preview the generated Markdown and validate the resulting workflow.

```bash
donna -p llm render @/workflows/review.donna.md --mode view
donna -p llm validate @/workflows/review.donna.md
```

If the preview fails, check the variable names. Donna reports an error when a template prints, loops over or tests an undefined value.
For an optional value, use `{% if note is defined %}{{ note }}{% endif %}` or supply a fallback with `{{ note | default("No notes") }}`.

To check which transitions and variables Donna detects, run `render` with `--mode analysis`.
In this mode, directives produce JSON markers that Donna reads during validation.
For example, `{{ donna.lib.goto("finish") }}` produces `$$donna {"transitions":["finish"]} donna$$`.
Call the directive in your template. A copied marker would also count as a transition during validation.

Read `donna -p llm skill workflows` for workflow structure and `donna -p llm skill configuration` for project settings.
