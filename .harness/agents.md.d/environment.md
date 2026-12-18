## Environment

Read and edit repository files on the host. Run code and file searches directly on the host with tools such as `ast-grep` and `rg`.
Run mise on the host for shared harness tasks. Generation uses the host's `python3` and `cog`.
On a fresh checkout, `mise bootstrap repos apply` checks out the harness in `.vendor/shared-harness` using `.harness/config.toml`.

Development commands MUST run in Docker. The following project scripts are explicitly authorized for direct use under the conditions below, as exceptions to the mise restriction on invoking scripts.

- `./bin/dev.sh <command>` runs development tools in Docker, for example `./bin/dev.sh uv run pytest donna/cli/tests`.
- `./bin/dev-tests.sh` runs all Python tests in Docker.
- `./bin/dev-build-containers.sh` builds the development image only after approved Docker or dependency changes.
- `./bin/donna.sh` runs the working-tree Donna CLI on the host to manage workflows.
- `./bin/taskwarior.sh` and `./bin/journal-tail.py` write and read the project journal on the host.
