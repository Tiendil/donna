
### Migration

- Remove unintended spaces from path arguments and task variable names. Donna now treats them as part of the name.
- Use canonical decimal keys in `goto_on_code`, such as `"2"`, without whitespace, plus signs or leading zeros.
- Check integrations that compare automation output or forwarded journal messages. They may now receive leading or trailing whitespace.

### Changes

- Upgraded `llm-tool-cli` to 0.3.11, switched workflow discovery to project globs, and added support for the global `--cache-dir` option.
- Added `donna skill migrations` for configuration version errors and retained support for version 1 and unversioned configurations.
- Normalized repeated separators in CLI project paths such as `@/workflows//example.donna.md`.
- Stopped trimming rendered Markdown, descriptions and action requests in automation output.
- Limited trimming of journal messages to compact human and LLM output.
