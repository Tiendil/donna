### `donna`

Use the development version of Donna through `mise run donna:cli -- <arguments>` from the project root.
Run workflows only when explicitly instructed by the developer, these project instructions, or Donna itself. You MUST run them in those cases.
Donna controls the workflow state and execution order. Follow its instructions and report each action request's result to Donna.
When Donna prints a command starting with `donna`, replace that executable with `mise run donna:cli --` and keep its arguments unchanged.
Donna logs significant workflow events to Taskwarrior.

Read `mise run donna:cli -- -p llm skill usage` before listing or running workflows for the first time in a session, creating or modifying a workflow, or performing an unfamiliar operation.
Use `mise run donna:cli -- -p llm list` to discover the workflows available in the current checkout and session.
Check `mise run donna:cli -- -p llm status` before starting a workflow.
Run `mise run donna:cli -- -p llm new-session` only when the developer explicitly requests a new Donna session.
