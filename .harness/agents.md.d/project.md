## Project context

Donna is a Python CLI that guides agents through deterministic workflows.

The Specifications section below lists the documents in `specs/` that define Donna’s behavior and architecture.
Agents MUST read the relevant specifications before making changes.
Agents MUST NOT create, delete, or significantly change specifications without explicit developer instructions.
After adding, deleting, or significantly changing a specification, run `mise run harness:generate` to refresh the index in `AGENTS.md`.

The specifications in `llm-tool-cli` own the generic contracts for the following areas.

- Configuration.
- Paths.
- Globs.
- Output.

Donna’s specifications define how those contracts apply to Donna and describe its tool-specific behavior.

Follow the specifications and local project patterns. Keep changes scoped to the task.
Implement future or optional behavior only when explicitly requested.
When adding code, tests SHOULD follow `specs/architecture/tests.md`.
When changing entities, errors, warnings, or module layout, agents MUST check the corresponding architecture specifications.
