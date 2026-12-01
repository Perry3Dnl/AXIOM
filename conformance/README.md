# Conformance cases

`cases.json` is a language-neutral list of AXIOM-C programs with the result the manual says they must have. The idea comes from Perry's Unclaimable `conformance/cases.json`: one file of cases that any implementation can be checked against, whatever language it is written in.

```sh
make -C axiom_adapter axiom-host
python3 conformance/run_conformance.py axiom_adapter/axiom-host          # all cases
python3 conformance/run_conformance.py axiom_adapter/axiom-host hex2     # selected ids
```

Rules for adding a case:

- Derive `expect` by reading the manual section in `manual`, never by recording what the implementation prints. If the implementation disagrees, that is a finding: either fix it or add `known_divergence` with the reason. The runner reports XFAIL, and fails with XPASS once the divergence is fixed, so the note gets removed.
- `expect.status` is `ok` (exact `stdout`, exit 0), `failed` (`main` ends with `issue`; `stdout` is what was printed before it) or `compile_error`.
- Prefer one behaviour per case, with an id that names it.
- No host-dependent effects (screen, input, network, entropy). Those stay in `compiler/tests/`.

Findings from the first run (2026-12-01):

- `mean([])` was rejected by `axc` ("prelude: '+' expects numbers, got N and Any"), although manual section 1 types `[]` as `Seq[T]` for any T. Fixed on 2026-12-01: arithmetic on an element of unknown type is treated like a not-yet-known recursive result. The same fix lets a comprehension over recursive calls be summed.
- The manual's binding-strength table (section 3) does not list `as`. `axc` binds it tighter than `/`, so `1/2 as I` means `1/(2 as I)` and prints `1/2`. The cases use parentheses. The manual should state the binding strength of `as`.
