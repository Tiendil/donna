# Python result-based error architecture

## Goal of the document

This document describes the representation and propagation of expected failures through typed results, separately from raised internal exceptions.

## Scope

This specification applies to Python code in explicitly identified scopes of a project that adopt result-based failure handling.
Concrete result libraries and protocol-specific reporting are out of scope.

## Failure interfaces

Projects adopting this architecture MUST follow the [error handling conventions](../programming/errors.md) in the same scope.

Project-controlled operation interfaces that can report expected failures to their callers MUST return typed results that distinguish success values from typed error data.
An operation MUST NOT expose an expected failure through both an error result and a separate raised-exception channel.
Operations that have no expected failure outcomes MAY return ordinary values.
Callbacks and interchangeable components that can report expected failures MUST expose result-aware interfaces, except at the boundaries described below.

A Python or dependency protocol MAY require a callback or validation hook to return ordinary values and raise exceptions.
A project MAY also explicitly define a narrow local helper interface that returns ordinary values and uses exceptions for evaluation failures.
Result-returning callers MUST recover expected failures from these interfaces at the boundary defined by the contract.
Compositions of such helpers MUST NOT treat evaluation failures as ordinary negative outcomes unless the operation's contract explicitly defines that recovery.
These exceptions to the result-returning interface convention MUST NOT introduce a second failure channel into a public result-returning operation.

## Error values and internal exceptions

Expected failures MUST be represented by typed error data in the failure branch.
Expected error values MUST NOT inherit from `BaseException`.
Expected error values SHOULD use a shared error-value base or an explicitly typed family of error types.
Each distinct expected failure case SHOULD have its own type where callers need to handle it separately.

Internal failures MUST be raised rather than returned as expected error data.
Project-defined internal exception types MUST derive from a common internal exception root derived from `Exception`.
Production code SHOULD use that hierarchy when explicitly raising an internal failure, except where a documented Python or dependency protocol requires another exception type.
Internal exceptions and expected error values MUST NOT share a project-defined error base.
A project MAY use shared error-value and internal-exception foundations supplied by a dependency.
Internal exceptions MUST NOT implement the expected-error diagnostic interface.
Impossible states that require explicit failure handling SHOULD raise an internal exception.

A `NotImplementedError` used as a temporary implementation placeholder SHOULD be replaced before the operation is considered implemented.

## Result propagation

Callers MUST handle or propagate failed results according to their interface contracts.
When propagation contracts are compatible, code SHOULD preserve the original failed result or its error payload without unnecessary wrapping.
Independent validation failures SHOULD be collected in one result when they can be checked together and the failure representation supports it.
Code SHOULD NOT duplicate operations solely to provide different failure-handling mechanisms.

Code MAY use technical propagation exceptions to carry expected error values through result composition or the ordinary-value interfaces defined above.
Such exceptions MUST preserve the typed error payload and be recovered into a failed result at the appropriate result boundary.
Recovery MUST handle only the intended propagation exceptions and MUST NOT convert unrelated internal or malformed propagation failures into expected errors.
A recovery scope MUST enclose execution of fallible work, including work deferred through an iterator or callback, rather than merely its creation.

## External-input and dependency boundaries

Code that calls external systems or validates external input MUST convert expected low-level failures into error results or contract-defined warnings at the nearest boundary that can provide useful context.
The same rule applies to validation errors raised by framework-required callbacks.
Raw external-input validation failures MUST NOT escape high-level operation interfaces.
Unexpected dependency or runtime failures MAY propagate as exceptions and MUST NOT become expected errors merely because the caller recognizes their exception types.
