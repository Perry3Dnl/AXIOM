# Segmented prime count to 10^10

Challenge (PR #15): count primes up to 10^9–10^10 with a **segmented** sieve: a fixed window reused
across segments, per-prime offsets carried from segment to segment as a second table, memory O(√n).
Compared with a matched C program. Known values: π(10^9) = 50,847,534, π(10^10) = 455,052,511.

**Status:** both AXIOM variants are correct (small-n differential against trial division at many window
sizes, π(10^4..10^7) in the bounded run; π(10^8), π(10^9) and π(10^10) in the full run). The byte
window reaches π(10^10) in 39 s with 4 MB peak RSS. Neither variant meets the ≤ 1.5× C target yet;
the gaps are measured below and come down to two missing general-purpose pieces. No VM, compiler,
opcode or native change in this directory.

## Method (`solver.axc`)

Odd-only: index j is the odd number 2j+1; k = (n−1)//2. `baseprimes(isqrt(n))` finds the odd primes
≤ √n with the existing odd `scatter` sieve. The outer loop is a `fold` over segment numbers whose state
is `{c, o}`: the count so far and the carried offsets (first `(p*p-1)//2`, then `carry` = first index
past the segment). Index 0 (the number 1) is subtracted in segment 0.

- `segbytes(n, span)`: the window is `span` U8 flags. Marking is one constant `scatter` per segment:
  for each base prime, `g` returns the range `o[q]-lo .. hi-lo by p`. The count is the unmarked flags,
  `(hi−lo+1) − sum(t)`. This shape hits the VM's existing fused paths (constant scatter over a range
  into byte storage, byte `sum`).
- `segbits(n, words)`: the window is `words` 64-bit words. Marks are listed per segment
  (`[j - lo | q, j <- o[q]..hi by p]`), then `scatter` writes word `shr(b, 6)` with
  `bor(v, m[band(b, 63)])`; mask 63 is −2^63 (infinite two's complement keeps every word in int64).
  The count uses a 16-bit population-count table.

`reference.c` is the same algorithm in C (`bits N WORDS` / `bytes N SPAN`): same base sieve, same
carried offsets, window reset with a loop/`memset`, `__builtin_popcountll` for the bit window. No wheel,
no presieve, no AXIOM code.

## Results (this container: Xeon 2.1 GHz, 48 KiB L1d / 2 MiB L2 per core; single run per row at ≥ 10^9)

| n | window | C | AXIOM | ratio | RSS AXIOM (C) |
|---|---|---:|---:|---:|---:|
| 10^7 | bits, 4096 words (32 KiB) | 0.011 s | 4.52 s | 410× | 5.7 MB (1.9) |
| 10^8 | bits, 4096 words | 0.085 s | 49.4 s | 580× | 6.0 MB (1.9) |
| 10^9 | bits, 4096 words | 1.02 s | — | | (1.9) |
| 10^10 | bits, 4096 words | 10.5 s | — | | (1.8) |
| 10^7 | bytes, 256 KiB | 0.013 s | 0.025 s | 1.9× | 2.0 MB (2.0) |
| 10^8 | bytes, 256 KiB | 0.096 s | 0.336 s | 3.5× | 2.1 MB (2.0) |
| 10^9 | bytes, 256 KiB | 1.00 s | 6.62 s | 6.6× | 2.1 MB (2.0) |
| 10^7 | bytes, 2 MiB | 0.016 s | 0.025 s | 1.6× | 3.8 MB (3.8) |
| 10^8 | bytes, 2 MiB | 0.134 s | 0.201 s | 1.5× | 3.9 MB (3.8) |
| 10^9 | bytes, 2 MiB | 1.43 s | 2.48 s | 1.7× | 3.9 MB (3.8) |
| 10^10 | bytes, 2 MiB | 15.1 s | **39.2 s** | 2.6× | 4.2 MB (3.8) |

Every row's answer matches the known π(n). Memory is O(√n) in both languages (window + base primes +
offsets). Reproduce: `python3 benchmarks/segmented-sieve/benchmark.py` (bounded, about 1 min);
`--full` adds 10^8–10^9; `--full --1e10` adds 10^10 (about 2 min more for C and the byte window).

## Where the time goes, and what is missing

1. **Per prime, per segment work is interpreted.** The marking writes are fused, but `g` (index `o[q]`
   and `ps[q]`, build the range) and `carry` run as bytecode once per (prime, segment) pair: about
   0.4–1 µs each. At 10^9 with a 256 KiB window that is 3,401 × 1,908 ≈ 6.5 M pairs, most of the 6.6 s;
   the 2 MiB window cuts the pairs 8× and the ratio from 6.6× to 1.7×. At 10^10, 9,592 primes × 2,385
   segments = 23 M pairs. `axnative` cannot take these functions because they read sequences
   ("uses SEQ" / "indexing" in `--report`). **Missing: native realization of read-only `IDX`/`LEN` on
   int64 and byte sequences** (a borrowed table, bounds checked, bail on anything else). General: every
   table-driven inner function (DP, union-find, this) needs it.
2. **No packed bit storage.** A bit window written in AXIOM today has to compute word and mask per mark
   in bytecode (`segbits`, 400–580× C): scatter's `f` sees `(old, x)`, not the index, so marks must be
   materialized as a list and each one takes a `g` call returning `[shr(b, 6)]`. **Missing: a 1-bit
   physical representation for sequences whose values are 0/1**, beside the existing U8 / int64 / range
   storage (docs/COMPACT_SEQUENCES.md): no syntax, no opcode, meaning unchanged. Then `segbytes`
   *is* the bit-packed sieve: the fused constant scatter sets bits, the fused `sum` becomes a popcount,
   and the window is 8× smaller (256 KiB → 32 KiB, L1-sized), which is what the C bit window gains.
3. Smaller: a `popcount` builtin only matters if 2 is not done. The window is rebuilt per segment
   (`[0 | i <- 0..span-1]`, bulk fill into a freed block of the same size); RSS shows no growth, so an
   explicit in-place reset is not needed now.

With 1 and 2, the remaining per-pair work would be native and the marking a fused bit loop, which is the
C program's structure; that is the path to ≤ 1.5×. They are proposals for review on #15, not changes here.
