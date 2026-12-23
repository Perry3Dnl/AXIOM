# Registry generator

`tools/gen_registry.axc` is the native EXONOMS generator for the tables derived from
`registry/registry.json`. Change the JSON and regenerate; never edit the generated files by hand.

## Running it

Run it from the repository root: it reads `registry/registry.json` by that relative path.

    tools/gen_registry.axc            # rewrite the generated files
    tools/gen_registry.axc --check    # exit 0 when they are current, 1 when stale

`--check` writes nothing; it prints `registry: stale generated files: <paths>` and exits 1 when any
generated file differs from what the registry produces. Any other argument, malformed JSON, or a
registry that fails validation is refused with exit 1. `--check` is the gate a test or CI job runs.

## Building it

The generator is an ordinary checked AXIOM program:

    axcheck tools/gen_registry.axc
    printf 'tools/gen_registry.axc\ngen_registry\n' | tools/test/build/axs1   # after: sh tools/test/build.sh
    chmod +x gen_registry

The native compiler writes the executable without the execute bit, so mark it executable before
running it; run the ELF under `qemu-aarch64` when the host is not ARM64.

## Files it writes and checks

| File | Contents |
|---|---|
| `axiom_adapter/axiom_registry.h` | C header: operand specs, opcode and failure codes, service `_Static_assert`s, app-call codes |
| `compiler/axc_registry.py` | Python tables (`OPS`, `REPS`, `SYSTEMS`, ...) plus `REGISTRY_DIGEST` |
| `registry/REGISTRY.md` | readable numbering: opcodes, failures, representations, devices, services, app calls, forms |

`REGISTRY_DIGEST` is the SHA-256 of the numbering alone (opcodes, failures, failure base, codes);
evidence, flow notes and prose such as the registry's `about` line are not part of it. It is
recorded in a compiled program's annex, and `tools/flow.py` compares a program's digest with it.

## Validation

The generator refuses a registry that fails validation: opcode codes not strictly increasing,
failure codes outside 1..user_failure_base-1 or above the number of failures, duplicate builtin
names, an unknown effect or failure name, a bad operand signature or arity, a service without a
`c_name`, or a form/app contract whose signature does not match its name, arity and effects.
Malformed JSON or an unexpected argument is refused too. Every refusal exits 1.
