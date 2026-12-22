# `donna` Migrations

This command prints guidance and leaves your files unchanged.

## Check the configuration version

1. Open the project's `donna.toml` or the file selected by `--config`. Read the top-level `version` before the first table. An omitted field means `version = 1`.
2. Run `donna -p llm skill configuration` to find the configuration version this release supports. The `donna -p llm version` command reports the package release.
3. Compare the file's configuration version with the supported version.

## Available migration steps

1. **Version 1 → 2** — `donna -p llm skill migration-1-to-2` (includes workflows and templates from Donna 0.5.4).

- **Same version** — No configuration migration is needed.
- **Older version** — Follow the steps in order, starting with your file's version. Stop if a required migration step is unavailable.
- **Newer version** — Stop and use a Donna release that supports the file. Keep its version intact.
- **Invalid or unknown version** — Check the file's history to confirm the intended format before editing. If you cannot establish it, ask the developer.

## Verify the migration

Before editing, save a recoverable copy that includes any uncommitted changes. Note which workflows the project should discover and which directories it uses for sessions and templates.

After editing, check that the project still uses those directories. Run `donna -p llm list` and compare the results with the expected workflows. Run `donna -p llm validate --all` to validate the discovered workflows. If you selected a file with `--config PATH`, keep that option before each subcommand.
