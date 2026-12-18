### `donna`

Use the development version of Donna through `./bin/donna.sh` from the project root.
Run workflows only when explicitly instructed by the developer, these project instructions, or Donna itself. You MUST run them in those cases.
Donna controls the workflow state and execution order. Follow its instructions and report each action request's result to Donna.
Donna logs significant workflow events to Taskwarrior.

Read `./bin/donna.sh -p llm skill usage` before listing or running workflows for the first time in a session, creating or modifying a workflow, or performing an unfamiliar operation.
Use `./bin/donna.sh -p llm list` to discover the workflows available in the current checkout and session.
Check `./bin/donna.sh -p llm status` before starting a workflow.
Run `./bin/donna.sh -p llm new-session` only when the developer explicitly requests a new Donna session.
