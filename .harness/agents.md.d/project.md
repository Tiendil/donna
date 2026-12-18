## Project context

Donna is a Python CLI that guides agents through deterministic workflows.
A workflow is a graph of operations. Donna tracks the session and operation stack, runs scripts, renders text, and issues action requests when an operation needs an agent.
The agent performs the requested work and reports the next operation to Donna.

Project behavior and architecture are specified in `specs/`.
Start with `specs/intro.md` and read the relevant specifications before making changes.
Agents MUST NOT create, delete, or significantly change specifications without explicit developer instructions.
When adding, deleting, or significantly changing a specification, update `specs/intro.md` and regenerate `AGENTS.md`.

Follow the specifications and local project patterns. Keep changes scoped to the task.
Implement future or optional behavior only when explicitly requested.
When adding code, tests SHOULD follow `specs/architecture/tests.md`.
When changing entities, errors, warnings, or module layout, agents MUST check the corresponding architecture specifications.
