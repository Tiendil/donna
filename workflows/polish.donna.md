# Polishing Workflow

```toml donna
kind = "donna.lib.workflow"
start_operation_id = "intro"
```

Format Donna’s Python code, check formatting, module boundaries, spelling, code conventions and types, then run the tests.

## Introduction

```toml donna
id = "intro"
kind = "donna.lib.output"
fsm_mode = "start"
next_operation_id = "run_autoflake_script"
```

{{ donna.lib.include("@/.harness/workflows/polish/conventions.md") }}

Do not introduce new logic or refactor Donna during Polish.

## Run Autoflake

```toml donna
id = "run_autoflake_script"
kind = "donna.lib.run_script"
save_stdout_to = "autoflake_output"
goto_on_success = "run_isort_script"
goto_on_failure = "fix_autoflake"
```

```bash donna script
#!/usr/bin/env bash

mise run format:donna:autoflake 2>&1
```

## Fix Autoflake Issues

```toml donna
id = "fix_autoflake"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("autoflake_output") }}
```

Before removing code or accepting an automated removal, follow the safeguards for side effects and public re-exports in `.harness/workflows/polish/conventions.md`.
Fix the reported Autoflake issues and save your changes.
{{ donna.lib.goto("run_autoflake_script") }}

## Run isort

```toml donna
id = "run_isort_script"
kind = "donna.lib.run_script"
save_stdout_to = "isort_output"
goto_on_success = "run_black_script"
goto_on_failure = "fix_isort"
```

```bash donna script
#!/usr/bin/env bash

mise run format:donna:isort 2>&1
```

## Fix isort Issues

```toml donna
id = "fix_isort"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("isort_output") }}
```

Fix the reported import formatting issues and save your changes.
{{ donna.lib.goto("run_autoflake_script") }}

## Run Black

```toml donna
id = "run_black_script"
kind = "donna.lib.run_script"
save_stdout_to = "black_output"
goto_on_success = "check_format_script"
goto_on_failure = "fix_black"
```

```bash donna script
#!/usr/bin/env bash

mise run format:donna:black 2>&1
```

## Fix Black Issues

```toml donna
id = "fix_black"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("black_output") }}
```

Fix the reported Black issues and save your changes.
{{ donna.lib.goto("run_autoflake_script") }}

## Check formatting

```toml donna
id = "check_format_script"
kind = "donna.lib.run_script"
save_stdout_to = "format_output"
goto_on_success = "run_tach_script"
goto_on_failure = "fix_format"
```

```bash donna script
#!/usr/bin/env bash

mise run check:format 2>&1
```

## Fix formatting issues

```toml donna
id = "fix_format"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("format_output") }}
```

Fix the remaining formatting issues and save your changes.
{{ donna.lib.goto("run_autoflake_script") }}

## Run Tach

```toml donna
id = "run_tach_script"
kind = "donna.lib.run_script"
save_stdout_to = "tach_output"
goto_on_success = "check_autoflake_script"
goto_on_failure = "fix_tach"
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:tach 2>&1
```

## Fix Tach Issues

```toml donna
id = "fix_tach"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("tach_output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/python/tach.md") }}

Follow Donna’s module boundaries in `specs/architecture/modules_layout.md`.
Save your changes. Once all findings are resolved, restart from the first formatter.
{{ donna.lib.goto("run_autoflake_script") }}

## Check unused imports and variables with Autoflake

```toml donna
id = "check_autoflake_script"
kind = "donna.lib.run_script"
save_stdout_to = "autoflake_output"
goto_on_success = "run_codespell_script"
goto_on_failure = "fix_autoflake"
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:autoflake 2>&1
```

## Run Codespell

```toml donna
id = "run_codespell_script"
kind = "donna.lib.run_script"
save_stdout_to = "codespell_output"
goto_on_success = "run_flake8_script"
goto_on_failure = "fix_codespell"
```

```bash donna script
#!/usr/bin/env bash

mise run check:spelling 2>&1
```

## Fix Codespell Issues

```toml donna
id = "fix_codespell"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("codespell_output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/codespell.md") }}

Save your changes. Once all findings are resolved, restart from the first formatter.
{{ donna.lib.goto("run_autoflake_script") }}

## Run Flake8

```toml donna
id = "run_flake8_script"
kind = "donna.lib.run_script"
save_stdout_to = "flake8_output"
goto_on_success = "run_mypy_script"
goto_on_failure = "fix_flake8"
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:flake8 2>&1
```

## Fix Flake8 Issues

```toml donna
id = "fix_flake8"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("flake8_output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/python/flake8.md") }}

When fixing `F821` with a missing import, add it at the top of the file.
Fix the reported Flake8 issues and save your changes.
{{ donna.lib.goto("run_autoflake_script") }}

## Run Mypy

```toml donna
id = "run_mypy_script"
kind = "donna.lib.run_script"
save_stdout_to = "mypy_output"
goto_on_success = "run_tests_script"
goto_on_failure = "fix_mypy"
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:mypy 2>&1
```

## Fix Mypy Issues

```toml donna
id = "fix_mypy"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("mypy_output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/python/mypy.md") }}

Donna’s stricter repair limits apply. Follow the suppression rules in `specs/architecture/entities.md`.
Use `assert variable is not None` only when the control flow guarantees that invariant.
Do not introduce new types or protocols, add or remove class attributes, or add `type: ignore[import-untyped]`.

Fix the authorized Mypy issues and save your changes.
Ask the developer to install missing type information or resolve any remaining issues manually.
Once all findings are resolved, restart from the first formatter.
{{ donna.lib.goto("run_autoflake_script") }}

## Run Tests

```toml donna
id = "run_tests_script"
kind = "donna.lib.run_script"
save_stdout_to = "tests_output"
goto_on_success = "finish"
goto_on_failure = "fix_tests"
```

```bash donna script
#!/usr/bin/env bash

mise run donna:test 2>&1
```

## Fix Test Issues

```toml donna
id = "fix_tests"
kind = "donna.lib.request_action"
```

```
{{ donna.lib.task_variable("tests_output") }}
```

Fix the test failures within the authorized repair scope and save your changes.
If any failures remain, ask the developer for help and wait for resolution before retrying.
{{ donna.lib.goto("run_autoflake_script") }}

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
```

Polishing workflow completed. Report the checks performed, any unavailable checks, and unresolved findings with enough context for the developer to decide the next action.
