# Uniform AXIOM function contracts

Status: **binding owner-adopted standard**, effective 2026-12-08. Applies to new
work and existing code. This supersedes conflicting implementation conventions
and older drafts about function validation; it does not change arithmetic meaning.
The repository root `AGENTS.md` is the discovery entry for AI models.
For contracts at a source location, use `python3 compiler/axc.py FILE --at=LINE:COL`.
Its machine-readable answer includes local and imported declarations, inferred
instances and canonical app/device capability contracts; see [CONTEXT.md](CONTEXT.md).

## One function meaning

Every callable has a contract: accepted inputs, produced results, preconditions,
semantic failures, effects, and applicable precision, ownership and resource rules.
An operation's identity is independent of its physical implementation. A platform
may select representations and instructions; it may not reinterpret the contract.

| Rule | Required behavior |
|---|---|
| Domains | Check argument arity and domains, operator domains and declared result domains. B is distinct from I; there are no implicit truthiness or Boolean/integer conversions. |
| Names | Each definition and each parameter within one parameter list has a unique name. Lambda parameters follow the same rule. Existing scope and non-shadowing rules also apply. |
| Local inference | Local definitions may infer result domains, failures and effects. Inference is part of validation, not permission to omit a contract. Fully typed definitions are checked even when unused. Generic locals are validated at every specialization before they may be called; unresolved templates are not executable contracts. |
| Explicit declarations | A declared result, failure set or effect set is a checked upper bound. An implementation may be more precise; it may not exceed its declaration. |
| Public interface | Exports declare every parameter domain and a result domain. Their listed failures and effects are complete; no entries means none. Callers rely on this signature. |
| Failure | Distinguish semantic failures, environmental/resource failures and ordinary values. A sentinel is permitted only as an explicit documented result contract, never as an undocumented substitute for failure. |
| Effects | Infer and propagate observations, shared-state access/mutation, rendering/output and device effects through all calls. Clock reads are observations. Private immutable computation has no effects. |
| Precision | Exact operations stay exact. Approximation, rounding, quantization and supported domains are explicit. Native overflow may not silently wrap or approximate. |
| Memory | State lifetime, ownership and aliasing rules where storage escapes or shared buffers are accessed. Checked buffers are not a license to hide shared state. |
| Realization | ABI limits, unsupported features and finite allocations are target constraints, not new language rules. Reject an unsupported realization explicitly after semantic checking. |
| Reuse | Use an existing operation directly. Add a wrapper only for distinct behavior, a genuine interface boundary or a documented compatibility requirement. |

Source notation remains the current manual's notation. A typical public contract:

```text
export quotient(a:I, b:I) : I !Div0 = a // b
```

Local `quotient(a:I, b:I) = a // b` has the same inferred mathematical contract.
These are not different function models. Neither the source spelling nor the
export boundary requires a runtime wrapper.

## Shared validation and capability registration

The existing checker in `compiler/axc.py`, shared parser and module loader are the
semantic gate. Scalar native lowering must use it too. Do not implement a looser
type checker, ignore `export`, or discard annotations in a target backend.
Native generation must not begin when this gate rejects the source.

Registered app calls carry a complete signature, failures, effects, ownership
and domain/behavior notes in `registry/registry.json`. Generated tables and backend
discovery consume that registry. Permanent operation identities remain stable.
The current app-call transport uses integer arguments/results; this is a specific
ABI contract, not the general AXIOM function grammar or mathematical value limit.
Changes to signatures/effects require rechecking callers and updating declarations
and pinned modules as appropriate. Do not clear an effect to avoid migration.

Shared app capability effects:

| Access | Effect |
|---|---|
| Read app slots or shared buffer | `@AppState` |
| Write app slots or shared buffer | `>AppState` |
| Read the current frame index | `@Frame` |
| Draw or clear the frame | `>Frame` |
| Read monotonic milliseconds/microseconds | `@Clock` |

These describe observations and ordering. They do not automatically grant new OS
permissions or require a runtime layer. Existing device effects retain their names.

## Migration and evidence

Migrate implementations and callers together. Keep negative fixtures that test
rejection. Source fragments are validated in their real composed programs, not as
invented standalone applications. Do not alter a computation merely to satisfy a
missing compiler feature. Every backend entry and positive fixture must either
pass the shared gate or report an explicit unsupported realization.

The self-hosted compiler's full checker remains stage 4 work. Raw bootstrap code
generation is an internal tool, not an alternative admission authority: supported
builds must pass the shared checker before using it. Do not advertise standalone
semantic checker parity until implemented and independently verified.

Record executed checks and remaining gaps. Code or documents bearing the new
standard are not evidence that every external branch or future program conforms.
The executed baseline migration is recorded in
[FUNCTION_CONTRACT_MIGRATION.md](FUNCTION_CONTRACT_MIGRATION.md).
