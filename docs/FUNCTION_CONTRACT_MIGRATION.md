# Function framework migration — 2026-12-08

Authority: the owner adopted [uniform function contracts](FUNCTION_CONTRACTS.md)
and requested migration of existing definitions. AI discovery starts at root
`AGENTS.md`; `CONTRIBUTING.md`, the manual and agent coordination link the standard.

## Enforcement and migration

- The shared parser rejects duplicate parameters in definitions and lambdas.
- The main checker checks explicit local failure/effect declarations as upper
  bounds, retains inference for omitted local declarations and rejects unknown
  effects. Export signature checking and locality are preserved.
- Scalar native generation invokes that same checker before emitting instructions;
  it no longer has a separate effect checker or ignores export/result declarations.
  I, N, U8 and B scalar parameter/result contracts are admitted where supported;
  native entry guards validate N/U8/B values arriving through the platform ABI.
- App state, clock and framebuffer effects and complete capability domain,
  ownership and precision metadata live in the registry. Native and device
  capability arities/effects derive from generated tables, not duplicate inventories.
- Device, quantum and GPU declarations now include their actual transitive
  effects. Buoyancy's reserved-name bindings were renamed without changing physics.
  Ginor's local declared failures now include its inferred Oob possibility.
  The pointer reference uses B consistently. The older step2 example defers a
  failing computation into its handler instead of failing before the call.
- The supported self-host bootstrap entry `core/native/self/compile-checked.sh`
  runs the shared checker before invoking a native generator. Rejected source
  does not invoke that generator or replace an existing output.

## Executed evidence

The baseline main tree contained 104 tracked AXIOM source files. A complete
inventory passed the shared checker: 88 standalone files plus 16 source fragments
checked in their real composed programs. The fragments include the wafer fixtures,
native exact arithmetic, material-point entry, buoyancy, quantum and raster/display
assemblies. The new function-contract fixture is checked and executed separately.

Local verification:

- AXIOM test framework fast tier: run_program and eight manifest fixtures pass.
- Registry validation/generation, 33 module contract checks, 53 module-v2 checks
  and Ginor independent arithmetic/round-trip checks pass.
- 55 native compiler/device/exact/quantum tests pass. Further targeted tests check
  the shared gate and self-host entry. Typed ABI guards run on ARM64 and x64,
  with x64 optimized and reference lowering.
- ARM64/x64 parity: 350 calls, both lowerings, including two ticks of each of the
  three water scenes; values, faults, context, slots and complete buffers agree.
- The nine AXIOM wafer fixtures/demo checks and existing axfacts regressions pass.
- Negative cases cover Boolean/integer misuse, incorrect call domains, missing
  export/result/effect declarations, duplicate parameters, bad explicit local
  failure contracts and invalid unused typed definitions. Semantic rejection
  occurs before any native instructions are emitted.

The active physical-dynamics branch was also checked at revision `b54bb39`:
its twelve composed native fixtures passed the shared checker. An older hard-disk
helper had an unmatched fold parenthesis; the isolated repair passed 44 native
step cases and 1000 independent exact reciprocal-impulse cases. This is format
repair, not a change to the phone solver or an AAM algorithm.

At the newer `5aab9e5` revision, all twelve spatial modules also pass after that
repair. The phone source contained an obsolete duplicate label-function block;
removing the old block while retaining the updated meshfree labels made the
composition valid and passed all 30 native UI frames with drag/release assertions
under the new shared checker. The repairs preserve concurrent solver changes.

## Boundaries

Native feature coverage and arbitrary-precision promotion remain separate work.
The self-hosted compiler has not acquired a full independent checker; its supported
entry uses the shared gate until stage 4 is verified. Source validation does not
establish physical-device or full simulation correctness. External branches must
merge and recheck against the standard; future edits do not inherit a past PASS.

No new Python test runner, interpreted execution path or CI dispatch was added.
