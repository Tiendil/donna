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

## Run Autoflake

```toml donna
id = "run_autoflake_script"
kind = "donna.lib.run_script"
goto_on_success = "run_isort_script"
goto_on_failure = { id = "fix_autoflake", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run format:donna:autoflake 2>&1
```

## Fix Autoflake Issues

```toml donna
id = "fix_autoflake"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.goto("run_autoflake_script") }}

## Run isort

```toml donna
id = "run_isort_script"
kind = "donna.lib.run_script"
goto_on_success = "run_black_script"
goto_on_failure = { id = "fix_isort", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run format:donna:isort 2>&1
```

## Fix isort Issues

```toml donna
id = "fix_isort"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.goto("run_autoflake_script") }}

## Run Black

```toml donna
id = "run_black_script"
kind = "donna.lib.run_script"
goto_on_success = "check_format_script"
goto_on_failure = { id = "fix_black", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run format:donna:black 2>&1
```

## Fix Black Issues

```toml donna
id = "fix_black"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.goto("run_autoflake_script") }}

## Check formatting

```toml donna
id = "check_format_script"
kind = "donna.lib.run_script"
goto_on_success = "run_tach_script"
goto_on_failure = { id = "fix_format", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run check:format 2>&1
```

## Fix formatting issues

```toml donna
id = "fix_format"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.goto("run_autoflake_script") }}

## Run Tach

```toml donna
id = "run_tach_script"
kind = "donna.lib.run_script"
goto_on_success = "check_autoflake_script"
goto_on_failure = { id = "fix_tach", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:tach 2>&1
```

## Fix Tach Issues

```toml donna
id = "fix_tach"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/python/tach.md") }}

{{ donna.lib.goto("run_autoflake_script") }}

## Check unused imports and variables with Autoflake

```toml donna
id = "check_autoflake_script"
kind = "donna.lib.run_script"
goto_on_success = "run_codespell_script"
goto_on_failure = { id = "fix_autoflake", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:autoflake 2>&1
```

## Run Codespell

```toml donna
id = "run_codespell_script"
kind = "donna.lib.run_script"
goto_on_success = "run_flake8_script"
goto_on_failure = { id = "fix_codespell", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run check:spelling 2>&1
```

## Fix Codespell Issues

```toml donna
id = "fix_codespell"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/codespell.md") }}

{{ donna.lib.goto("run_autoflake_script") }}

## Run Flake8

```toml donna
id = "run_flake8_script"
kind = "donna.lib.run_script"
goto_on_success = "run_mypy_script"
goto_on_failure = { id = "fix_flake8", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:flake8 2>&1
```

## Fix Flake8 Issues

```toml donna
id = "fix_flake8"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/python/flake8.md") }}

{{ donna.lib.goto("run_autoflake_script") }}

## Run Mypy

```toml donna
id = "run_mypy_script"
kind = "donna.lib.run_script"
goto_on_success = "run_tests_script"
goto_on_failure = { id = "fix_mypy", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run check:donna:mypy 2>&1
```

## Fix Mypy Issues

```toml donna
id = "fix_mypy"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.include("@/.harness/workflows/polish/python/mypy.md") }}

{{ donna.lib.goto("run_autoflake_script") }}

## Run Tests

```toml donna
id = "run_tests_script"
kind = "donna.lib.run_script"
goto_on_success = "finish"
goto_on_failure = { id = "fix_tests", inputs_from = { output = "stdout" } }
```

```bash donna script
#!/usr/bin/env bash

mise run donna:test 2>&1
```

## Fix Test Issues

```toml donna
id = "fix_tests"
kind = "donna.lib.request_action"

[vars.output]

[contract]
inputs = ["output"]
```

```
{{ donna.lib.task_variable("output") }}
```

{{ donna.lib.goto("run_autoflake_script") }}

## Finish

```toml donna
id = "finish"
kind = "donna.lib.finish"
```

Polishing workflow completed. Report the checks performed, any unavailable checks, and unresolved findings with enough context for the developer to decide the next action.
