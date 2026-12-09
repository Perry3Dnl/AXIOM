# Public core capabilities and external module integration

Owner-approved architectural direction, 2026-12-09. EXONOMS owns its computational semantics, native execution, hardware selection and platform realization. External ecosystems are optional modules, not foundations of the language or dedicated compiler targets.

## Architecture

Publish reusable core behavior through the existing [Modules V2 system](proposals/modules-v2.md) and [uniform function contracts](FUNCTION_CONTRACTS.md). First-party modules, third-party authors and future integrations consume the same public methods. The underlying [capability registry](../registry/registry.json) remains authoritative; do not duplicate implementations or maintain a parallel API registry. Public contracts specify what an operation does, not its internal representation or instruction sequence. Internal implementations remain under core control. Existing primitive access is not a security sandbox.

Use ordinary hash-pinned module headers, namespaced exports and explicit effects. A schematic future consumer:

```text
state => axiom.app_state#<pin> @AppState
export current() : I !Range @AppState = state.read_slot(0)
```

The actual pin comes from compiler interface discovery. No additional runtime dispatch is implied by an import. Native lowering may inline or call a method directly where valid; unsupported targets must reject explicitly.

## Development track

- **integration.001 — Public core capability modules** (in development): Publish reusable checked core methods through ordinary pinned modules; first-party and third-party consumers use the same public contracts.
- **integration.002 — Public interface discovery and contracts** (planned): Expose domains, failures, effects, precision, ownership and resource rules through existing compiler discovery; keep the registry authoritative.
- **integration.003 — Native lowering of module-qualified methods** (in development): Compile imported public methods to native instructions or direct native calls on supported targets, retaining unused-code elimination and explicit unsupported-target diagnostics.
- **integration.004 — External artifact identity and dependency resolution** (research): Bind reviewed external artifacts and transitive dependencies to module identity; reject substitutions and resolve target realizations at build time.
- **integration.005 — Generic external function connections** (planned): Connect typed module exports to external native implementations with explicit ABI, value conversion, precision and failure contracts; no framework-specific compiler path.
- **integration.006 — Bidirectional events and callbacks** (planned): Provide reusable event and callback connections with ordering, thread affinity, reentrancy, lifetime and cancellation contracts.
- **integration.007 — External resource lifecycle and ownership** (planned): Expose controlled resource acquisition, borrowing, transfer and deterministic release without exposing allocator internals.
- **integration.008 — Shared buffers and graphics resources** (research): Enable safe zero-copy sharing where feasible, with explicit layout, ownership, synchronization and fallback copy contracts; preserve EXONOMS mathematical representations.
- **integration.009 — External authority and failure boundaries** (planned): Enforce declared authority and failure mapping; define native dependency trust and isolation requirements rather than treating module visibility as a sandbox.
- **integration.010 — External package build integration** (planned): Resolve and package only required external components using the existing platform and build architecture; keep dependencies optional and reproducible.
- **integration.011 — Third-party module authoring and verification** (planned): Demonstrate independent module authors consuming public capabilities with pin, contract, rejection, native correctness and resource tests.
- **integration.012 — Flutter ecosystem module** (planned): Integrate Flutter as an optional graphical ecosystem module through generic public connections; validate an EXONOMS-authored application without replacing EXONOMS UI or platform architecture.
- **integration.013 — Cross-ecosystem reuse validation** (planned): Demonstrate the same generic connections with a second independent external library; compare integration effort, execution cost and memory behavior without framework-specific core changes.

The machine-readable source of truth is [development-roadmap.json](development-roadmap.json). The first capability exposure is under review in [PR #187](https://github.com/Perry3Dnl/AXIOM/pull/187); the four modules and 23 exports are not claimed as merged or natively verified. Do not equate existing source pins with foreign binary authentication.

## Flutter as a consumer

Flutter is chosen for its established graphical ecosystem, components and developer familiarity, not to supply cross-platform compatibility. EXONOMS already defines its own platform architecture. Flutter must use the same published methods available to any module author. Add generic capabilities where a real integration reveals a gap; keep Flutter-specific adaptation and dependencies within its optional module and associated build tooling. Preserve the independent EXONOMS UI. The core must not require Flutter, Dart, or any particular external framework. Validate generic reuse with a second independent ecosystem.

## Evidence and boundaries

Preserve exact mathematics, explicit approximation contracts, effects, failures, ownership and resource limits. External native binaries require a trust and authority policy, independently of module visibility. Foreign artifact pinning, native linking, callbacks, shared resources and lifecycle support are development objectives, not verified present capabilities. Verify direct native execution and dependency elimination on applicable targets before claiming support.
