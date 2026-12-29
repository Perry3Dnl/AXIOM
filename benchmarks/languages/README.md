# EXONOMS against other languages

Same-worker comparison of EXONOMS (AXIOM compiled straight to ARM64) and EAM against
C, Rust, Go, Java, JavaScript (Node.js) and Python, used by the public benchmark page.

Every language runs the **same algorithm** as the C references the other benchmark
folders already use. The ports change only what the language forces:

| Workload | C reference | Notes on ports |
|---|---|---|
| Segmented prime count, byte and bit window | `../segmented-sieve/reference.c` | JavaScript uses 32-bit words for the bit window (same 4 KiB window, no 64-bit integers). |
| N-Queens, eight-way symmetry, one thread | `../nqueens/reference.c` (`sym`) | JavaScript boards are 32-bit integers (N <= 30). |
| Exact integer matrix product | `../matrix-product/reference.c` | JavaScript uses doubles, exact here (every value < 2^53). `C (factored)` is the same C program contracting the factors first, the fair partner for EAM. |

Python is plain CPython loops, standard library only, so it measures the language and
not NumPy or other C helpers.

Builds: C `cc -O3 -march=native`, Rust `rustc -C opt-level=3 -C target-cpu=native`,
Go `go build`, Java `javac` and the default JVM, Node.js and CPython as installed.

## Blood

[Blood](https://github.com/anomalyco/blood) (0.0.25, early pre-alpha, native code through LLVM) is compared by
`compare.axc`, the runner written in EXONOMS, in the workflow's `blood` job, with C and Rust on the
same worker as yardsticks. `reference.blood` is the same port as `reference.rs`: same algorithms and
data layout, no `unsafe`, no FFI.

- Build: `blood build --release` for this machine's CPU, with Blood's own defaults: LLVM `-O3`, and overflow
  and bounds checks on. Rust `-O` checks bounds but not overflow; C checks neither.
- `EXONOMS` is the same algorithm as the others. `EXONOMS + EAM` is a different mathematical method (for
  the matrix, compare it with `C (factored)`), so it says nothing about how fast the compiled code is.
- Blood is installed from its release archive at a pinned SHA-256, not with its install script.

### Result, 2026-12-28

Best of five runs in milliseconds, all on one ARM64 worker (Neoverse-N2); every run is in `RESULTS-BLOOD.json`.

Same algorithm in every language:

| Workload | EXONOMS (axs) | Blood | Rust | C |
|---|---:|---:|---:|---:|
| Primes to 10^8, byte window | 1,916 | 76.8 | 59.4 | 57.1 |
| Primes to 10^8, bit window | 3,307 | 102.4 | 82.6 | 80.2 |
| Primes to 10^10, byte window | over 120,000 | 10,759 | 8,408 | 7,875 |
| Primes to 10^10, bit window | over 120,000 | 13,351 | 10,808 | 10,448 |
| 14 queens | 511 | 40.0 | 40.3 | 32.2 |
| 16 queens | 21,078 | 1,492 | 1,505 | 1,192 |
| 17 queens | over 120,000 | 10,315 | 10,404 | 8,581 |
| Matrix 512 x 512 | 1,000 | 129.8 | 46.8 | 46.7 |
| Matrix 1024 x 1024 | 7,816 | 999 | 342 | 341 |

A different mathematical method (EAM) against the same Blood programs, which do not use that method:

| Workload | EXONOMS + EAM | Blood |
|---|---:|---:|
| Primes to 10^8, byte window | 30.0 | 76.8 |
| Primes to 10^10, byte window | 818 | 10,759 |
| 16 queens (EAM brings nothing here) | 21,176 | 1,492 |
| Matrix 512 x 512 (C with the factored method: 5.7) | 41.3 | 129.8 |
| Matrix 1024 x 1024 (C with the factored method: 16.1) | 162 | 999 |

- With the same algorithm Blood is faster than axs-built EXONOMS on every size that runs long enough to
  measure: about 25 to 32 times on the prime counts to 10^8, 13 to 14 times on 14 and 16 queens, and 8 times
  on the matrix.
- axs, the compiler written in EXONOMS, does not yet optimize as the older Python-written ARM64 compiler does.
  `RESULTS.json` (2026-12-15, another worker with the same processor; its C times for these rows are within
  about 6% of these) has the older compiler's EXONOMS at 225 ms (10^8, bytes), 759 ms (10^8, bits), 1,834 ms
  (16 queens) and 1,685 ms (matrix 1024). Blood is ahead of those too, by about 1.2 to 7.6 times.
- Times include starting the process and about 2 ms of the runner's own work, so the smallest sizes say little.

## Method and runs

Method (`compare_arm64.py`): one untimed run of every program, then three timed runs in
rotating order; wall time of the whole process, so JVM, Node.js and CPython start-up
are included, as is AXIOM's and C's process start. Every output is checked against the
known answer. A run longer than the limit (120 s) is reported as over the limit and that
language skips the larger sizes of the workload.

Run: `.github/workflows/benchmark-languages.yml` on a GitHub `ubuntu-24.04-arm` runner;
results are uploaded as the `benchmark-languages` artifact (`languages.json`).

`RESULTS.json` holds the published run (copied from that artifact); the website's
benchmark page is generated from it at a pinned AXIOM commit. Changing only that file
does not start the workflow again.
