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
