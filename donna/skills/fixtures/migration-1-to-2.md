# `donna` Migration from configuration version 1 to 2

Finish any active workflows with Donna 0.5.4 and the original project files. Check that `donna -p llm status` shows `tasks=0` before upgrading. The new release cannot resume those workflows.

Follow the backup instructions in `donna -p llm skill migrations` before editing. If you already updated `donna.toml`, still check workflows and templates written for Donna 0.5.4.

## Update `donna.toml`

1. Set `version = 2` before the first table. Add the field if Donna 0.5.4 accepted the file without it.
2. Check `defaults.primary_section_id` if present. Section ids must start with an ASCII letter or `_`. The remaining characters can be ASCII letters, digits, `_`, `-` or `.`.
3. Donna 0.5.4 had no limit on unfinished workflows. Version 2 allows 32 per session by default, including suspended parents. If the project needs more, set `max_workflow_depth` to a higher integer before the first table.

For example, Donna 0.5.4 accepted this configuration.

```toml
version = 1
defaults.primary_section_id = "1-review"
```

Here is the same configuration after renaming the section to `_1-review`.

```toml
version = 2
defaults.primary_section_id = "_1-review"
```

## Update workflows and templates from Donna 0.5.4

Check each `.donna.md` file and the templates that generate its sections. If the project generates workflow files, update the generator and regenerate the files.

1. Convert JSON and YAML section configurations to TOML and mark their code blocks with `toml donna`. Keep script blocks such as `bash donna script`.
2. Use one H1 to define the workflow's properties. Use `donna.lib.workflow` only on the H1. Move any operation or `donna.lib.text` note on the H1 to its own H2. Check `defaults.primary_section_kind` and `defaults.tail_section_kind` if sections inherit their kinds.
3. Apply the section id rules above to every explicit id. Check that all ids are unique within the workflow, including the H1 (`primary` by default) and notes. If you rename a section, update all references in transitions, templates and commands.
4. Use `with context` when importing Jinja macros that call Donna directives, as in `{% import "review/steps.jinja" as review with context %}`.
5. Check optional Jinja variables. Rendering `{{ note }}` now fails if `note` is undefined. Use `{{ note | default("") }}` if missing notes should produce no text.

### Update transitions

Write automatic transitions as calls, even when they take no arguments. Keep the same destinations and exit codes.

| Donna 0.5.4 | After migration |
| --- | --- |
| `start_operation_id = "test"` | `start = "test()"` |
| `next_operation_id = "finish"` | `next = "finish()"` |
| `goto_on_success = "finish"` | `on_success = "finish()"` |
| `goto_on_failure = "repair"` | `on_failure = "repair()"` |
| `goto_on_code.124 = "timeout"` | `on_exit.124 = "timeout()"` |

Every transition must lead to an H2 operation in the same workflow.
If a transition targeted the H1 or an H2 that used `donna.lib.workflow`, point it directly to the operation that section started.
Remove the old H2 workflow section or keep its text as a note.
Without `start`, Donna uses the first H2. Set `start` explicitly if the first H2 is now a note or a different operation.

Keep bare ids in `donna.lib.goto`. For example, `{{ donna.lib.goto("finish") }}` now displays `finish` inline. If instructions told agents to run the inline command, direct them to the matching completion command below the instructions.

Donna now checks even operations the workflow cannot reach. Every non-final operation needs an outgoing transition. Each `request_action` needs at least one `goto`. A `finish` operation has no outgoing transitions.

### Save script output

Declare each saved variable once in the workflow's H1 `toml donna` block. Add the block if needed. In the script's H2 configuration, replace each old setting with a capture. Put these dotted keys before the first table in each block.

| Donna 0.5.4 script setting | Declare in the workflow (H1) | Capture in the script (H2) |
| --- | --- | --- |
| `save_stdout_to = "report"` | `vars.report.type = "string"` | `capture.report = "stdout"` |
| `save_stderr_to = "problem"` | `vars.problem.type = "string"` | `capture.problem = "stderr"` |

If a script saved both streams under the same name, Donna 0.5.4 kept `stderr`, even when empty. Capture only `stderr` under that name to preserve this behavior.

Variable names follow the same naming rules as section ids. Reserve `stdout` and `stderr` for the streams. Quote names containing dots in TOML keys, as in `vars."test.log".type` and `capture."test.log"`.

When renaming a variable, choose an unused name and update all `donna.lib.task_variable` calls in instructions, scripts and templates. For example, change `donna.lib.task_variable("1-report")` to `donna.lib.task_variable("_1-report")`. Replace direct reads such as `current_task.context["report"]` with `donna.lib.task_variable("report")`.

Donna captures UTF-8 text on every exit, including failures. Validation checks that variables are declared. Check that every path to an operation assigns a value before the operation reads it.

### Share repeated instructions (optional)

If several action requests repeat the same rules, you can have Donna show them before each request.
Move the rules to an H2 with `kind = "donna.lib.hint"` and `id = "rules"`. Add `hints = ["rules"]` to each relevant request's configuration.

For a single request, leave the instructions or `donna.lib.include` call in the request body by default.
Move them to a hint only if the text should stay current. `donna -p llm details` shows the saved request body and the latest hints.

## Check project instructions and automation

- For automated action requests, use `action_request_id` and the selected entry's `next_operation` and `inputs` from `transitions`.
- Completing a suspended parent's request queues the selected operation for that parent. It runs when the parent resumes.
- Use `can_continue` to decide whether to run `donna -p llm continue`. The `queued_work_units` count includes suspended workflows.
- When a child finishes, Donna no longer retries a failed parent operation automatically. If `status` shows `failed_operation_id`, check what the operation already did before retrying it with `donna -p llm continue`.

## Verify the migration

Follow the checks in `donna -p llm skill migrations`. Use `donna -p llm render WORKFLOW --mode view` to compare the generated sections, starting operation, action choices, exit codes and captured streams with the original. The preview shows placeholders for script output. See `donna -p llm skill workflows` for examples.
