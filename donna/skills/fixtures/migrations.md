# `donna` Migrations

Donna supports one configuration format, version `1`. There are no earlier Donna configuration versions to migrate. This command prints instructions and leaves your files unchanged.

## Check the configuration

Open the project's `donna.toml` or the file selected by `--config`. Check the top-level `version` before the first table header.

- If `version = 1` or the field is absent, Donna reads the file as version 1. No migration is needed.
- If the value is a string such as `"1"`, confirm that the file follows `donna -p llm skill configuration`, then write the unquoted integer `version = 1`.
- If the version is higher than 1, use a Donna release that supports that format. Keep the file's version intact.
- For any other value, check the file's history to identify its format before editing it. Save a copy before making changes.

After any correction, run `donna -p llm list` to check that Donna can load the project.
