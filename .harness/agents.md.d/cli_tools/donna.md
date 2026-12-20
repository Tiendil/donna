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
