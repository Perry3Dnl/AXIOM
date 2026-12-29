# N-Queens: AXIOM against C

How many ways can N queens share an N x N board without attacking each other? Counting them all is a
classic benchmark: the record is Q(27) (TU Dresden on FPGAs, 2016; checked in 2025 on 8 RTX 5090 GPUs in
28 days), and nobody has counted Q(28).

- `nqueens.axc`: two AXIOM solvers. `nqmirror(n)` is the classic bitboard search with the mirror symmetry of
  the first row. `nqsym(n)` uses all 8 symmetries of the board (Takaken's method: only boards that are
  smallest among their rotations and reflections are searched to the end, weighted 2, 4 or 8). It is
  split into independent tasks (first-row choice x second-row choice) and summed with `fold`, which the
  native realization runs on all cores (the former docs/NATIVE.md (removed under native-only, #168; see Git history), "Parallel realization").
- `reference.c`: the same algorithms in C (`mirror`, `sym`, and `sym-mt` with pthreads over the same tasks).
- `nqueens_test.axc`: all solvers against the published counts.
- Current numbers, EXONOMS built by axs next to C and other languages: [../languages](../languages/README.md).
- `direct_arm64.py`: the same comparison with the old Python-written compiler.

## Results (2026-12-02, Linux cloud sandbox, 4 cores, gcc 13, C with -O3 -march=native, best of 3)

AXIOM times include starting the host and loading the program; every count was checked. This sandbox
ran about 25% slower than on 2026-12-01, so compare ratios, not seconds, with older tables.

> **Historical.** The AXIOM numbers below used the former C-generating accelerator (`axnative.py`,
> `axiom-host --native`), removed under the native-only mandate (#168). Current native comparisons are
> made by `direct_arm64.py` in this folder.


| N | solutions | C mirror | AXIOM mirror | C sym | AXIOM sym | C sym 4T | AXIOM sym 4T |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 14 | 365,596 | 0.106 s | 0.127 s | 0.049 s | 0.081 s | 0.014 s | 0.026 s |
| 15 | 2,279,184 | 0.719 s | 0.821 s | 0.293 s | 0.501 s | 0.076 s | 0.131 s |
| 16 | 14,772,512 | 4.418 s | 5.096 s | 2.030 s | 3.357 s | 0.500 s | 0.861 s |
| 17 | 95,815,104 | 33.322 s | 39.052 s | 14.304 s | 24.109 s | 3.508 s | 6.114 s |

- **Against C, same algorithm:** AXIOM is 1.15x C with mirror symmetry (1.46x before this round) and
  1.65x with all 8 symmetries (1.79x), single-threaded and multi-threaded alike.
- **Where the gap went:** see the former docs/NATIVE.md (removed under native-only, #168; see Git history), "Where the time goes". The generated C was already as good
  as hand-written C carrying the same duties; the cost was the step budget checked at every step and gcc
  not unrolling a recursion that went through a lambda. Both are fixed without changing any count.
- **Where the remaining 1.65x goes (8 symmetries):** the board for the symmetry check (about 8%), and gcc
  not inlining the 12-parameter recursion the way it inlines the C one. The board is a plain sequence
  (`board ++ [b]`), which native code keeps in place like a C array while checking that no value it
  overwrote is still read (the former docs/NATIVE.md (removed under native-only, #168; see Git history), "Sequences built in native code"); that runs at the speed of
  the earlier version that packed it into two words of 5-bit hash codes.
- **Fastest AXIOM run:** N=17 in 6.1 s on 4 threads, 6.4x faster than single-thread AXIOM with mirror
  symmetry only (39.1 s): about 1.6x from the 8 symmetries and 3.9x from the threads.
- **Against the world's best:** far behind in absolute terms, and that is about hardware and algorithm
  depth, not the language. NQueensFAF's GPU solver does N=20 in 5.9 s on one RTX 3080; the 2025 GPU solver
  (arXiv 2511.12009) does N=20 in 3.3 s on one RTX 4090 and N=27 in 28 days on 8 RTX 5090s. Our C reference
  and AXIOM are CPU solvers of the Takaken family on 4 sandbox cores. On CPUs the published numbers are
  in the same range as ours: NQueensFAF's own CPU solver takes 49.9 s for N=18 on one i5-12600K core.
