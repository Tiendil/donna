#### Donna validation

Run Polish only during final validation.
If the changes can affect Polish itself or the application code, tests or checks it covers, you MUST run `mise run donna:cli -- -p llm run @/workflows/polish.donna.md` to successful completion.
This includes changes to dependencies or configuration that affect those checks.

Edit agent instructions in `.harness/agents.md.d/` and select fragments and Codex roles in `.harness/config.toml`.
After changing harness inputs, run `mise run harness:generate` and inspect the generated `AGENTS.md` and Codex files.
Run `mise run harness:lock:check` and report any differences from the recorded sources.
