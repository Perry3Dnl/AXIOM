# N-Queens: AXIOM against C

How many ways can N queens share an N x N board without attacking each other? Counting them all is a
classic benchmark: the record is Q(27) (TU Dresden on FPGAs, 2016; checked in 2025 on 8 RTX 5090 GPUs in
28 days), and nobody has counted Q(28).

- `nqueens.axc`: two AXIOM solvers. `nqmirror(n)` is the classic bitboard search with the mirror symmetry of
  the first row. `nqsym(n)` uses all 8 symmetries of the board (Takaken's method: only boards that are
  smallest among their rotations and reflections are searched to the end, weighted 2, 4 or 8). It is
  split into independent tasks (first-row choice x second-row choice) and summed with `fold`, which the
  native realization runs on all cores (docs/NATIVE.md, "Parallel realization").
- `reference.c`: the same algorithms in C (`mirror`, `sym`, and `sym-mt` with pthreads over the same tasks).
- `benchmark.py`: builds both, checks every count against the known values, prints best-of-R wall times.

```sh
make -C axiom_adapter
python3 benchmarks/nqueens/benchmark.py 12 14 15 16 17 --runs 3 --threads 4
```

## Results (2026-12-01, Linux cloud sandbox, 4 cores, gcc 13, C with -O3 -march=native, best of 3)

AXIOM times include starting the host and loading the program; every count was checked.

| N | solutions | C mirror | AXIOM mirror | C sym | AXIOM sym | C sym 4T | AXIOM sym 4T |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 12 | 14,200 | 0.003 s | 0.006 s | 0.002 s | 0.003 s | 0.002 s | 0.004 s |
| 14 | 365,596 | 0.085 s | 0.135 s | 0.037 s | 0.077 s | 0.013 s | 0.024 s |
| 15 | 2,279,184 | 0.555 s | 0.864 s | 0.250 s | 0.385 s | 0.061 s | 0.113 s |
| 16 | 14,772,512 | 3.445 s | 4.808 s | 1.664 s | 2.977 s | 0.376 s | 0.691 s |
| 17 | 95,815,104 | 27.285 s | 41.500 s | 11.694 s | 20.752 s | 2.815 s | 5.228 s |

- **Against C, same algorithm:** AXIOM is 1.4-1.5x C with mirror symmetry and 1.8x with all 8 symmetries,
  single-threaded and multi-threaded alike. Before this work (PR #61) the mirror version was 1.8x C at
  N=15 and there was no symmetry version or parallelism.
- **Fastest AXIOM run:** N=17 in 5.2 s, 5.2x faster than AXIOM with mirror only on one thread would be
  without symmetry and threads (41.5 s), and 7.9x faster than single-thread mirror in this table.
- **Where the remaining 1.8x goes:** `nqs` takes 12 parameters (6 of them constant through the search), so
  every recursive call passes 6 on the stack, where the C code reads them from one struct; and the board
  for the symmetry check is kept as 5-bit codes per row (a hash per node). A native-backend pass that
  hoists parameters that never change within a recursion would remove most of the first part.
- **Against the world's best:** far behind in absolute terms, and that is about hardware and algorithm
  depth, not the language. NQueensFAF's GPU solver does N=20 in 5.9 s on one RTX 3080; the 2025 GPU solver
  (arXiv 2511.12009) does N=20 in 3.3 s on one RTX 4090 and N=27 in 28 days on 8 RTX 5090s. Our C reference
  and AXIOM are CPU solvers of the Takaken family on 4 sandbox cores. On CPUs the published numbers are
  in the same range as ours: NQueensFAF's own CPU solver takes 49.9 s for N=18 on one i5-12600K core.
