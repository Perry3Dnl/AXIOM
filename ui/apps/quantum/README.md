# AXIOM Quantum (demo)

A phone app that shows what AXIOM's exact integer style can do: a small quantum computer
simulator that never rounds. It is a demo, not part of AXIOM's engine. The reusable piece it is
built on, exact numbers with √2, lives in `core/exact/root2.axc`.

- `qsim.axc`: the simulator (registers placed anywhere in the native buffer, up to 15 qubits).
- `quantum.axc`: the app (drawing and touch only).
- `qsim_test.axc` (the simulator against an exact model), `app_test.axc` (the app through its UI
  entries), `check_emulator.axc` (taps and pixels on an Android emulator): checks;
  `.github/workflows/quantum-app.yml` builds the APK and publishes
  `axiom-quantum-preview/AXIOM-Quantum.apk`.

Build (axs, no Python): `sh ui/axui/build.sh --android ui/apps/quantum/quantum.axc OUT.so
--with core/exact/root2.axc --with ui/apps/quantum/qsim.axc --frame 180x320 --package nl.perry3d.axiom.quantum`

It does not make anything faster than ordinary code (simulating n qubits costs 2^n steps); what
it shows is exactness: probabilities like (2+√2)/4 and 121/128, and 1,000 backward-forward round
trips that return the very same integers.

## Why it is exact

The gate set H, X, Y, Z, S, S†, T, T† (with any number of controls), SWAP and measurement is
Clifford+T, which is universal. Every matrix entry in it lies in Z[ω]/√2, ω = e^(iπ/4). So the
simulator stores each amplitude as four integers (a + bω + cω² + dω³) and never uses floats:

- **No 1/√2.** H is applied as (x+y, x−y). The vector is kept *up to a positive scale*: the
  probability of x is |v_x|² / Σ|v|². Both are exact numbers p + q√2 with integer p, q
  (|a+bω+cω²+dω³|² = a²+b²+c²+d² + (ab−ad+cb+cd)√2).
- **Small numbers without rounding.** After an H the whole vector is divided by 2 or by √2
  whenever every coefficient allows it exactly (`q_reduce`), so H·H gives back the very same
  integers.
- **Measurement without square roots.** Measuring a qubit zeroes the other half; no
  renormalisation is needed because the scale is never fixed. Mid-circuit measurement and
  measured qubits as controls (classical feed-forward) are exact too.
- **Exact sampling.** An outcome is chosen by comparing a random number with the exact cumulative
  probability: the sign of A + B√2 is decided exactly (A² vs 2B² with 31-bit limbs).
- **Never a wrong answer.** If numbers would grow past what int64 holds safely (norm above 2^50)
  the gate is refused and the state is left alone. All arithmetic and every buffer access is
  checked by the compiler; there is no unchecked mode.

## API (all values are 64-bit integers)

| Call | Does |
|---|---|
| `q_words(n)` | buffer words a register of n qubits needs (32 + 4·2^n) |
| `q_init(r, n, words)` | set up n qubits (1..15) at word r in \|0…0⟩; 0 when it does not fit |
| `q_basis(r, x)`, `q_seed(r, s)` | set a basis state; seed the random generator |
| `q_gate(r, g, t, m, cm)` | g = 1 H, 2 X, 3 Y, 4 phase ω^m on \|1⟩ (m 4 = Z, 2 = S, 6 = S†, 1 = T, 7 = T†) on qubit t where all qubits in mask cm are 1 |
| `q_swap(r, a, b, cm)` | swap two qubits (controlled: Fredkin) |
| `q_measure(r, t)`, `q_measure_all(r)` | measure and collapse; `q_cbit(r, t)` keeps the result |
| `q_sample(r)` | one shot without collapsing |
| `q_run(r, prog, len)`, `q_run_inverse(r, prog, len)` | run a program of 4-word operations (kind, target, arg, mask: 1-4 as q_gate, 5 swap, 6 measure, 7 reset) or its exact inverse |
| `q_prob_p/q(r, x)`, `q_norm_p/q(r)` | exact probability (p + q√2) / (P + Q√2) |
| `q_exact(r, x, part)` | the same as (a + b√2) / c in lowest terms |
| `q_ppm(r, x)` | probability in millionths, for display |
| `q_coef(r, x, e)`, `q_copy`, `q_same`, `q_refused`, `q_ops` | raw state and bookkeeping |

## Checks

`qsim_test.axc` (EXONOMS, run by axiom-test as a native ARM64 executable): 40 random circuits
against an independent exact Z[w] model, 500 H and T⁸ returning the same integers, programs followed by
their inverse returning exactly to \|0…0⟩, Grover with exactly 1 and 121/128, exact QFT phases,
(2+√2)/4 for H·T·H, sampling, GHZ collapse,
teleportation with mid-circuit measurement, refusals, and registers at any address.

```
sh tools/test/build.sh
tools/test/build/axiom-test ui/apps/quantum/qsim_test.axc
```

## Limits (honest ones)

- Size: 2^n amplitudes of 4 words, n ≤ 15 (the native buffer is at most 147,456 words).
- Gates outside Clifford+T (arbitrary rotation angles) are not exact in Z[ω] and are not offered.
  They can be approximated to any accuracy by Clifford+T sequences.
- Very deep circuits can reach the 2^50 norm limit; the simulator then refuses rather than rounds.
- It runs on one core. The pair updates of one gate are independent, so they are a natural place
  for AXIOM's automatic parallel splitting once the native compilers have it.
