#### Donna validation

After code changes, run `mise run donna:cli -- -p llm run @/workflows/polish.donna.md` whenever the project should be in working order, including between significant implementation steps and before reporting completion.
Use this workflow for formatting, architecture checks, linting, type checking, and tests unless a specific check is required separately.

Edit agent instructions in `.harness/agents.md.d/` and select fragments and Codex roles in `.harness/config.toml`.
After changing harness inputs, run `mise run harness:generate` and inspect the generated `AGENTS.md` and Codex files.
Run `mise run harness:lock:check` and report any differences from the recorded sources.
