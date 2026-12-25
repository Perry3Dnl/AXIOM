# Public core capability modules

Owner-approved direction, 2026-12-09. External integrations consume the same ordinary pinned modules as first-party applications. No framework-specific access to core internals.

## First implementation

The bundled modules below expose existing registered app/device operations, using checked exports. They do not implement a second device backend or introduce a runtime dispatcher.

- `axiom.app_state`: `read_slot`, `write_slot`, `read_word`, `write_word`
- `axiom.frame`: `fill_rectangle`, `clear_frame`, `frame_index`
- `axiom.clock`: `milliseconds`, `microseconds`
- `axiom.device`: `sensor_enable`, `sensor_read`, `sensor_status`, `screen_status`, `screen_read`, `file_status`, `file_size`, `file_read`, `file_next`, `file_write`, `file_delete`, `location_status`, `location_enable`, `location_read`

Discover interfaces with `tools/test/build/axcheck --interface axiom.app_state` (or any of the names above). Use the compiler-provided pin in the header and declare exactly the effects of the methods used. For example, the following schematic header requires the actual compiler-provided pin:

```text
state => axiom.app_state#<pin> @AppState
export current() : I !Range @AppState = state.read_slot(0)
```

The registry remains authoritative for underlying domains, failures, effects, ownership, precision and operation identities. These exports are public naming/contract boundaries, not independent implementations. Native availability remains target-dependent; unsupported realizations must fail explicitly. The existing app-state slots and words are app-owned storage, not general allocator handles or shared foreign memory. Integer transport limitations are specific to those existing operations.

## Integration policy

Use existing public methods when they suffice. Add generic registered capabilities only when a real integration requires them; expose them through ordinary modules, with checked contracts. First-party and third-party consumers use identical rules. Do not treat module privacy as a sandbox: existing registered primitives remain callable and native foreign code requires a separate trust/authority policy. Pins identify source/dependencies, not signatures of trusted publishers. Existing pins do not yet bind a foreign binary or registry semantics; external artifact identity and verification must be designed before exposing arbitrary external linking.

No new runtime dispatch layer is required by module imports. Native lowering may inline or call the underlying operation where semantics allow; no zero-overhead claim is made until measured. Do not add a Flutter compiler target or change platform architecture for Flutter.

## Outstanding work

Native verification of module-qualified app calls across supported targets; generic foreign ABI and artifact identity; bidirectional callbacks and event delivery; lifetime/ownership and shared buffers; external failure mapping and authority; build integration. Flutter is a later consumer, not implemented here.

Tests extend the existing Modules V2 suite for discovery, pins, effects and a third-party consumer. Native execution and performance require separate evidence.

## Direct scalar native module lowering

The direct scalar profile now consumes the shared checker's resolved definitions, emitting root definitions and transitively referenced imports only. Unused imported definitions do not require a supported target realization or a buffer. Native scalar type/arity and operation restrictions remain; no interpreted fallback is added. Native execution fixtures exercise public state methods, missing effects, wrong pins, nested dependencies, private helpers and unused exports. Verification pending. External ABI and artifact identity are separate work.
