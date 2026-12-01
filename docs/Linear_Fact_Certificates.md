# Linear-fact certificates

Status: implemented and executed locally (2026-12-01). Not yet independently verified by a second reviewer.

## What it is

The checker (`compiler/axc.py`) discharges linear obligations (no `!Div0`, no `!Oob`, no `!Range`,
`need` conditions, call preconditions, recursion measures, range steps, `I` refined to `N`) with
Fourier–Motzkin elimination over the facts in scope. It now records, for every obligation it
discharges, a Farkas certificate: non-negative multipliers over the hypotheses and the negated goal
whose sum has no atoms left and a negative constant.

    python3 compiler/axc.py prog.axc -o prog.axiom --certs=prog.certs.json
    python3 compiler/lincert_verify.py prog.certs.json        # exit 0 only if every obligation re-checks

`compiler/lincert_verify.py` is about 100 lines, imports only `json`, `sys` and `fractions`, and shares
no code with the checker. Writing certificates does not change the compiled program (tested).

Each verified obligation is classed as:

| class | meaning |
|---|---|
| `const` | goal has no atoms; checked directly |
| `rational` | goal follows from the hypotheses over the rationals |
| `integrality` | the last step also needs the atoms to be integers (integer rounding of `t > -1` to `t >= 0`) |
| `vacuous` | the hypotheses contradict each other; the goal holds only because that code is unreachable |
| `hyp` | a `!= 0` goal that is literally (±) a `!= 0` hypothesis |

Current examples: 236 obligations across 14 programs, all verify (const 57, rational 175, hyp 4;
none needed integrality in the last step, none vacuous).

Tests: `python3 compiler/tests/test_lincert.py` (about 5 s, no engine, no GitHub Actions). Covers all
examples, and rejection of negative multipliers, dropped hypotheses, altered goals, altered
hypotheses, over-claimed bounds, rounding on non-integer targets, wrong sides, floats, unknown methods.

## What a certificate does and does not establish

A verified certificate says: *the listed hypotheses imply the listed goal.* It does not say:

1. **That the hypotheses are true.** They come from types (`N >= 0`, `U8 <= 255`), conditions
   (`need`, `if`/`and`/`or`, match arms), bindings (`x = e` gives `x - e = 0`), and derived facts. Each
   hypothesis carries an `origin` (the checker function that added it), informational only.
2. **That the goal is the obligation the program needed.** The checker's call site decides what to
   ask (e.g. `len - i - 1 >= 0` for an index). The `site` field (function:line) is informational only.

## Places where the checker relies on more than the certificate shows

Found while doing this work; none is a demonstrated unsoundness, each is an unchecked step.

1. **Integer reasoning lives in the hypotheses.** `x > y` is stored as `x - y - 1 >= 0`
   (`cond_facts`), `l >= 0` with `l != 0` becomes `l - 1 >= 0` (`add_ne`, origin `ne-strengthen`),
   and `a % b` gets `0 <= m <= |b| - 1` (`x_bin`). These are correct only because every atom is an
   integer. That is why every last step on the examples is `rational`: the integrality is used one
   step earlier, where nothing checks it.
2. **Atoms are opaque names.** `x*y` (both non-constant) is a fresh atom `('mul', x, y)`; `a % b` is
   `('mod', key(a), key(b))`; `len(xs)` and screen dimensions are atoms too. Their facts (`W*H >= 0`,
   remainder bounds, `len >= 0`) are axioms of the checker, not derived. Atom identity relies on
   `Lin.key()` and the binding counter being collision-free.
3. **Facts cross into lifted lambdas** (`lift`, `call_lifted` use the defining scope's facts). This is
   right only while bindings are immutable, which the language currently guarantees.
4. **Range generators** give `lo <= x <= hi` for the element of any `lo..hi` source, including
   stepped ranges. This relies on the engine's `RANGE` being inclusive of `hi` and never overshooting.
5. **Fourier–Motzkin is incomplete by design** (40 rounds, 600 rows): it may fail to prove a true
   fact, which only adds a runtime check or a failure to `F`. Before this change, which atom to
   eliminate on a tie depended on set iteration order, i.e. on Python's hash seed. No example changed
   across six seeds, but near the caps the verdict could have differed between runs. The tie is now
   broken deterministically (by `repr`), and output on every example is byte-identical to before.

## Not in scope

Hypothesis provenance (a proof DAG linking each fact to the type, condition or earlier certificate
it came from) would close points 1 and 2. That extends the proof system and was left out on purpose.
