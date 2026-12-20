
### Migration

- Finish all workflows, including suspended ones, before upgrading. Check that `donna status` shows zero tasks. The new session format requires `task_id` on pending requests and cannot load tasks or work units saved with `context`.
- Pass `task_id=task.id` to `ActionRequest.build` or `ActionRequest` in custom operations.
- Use `state.has_work()` to check for queued work on the active task. Use `len(state.work_units)` for the total across all tasks.
  - Use `donna.runtime.sessions.complete_action_request(request_id, next_operation_id, inputs)` to validate the transition, save the completion and continue only if the issuing task is active. Map each supplied `VariableName` to text. Pass `{}` when supplying no inputs.
  - If you call `MutableState.complete_action_request` directly, pass the same three arguments with the machine caches, output and execution context bound. Handle its `Result[TaskId]`, save the updated state and check `state.is_task_active(task_id)` before continuing execution.
  - When building a `SessionStateCell` directly, pass `can_continue=state.has_work()`.
- When running Donna outside the CLI, bind the execution context alongside the machine caches and output. Import `ExecutionContext` and `execution_context` from `donna.machine.context` and wrap the invocation in `with execution_context.scope(ExecutionContext()):`.
  - Donna sets the task ID during workflow execution and request completion. For direct journal calls or changes you apply yourself, use `with active_task_scope(state):` from `donna.runtime.sessions`. Pass the saved `ConsistentState` and enter a new scope after saving a task change.
- Supply every workflow input that has no default, even if the first operation never reads it. Use `donna run WORKFLOW --var NAME=VALUE`, repeating `--var` for each input.
- Check the selected operation's `contract.inputs` when completing an action request. Use `--var NAME=VALUE` for every unassigned workflow input and each local input without a default.
- Import `LocalVariableShadowsWorkflowVariable` and `UndeclaredOperationInput` from `donna.machine.errors` in Python code that handles these validation errors.
- Call `donna.runtime.sessions.start_workflow(artifact_id, inputs)` with a mapping from `VariableName` to text. Pass `{}` when supplying no inputs.
- If you provide a custom artifact cache, implement `load_section_for_view(section_id: ArtifactSectionId) -> Result[ArtifactSection]`.
  - Split the full ID with `split_artifact_section_id` from `donna.domain.artifact_ids`. Load the artifact with `load_for_view(parts.artifact_id)`, then pass the local ID to `artifact.get_section(parts.section_id)`. Propagate errors from both calls unchanged.
- In Python, read `.id` and `.inputs_from` on a configured workflow `start_operation_id` or `donna.lib.output` `next_operation_id`. Even a bare id becomes an `AutomaticTransition` with an empty mapping.
- Replace `ChangeAddTask` with `ChangeStartWorkflow(primary_section_id=primary_section_id, inputs=inputs)` from `donna.machine.changes`. Build the full ID of the validated workflow's primary section with `artifact_section_id(workflow.id, primary.id)` from `donna.domain.artifact_ids`. Pass only supplied inputs, mapped from `VariableName` to matching `VariableValue` objects. The machine reads defaults from the artifact cache when it starts the task.
  - To validate the workflow and its inputs, load the artifact with `caches.get().artifacts.load_for_view(artifact_id)` so the render mode matches startup. Pass the loaded `Artifact` and text or typed inputs to `prepare_workflow_start(workflow, inputs)` from `donna.machine.operations`. Handle the returned `Result[ChangeStartWorkflow]`.
  - Include the change in the list your operation returns. For direct state calls, `MutableState.start_workflow(primary_section_id, inputs)` takes the same validated arguments as the change and returns `None`.
  - When applying changes directly, use `@unwrap_to_error` from `llm_tool_cli.core.result` on the enclosing function returning `Result` to propagate lookup and journal failures.
- For invalid entry targets, check for `donna.workflows.invalid_transition_destination` with `field = "start_operation_id"`. This replaces the separate missing-section and `donna.workflows.wrong_start_operation` errors for a missing target.
- Replace `task.context` and `unit.context` with `task.variables` and `unit.variables` in Python operations and directives. Use `VariableName` from `donna.domain.ids` as the key.
  - In directives, look up the name on the current work unit first, then on the task, when available. Use `variables.get(name)` and handle missing assignments before reading `.value` because Donna renders the whole workflow.
  - Wrap parsed values with their type, for example `VariableValue.from_builtin(StringType, text)`. Import `VariableValue` from `donna.domain.entities` and `StringType` from `donna.domain.variable_types`.
  - Pass `variables` to `WorkUnit.build` and `ChangeAddWorkUnit`. Replace `ChangeSetTaskContext` with `ChangeSetTaskVariable`, rename `key` to `name` and pass the wrapped `value`.
  - Pass wrapped values in both `extra_sources` and `workflow_updates` to `prepare_transition`. Keep passing type names in `extra_sources` to `validate_transition`.
- Convert `json`, `yaml` and `yml` section configs in workflows and templates to TOML. Use `toml donna` or `toml donna config` fences with settings such as `id = "review"`.
- Update custom Python directives to read `context.artifact_id` and `context.render_context.primary_mode`.
  - Access `current_task` and `current_work_unit` on `context.render_context`. Pass template variables as positional directive arguments.
  - For direct calls, import `DirectiveContext` from `donna.machine.templates_context` and pass `DirectiveContext(artifact_id=artifact_id, render_context=render_context)` as the first argument to `apply_directive`.

### Changes

- Added repeatable `--var NAME=VALUE` assignments to `complete-action-request`. Donna now checks the selected operation's inputs and initializes its local defaults before completing the request.
- Made `ExecutionContext` the source of the task, work unit and operation IDs in journal entries.
- Fixed `complete-action-request` queuing a suspended workflow's next operation on the active workflow. Donna now records completion for the issuing task and runs its next operation when that workflow resumes.
- Added `can_continue` to session summaries to show whether the active workflow has queued work. The `queued_work_units` count still includes suspended workflows.
- Added repeatable `--var NAME=VALUE` options to `donna run`. Donna now checks all startup inputs before creating a task and leaves the session unchanged on rejection.
- Added `inputs_from` to `start_operation_id`. Donna now initializes workflow defaults at task creation and checks the first operation's inputs even when the workflow omits `start_operation_id`.
- Added `inputs_from` bindings to `donna.lib.output` transitions. Donna now checks the next operation's inputs and initializes its local defaults even when `next_operation_id` is a bare id.
- Fixed session reloads converting `decimal`, `date` and `datetime` variables to strings. Donna now saves each assigned value with its type.
- Fixed shell quoting in commands generated by `goto` when configuration or workflow paths contain apostrophes.
- Fixed a bug in `complete-action-request` that allowed transitions to another workflow with a matching section ID.
- Fixed error reporting for malformed section configuration. Donna now identifies the workflow file, section and reason.
- Restricted artifact section configuration to TOML and removed the PyYAML runtime dependency.
- Changed Python string formatting of `SectionLevel.h1` and `SectionLevel.h2` to produce `h1` and `h2`.
- Fixed `donna.lib.finish` rejecting an explicit `fsm_mode = "final"`.
- Changed `FsmMode` members to compare equal to their string values and use those values in Python string formatting.
- Updated `llm-tool-cli` to 0.3.12 and used its validation helper to preserve field paths and suggested fixes for invalid section IDs and task variable names.
- Replaced the Jinja mapping passed to directives with a typed `DirectiveContext` and added guidance for macros and includes that omit the calling context.
