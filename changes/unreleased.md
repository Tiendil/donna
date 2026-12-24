
### Migration

- Add a unique `id` to every operation and hint that omits one. Check the updated workflows with `donna validate --all`.
- Use `donna.machine.templates.Directive` to identify template directives. `donna.machine.primitives.Primitive` now identifies only section kinds.
- Replace `donna.machine.operations.OperationKind` with `donna.machine.primitives.Primitive` as the base for custom operations.
- Override `describe_control_flow` for custom sections without `OperationMeta`. Return `Ok(None)` to omit the section from the control flow.
- Pass `diagram=config.resolve_diagram(title)` when constructing `ArtifactSection` directly. `MarkdownSectionMixin` does this automatically.

### Changes

- Added `donna diagram workflow` for Mermaid diagrams of workflow routes, nested calls, bindings and hints.
- Added `donna diagram session` to show the current stack, pending requests and queued work.
- Added optional `[diagram]` settings for titles, shapes, notes and choice labels, with a one-character minimum for text overrides.
- Made explicit section IDs mandatory for operations and hints.
- Separated section kinds from template directives. Donna now rejects a directive used as a section's `kind` during lookup.
- Made `Primitive` describe operation routes in their declared order by default.
