# Segmented prime count to 10^10

The current numbers, with every language and EXONOMS built by axs, are in [../languages](../languages/README.md);
`sieve_test.axc` checks the counts. The tables below are historical (December 2 to 4, the old engine).

Challenge (PR #15): count primes up to 10^9–10^10 with a **segmented** sieve: a fixed window reused
across segments, per-prime offsets carried from segment to segment as a second table, memory O(√n).
Compared with a matched C program. Known values: π(10^9) = 50,847,534, π(10^10) = 455,052,511.

**Status:** target met. With the engine changes described below,
π(10^10) = 455,052,511 in **11.4 s, 2.5 MB** natively, against **9.4 s** for the C bit window of the same
size (**1.22×**) and 8.3 s for C's fastest window (1.38×). Both AXIOM variants are correct: small-n
differential against trial division at many window sizes, interpreted and native; π(10^4..10^10).

## Method (`solver.axc`)

Odd-only: index j is the odd number 2j+1; k = (n−1)//2. `baseprimes(isqrt(n))` finds the odd primes
≤ √n with the existing odd `scatter` sieve. The outer loop is a `fold` over segment numbers whose state
is `{c, o}`: the count so far and the carried offsets (first `(p*p-1)//2`, then `carry` = first index
past the segment). Index 0 (the number 1) is subtracted in segment 0.

- `segbytes(n, span)`: the window is `span` U8 flags. Marking is one constant `scatter` per segment:
  for each base prime, `g` returns the range `o[q]-lo .. hi-lo by p`. The count is the unmarked flags,
  `(hi−lo+1) − sum(t)`. This shape hits the VM's existing fused paths (constant scatter over a range
  into byte storage, byte `sum`).
- `segbits(n, words)`: the window is `words` 64-bit words, kept as halves of 32 bits so every value is a plain
  machine number in axs. Marks are listed per segment (`[j - lo | q, j <- o[q]..hi by p]`), then `scatter`
  writes half `shr(b, 5)` with `bor(v, m[band(b, 31)])`. The count uses a 16-bit population-count table.

`reference.c` is the same algorithm in C (`bits N WORDS` / `bytes N SPAN`): same base sieve, same
carried offsets, window reset with a loop/`memset`, `__builtin_popcountll` for the bit window. No wheel,
no presieve, no AXIOM code.

## Results (this container, Xeon 2.1 GHz, 48 KiB L1d / 2 MiB L2 per core; one run per row at ≥ 10^9)

`segbytes` is written with one 0/1 flag per odd number. The engine stores such a table as bits
(docs/COMPACT_SEQUENCES.md), so it is compared with the C bit window of the same number of odd numbers
(span/64 words). "native" was the former `axiom-host --native` with the `axnative` library, removed under
native-only (#168); these rows are historical, and `direct_arm64.py` makes the current native comparison.

| n | window (odd numbers; bits) | C bits | AXIOM interp | AXIOM native | native / C | RSS native (C) |
|---|---|---:|---:|---:|---:|---:|
| 10^8 | 2^18; 32 KiB | 0.079 s | 0.217 s | 0.133 s | 1.7× | 1.8 MB (1.9) |
| 10^8 | 2^21; 256 KiB | 0.083 s | 0.100 s | 0.090 s | 1.08× | 2.0 MB (1.9) |
| 10^8 | 2^22; 512 KiB | 0.087 s | 0.093 s | 0.083 s | 0.95× | 2.3 MB (2.2) |
| 10^9 | 2^18; 32 KiB | 0.81 s | 4.20 s | 2.39 s | 2.9× | 1.8 MB (1.9) |
| 10^9 | 2^21; 256 KiB | 0.79 s | 1.31 s | 1.10 s | 1.40× | 2.0 MB (1.9) |
| 10^9 | 2^22; 512 KiB | 0.91 s | 1.01 s | 0.86 s | 0.95× | 2.3 MB (2.2) |
| 10^10 | 2^21; 256 KiB | 9.62 s | 20.2 s | 13.4 s | 1.39× | 2.2 MB (2.1) |
| 10^10 | 2^22; 512 KiB | 9.39 s | 15.4 s | **11.4 s** | **1.22×** | 2.5 MB (2.3) |

C's best window here is 32 KiB (8.3 s at 10^10). The C byte window of the same span is slower than both
(14.5 s and 27.5 s at 10^10). `segbits` (explicit words and masks in AXIOM code) stays 300–500× C: every
mark is interpreted; it is kept as the program that shows why the representation belongs in the engine.

Before the engine changes (PR #64, byte slots, no native sequence reads): 39.2 s at 10^10, 2.6× C.

The Python driver that produced these numbers was removed (2026-12-24, EXONOMS only); `../languages/compare.axc` replaces it.

## What changed in the engine, and what is left

1. **Bit slots** (docs/COMPACT_SEQUENCES.md): a constant 0/1 fill stores the table as bits; any other value
   promotes it. The fused constant scatter sets bits, the fused `sum` is a population count. No syntax, no
   opcode, same cells. `AXIOM_VM_NO_BITS=1` is the A/B switch.
2. **Native sequence reads** (the former docs/NATIVE.md (removed under native-only, #168; see Git history), library ABI 3): a loop-free function may take a packed table
   from the interpreter (byte, int64, bit or range; read-only, borrowed) and return a range. Here the
   scatter step `(t, q) -> o[q]-lo .. hi-lo by ps[q]` and `carry` run natively.
3. **Fused loops from the first iteration**: a planned loop is also entered at its test, so each prime's
   handful of writes per segment runs no interpreted iteration.

Left: per (prime, segment) pair the interpreter still runs about 20 instructions (the scatter element loop
and the offsets comprehension) plus two native calls, about 0.3 µs; that is why small windows (32 KiB) stay
at 1.7–2.9× C. A native or fused comprehension over a packed table would remove it.
