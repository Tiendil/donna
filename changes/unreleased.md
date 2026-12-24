
### Migration

- **Workflows** — Give each operation and hint a unique `id` within its workflow. Set it in the section’s `toml donna` block, then run `donna validate --all`.
- **Python extensions** — Update custom sections and directives.
  - Give custom H2 sections an explicit `id` unless their configuration supplies one.
  - Replace `donna.machine.operations.OperationKind` with `donna.machine.primitives.Primitive` as the base class for custom operations.
  - Use `donna.machine.templates.Directive` for directive type checks. `Primitive` now covers only section kinds.
  - For sections without `OperationMeta`, implement `describe_control_flow(self, artifact, section_id)`. Return `Ok(None)` to omit the section or `Ok(SectionFlow(routes=routes))` for a list of `FlowRoute` objects. Import both types from `donna.machine.operations`.
  - When constructing `ArtifactSection` directly, pass `diagram=config.resolve_diagram(title)` with the section’s configuration and rendered heading. `MarkdownSectionMixin` does this automatically.
  - Check a workflow that uses your extension with `donna diagram workflow WORKFLOW`.

### Changes

- Added `donna diagram workflow` to preview paths, child workflows and hints in Mermaid, with variable mappings on the arrows.
- Added `donna diagram session` to show unfinished workflows, pending requests and queued operations in Mermaid.
- Added `--ids` to show operation IDs and file paths for child workflows or session runs.
- Added optional `[diagram]` settings for shapes, notes and labels on sections and choices. Disallowed empty notes and labels.
- Required explicit IDs for operations and hints.
- Disallowed template directives in the `kind` field.
- Made `Primitive.describe_control_flow` list transitions in declaration order by default.
