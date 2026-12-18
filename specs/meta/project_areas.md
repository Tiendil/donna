# Donna specification areas

## Goal of the document

This document describes Donna’s specification areas and how they separate project requirements from implementation details.

## Scope

This specification applies to project-maintained specifications in all of Donna’s subject areas.

## Additional areas

Donna extends the area catalog in `specs/meta/directories.md` with two areas.

- `architecture` — Donna’s internal structure, module responsibilities and implementation constraints.
- `behavior` — Donna’s observable contracts with tool users and library callers.

## Implementation details

Specifications MUST NOT duplicate implementation facts or maintain catalogs that merely mirror code declarations.

**Example:** A CLI specification can list the commands that every implementation must support.
Listing all current command handler classes would repeat information that belongs in the code.

## Behavior and architecture

Behavior specifications MUST describe the guarantees that users and callers can observe.
Dependency choices, module ownership and the allocation of responsibilities between components MUST belong to architecture specifications.
An architecture specification MAY require a concrete interface only when an independently established architectural constraint requires it.

When a requirement combines an observable guarantee with an implementation constraint, the behavior specification MUST retain the guarantee.
The architecture specification MUST state only the independently required constraint without repeating the guarantee.
