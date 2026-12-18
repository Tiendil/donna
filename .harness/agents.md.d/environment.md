## Environment

Read and edit repository files on the host. Run code and file searches directly on the host with tools such as `ast-grep` and `rg`.

Run mise on the host. Use the project tasks below for development, workflows and journaling.
Commands that run development tools, formatters, checks or tests MUST run in Docker through the corresponding mise tasks.

- `mise run donna:run -- <command>` runs a command in the development container.
- `mise run donna:uv -- <arguments>` runs uv in the development container.
- `mise run donna:test -- <pytest-arguments>` runs the full suite by default or the selected tests in Docker.
- `mise run docker:build` builds the development image only after approved Docker or dependency changes.

Use `mise run donna:cli -- <arguments>` for the working-tree workflow runner. It runs on the host so workflow steps can invoke Docker and write to the project journal.
The journal tasks and shared harness tasks also run on the host.

On a fresh checkout, `mise bootstrap repos apply` checks out the harness in `.vendor/shared-harness` using `.harness/config.toml`. Generation uses the host's `python3` and `cog`.
