# Developer build and test setup

This is implementation documentation, not the AXIOM language definition.
AXIOM programs are authored in AXIOM. The current bootstrap compiler is implemented in Python,
and the existing portable engine and optional native accelerator use C. These are transitional
implementation paths, not the intended AXIOM authoring model. The direct ARM64 backend emits
machine instructions without generating C or requiring the existing engine at execution time.
Self-hosting is still in development. See [native roadmap](../core/native/ROADMAP.md).

## Build from source (Linux)

Requires a C compiler, make and Python 3.

```sh
make -C axiom_adapter
python3 compiler/axc.py compiler/examples/hello.axc -o hello.axiom
./axiom_adapter/axiom-host hello.axiom
```

The readable .axc notation (AXIOM-C) is AXIOM, not the C programming language.
The frontend validates source and emits portable .axiom bytecode.
For running precompiled programs without development tooling, see [runtime-only deployment](RUNTIME_ONLY.md).

## Optional existing native accelerator

```sh
python3 compiler/axnative.py program.axiom -o program.so
./axiom_adapter/axiom-host --native ./program.so program.axiom
```

This existing accelerator generates C for supported functions and relies on the portable engine
for unsupported cases. This is separate from the [direct native compiler](../core/native/arm64/README.md).

## Module inspection

```sh
python3 compiler/axc.py --modules
python3 compiler/axc.py --interface std.stats
```

## Verification

```sh
make -C axiom_memory test
make -C axiom_adapter test
env -u DISPLAY python3 compiler/tests/run_tests.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_native.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_modules_v2.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_budget.py "$PWD/axiom_adapter/axiom-host"
python3 challenges/euler-14/verify.py
```

Other features have dedicated suites in compiler/tests/. Raw networking tests may require
raw-socket permission and the ip tool; display tests need a display.
Independent benchmark references and external test drivers are not AXIOM program implementations.
See [contributing and CI policy](../CONTRIBUTING.md) before running tests on hosted infrastructure.

The original quick-start commands were documented as executed on main on 2026-12-02.
This documentation-only revision does not constitute a fresh build or execution test.
