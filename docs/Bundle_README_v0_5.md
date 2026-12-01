# AXIOM development bundle — v0.5 (30 November 2026)

AXIOM is an experimental programming framework designed by and for language models. You write
**AXIOM-C** (a compact, readable language without loops, if/else or exceptions); the compiler checks
domains, failures, effects and facts by reading, and the engine runs the result.

Status: executable prototype on Linux. Not independently admitted. The Windows build is written but
has never been compiled or run.

## Start here

1. `docs/AXIOM_Language_Manual_v0_5.md` — the language manual. Load it first; it is the reference.
2. `compiler/examples/` — hello, ask_name, form (with JSON saving), gcd, and the manual's examples.
3. Run a program (Linux x86-64, prebuilt engine included):

```sh
python3 compiler/axc.py compiler/examples/form.axc -o form.axiom --review
bin/linux-x86_64/axiom-host form.axiom          # use axiom-host-x11 for screen access
```

`--review` prints, per definition, its result domain, every way it can fail (F) and every effect (E).

## Contents

- `compiler/` — `axc.py` (AXIOM-C → engine binary format 2), `axc_parse.py`, `axc1.py` (legacy format-1
  subset), `examples/`, `tests/run_tests.py` (language tests with expected output).
- `axiom_adapter/` — the engine in C11: `axiom_runtime.c` (format 1 and dispatch), `axiom_vm2.c`
  (format 2: functions, control flow at the execution layer, structured values, failures),
  `axiom_num.c` (exact integers and rationals), `console_host.c` (console, input, files, entropy,
  X11 screen), tests and tools. See `FORMAT.md` and `CAPABILITIES.md`.
- `axiom_memory/` — block memory engine with checked and established reads.
- `bin/linux-x86_64/` — prebuilt engines built from this source: `axiom-host`, `axiom-host-x11`.
- `docs/` — the manual, plus the original development guides (v0.1, historical).

## Build from source

```sh
cd axiom_adapter
make axiom-host            # console, input, files, entropy
make axiom-host-x11        # also screen observation (needs libX11)
make test                  # format-1 runtime tests
python3 ../compiler/tests/run_tests.py ./axiom-host-x11    # language tests (screen test needs Xvfb, see the file)
```

Windows: `axiom_adapter\build_windows.cmd` in an x64 Native Tools prompt (unverified).

## What the language can do today

Exact integers and fractions, text, lists, records, comprehensions, `fold`/`until`, recursion with
proven termination, matches with named failures, function values, randomness (`@Rnd`, `sample`,
`shuffle`), screen reading (`@scr0`), console input (`@In.line`, `@In.secret`), output (`>Out`),
files (`>File[path]`) and JSON (`enc(Json, …)`). Open issues are listed in manual §13.
