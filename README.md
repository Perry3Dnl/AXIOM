# AXIOM — AI-native programming and execution

AXIOM is an experimental programming and execution system designed primarily for artificial intelligence as the program author, rather than for humans as the primary programmers.

The original target is an AI trained specifically to use AXIOM. Early example-driven experiments reported by the project owner suggest that existing models can also learn enough from examples to generate executable programs without dedicated training. This is preliminary evidence, not a general benchmark.

## Why AXIOM exists

Conventional programming often repeatedly expresses the same implementation details. AXIOM investigates whether an AI can express the required computation directly through precise semantics, reusable capabilities, explicit effects and failures, and machine-oriented execution contracts. Human-readable AXIOM-C is useful for inspection and development, but familiar human programming conventions are not the design objective.

Humans are important as system designers, reviewers, problem owners and validators. AI systems are the intended primary authors of AXIOM programs.

## Design principles

- Express behavior directly in AXIOM; do not silently substitute another language.
- Eliminate unnecessary computation, reuse existing capabilities, compose them, and only then propose new general-purpose capabilities.
- Separate semantic meaning from execution scheduling and physical cost.
- Use exact arithmetic, explicit failure and effect inference, and statically justified recursion where supported.
- Keep platform-specific implementation inside native adapters.
- Distinguish proposed, implemented, executed and independently verified claims.

## Baseline and status

Experimental prototype, not a production language. The source import is complete. Hosted Linux and Windows builds and conformance checks are available; supported devices still depend on the host. Native raw-IPv6 DHMP currently targets Linux.

Start with:
- `docs/AXIOM_Language_Manual_v0_5.md` — language semantics and examples.
- `docs/How_to_Use_AXIOM_v0_1.txt` — AI usage guide.
- `docs/AXIOM_Constitution_v0_3.md` — governing principles (draft).
- `docs/AXIOM_Development_Document_v0_1.txt` — project direction.
- `compiler/` — AXIOM-C compiler, examples and regression tests.
- `axiom_adapter/` — C engine, host, registry, binary format and tests.
- `axiom_memory/` — memory subsystem and tests.

## Run without a C compiler

Use a prebuilt engine and an AXIOM bytecode program (.axiom). No C compiler or
Python is required to run it. The runtime-bundles workflow produces tested
Linux/Windows x86-64 preview archives under its Artifacts section.

See [runtime-only deployment](docs/RUNTIME_ONLY.md) for packages, requirements
and evidence. Human-readable .axc source is checked and compiled to bytecode at
authoring time by the Python AXIOM frontend. It is not translated to C on this path.
The optional C-generating accelerator below is separate.

## Build and test (Linux)

Requires a C compiler, make and Python 3.

```sh
make -C axiom_memory test
make -C axiom_adapter test
env -u DISPLAY python3 compiler/tests/run_tests.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_trace.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_budget.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_describe.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_offers.py "$PWD/axiom_adapter/axiom-host"
```

The manually dispatched Linux workflow (`.github/workflows/axiom-linux.yml`) runs these and the other
language feature suites under `compiler/tests/`.

Native realization (experimental, `docs/NATIVE.md`): `python3 compiler/axnative.py program.axiom -o program.so` translates the program's integer functions to C, and `axiom-host --native ./program.so program.axiom` runs them as machine code with identical results and failures (anything beyond int64 or any failure falls back to the interpreter). Test: `python3 compiler/tests/test_native.py "$PWD/axiom_adapter/axiom-host"`.

`axiom-host --record run.axtrace program.axiom` records every effect of a real run; `--replay run.axtrace` reruns it deterministically without devices. See `axiom_adapter/TRACE.md`. `axiom-host --describe` reports, as JSON, which devices and formats the host offers; see `axiom_adapter/ENVIRONMENT.md`.

`budget({steps: n, cells: m, ms: t}, () -> e)` runs a computation under limits the program chooses; running out is the matchable failure `!Budget`. See `axiom_adapter/BUDGETS.md`.

These headless tests passed in an independent Linux run on 2026-11-30. Screen tests were skipped. This is not a formal admission or proof of engine soundness.

## CI budget

GitHub Actions has a limited project budget. Keep validation meaningful, bounded and manually dispatched or narrowly path-filtered. This project's current execution policy keeps builds/tests on GitHub-hosted runners, not the owner's PC. Runtime packaging uses a two-OS matrix plus a short bytecode-comparison job; archives expire after 14 days. Do not add schedules or paid runners without owner authorization.

