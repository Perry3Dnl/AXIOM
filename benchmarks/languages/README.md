# EXONOMS against other languages

EXONOMS and EAM next to C, Rust, Go, Java, JavaScript (Node.js), Python and Blood on one ARM64 machine. The
public benchmark page is made from `RESULTS.json`.

Every language runs the **same algorithm** as the C references of the other benchmark folders. The ports change
only what the language forces:

| Workload | C reference | Notes on ports |
|---|---|---|
| Segmented prime count, byte and bit window | `../segmented-sieve/reference.c` | JavaScript and EXONOMS keep the bit window in 32-bit pieces (same 4 KiB window). |
| Prime count, one table of all odd numbers | `../prime-count/reference.c` | C, EXONOMS and EAM only. |
| N-Queens, eight-way symmetry, one thread | `../nqueens/reference.c` (`sym`) | JavaScript boards are 32-bit integers (N <= 30). |
| Exact integer matrix product | `../matrix-product/reference.c` | JavaScript uses doubles, exact here (every value < 2^53). |

- `EXONOMS` is the same algorithm as the others, built by axs, the compiler written in EXONOMS.
- `EXONOMS + EAM` uses another mathematical method, so it says nothing about how fast compiled code is. For the
  matrix, `C (factored)` is the C program that contracts the factors first: the fair partner for EAM.
- Python is plain CPython loops without NumPy, so it measures the language.
- [Blood](https://github.com/anomalyco/blood) 0.0.25 is an early pre-alpha that compiles through LLVM; overflow and bounds
  checks are on. It is not on the website.

## Result, 2026-12-29

Best of three runs in milliseconds, all on one machine (Neoverse-V3, 4 cores). "over" means more than 120 seconds.
All runs, and the smaller sizes, are in `RESULTS.json`.

| Workload | EXONOMS | C | Rust | Go | Java | JavaScript | Python | Blood | EXONOMS + EAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Primes to 10^8, bytes | 1,642 | 63.1 | 51.8 | 70.6 | 119 | 186 | 7,007 | 74.0 | 20.1 |
| Primes to 10^8, bits | 2,161 | 65.6 | 69.0 | 70.8 | 111 | 122 | 10,277 | 84.5 | 20.3 |
| Primes to 10^10, bytes | over | 8,733 | 7,180 | 9,231 | 12,109 | 22,177 | over | 10,152 | 570 |
| Primes to 10^10, bits | over | 8,816 | 9,100 | 9,634 | 11,610 | 15,440 | over | 11,458 | 571 |
| Primes to 10^7, one table | 185 | 10.3 | | | | | | | 4.8 |
| 14 queens | 228 | 32.4 | 37.4 | 39.7 | 61.7 | 95.0 | 1,491 | 38.0 | 229 |
| 16 queens | 9,136 | 1,230 | 1,420 | 1,511 | 1,391 | 2,707 | 60,190 | 1,436 | 9,161 |
| 17 queens | 63,407 | 8,729 | 9,820 | 10,430 | 9,427 | 18,615 | over | 9,927 | 63,490 |
| Matrix 512 x 512 | 830 | 63.0 | 46.6 | 91.5 | 83.8 | 160 | 11,059 | 93.6 | 27.6 |
| Matrix 1024 x 1024 | 6,539 | 503 | 350 | 700 | 436 | 1,070 | 89,332 | 707 | 105 |

C with the factored method: 4.0 ms for 512, 11.1 ms for 1024.

- With the same method axs-built EXONOMS takes about 7 times as long as C on queens, 13 times on matrices and 26 to
  33 times on the primes to 10^8.
- EAM needs a fifteenth of C's time for the primes to 10^10. On matrices it beats the full product in C, but C with the
  same factored method is 7 to 9 times faster than EAM. On queens EAM brings nothing.

The old Python-written compiler still makes faster programs. On the same machine, straight after the run above:

| Workload | axs | Old compiler |
|---|---:|---:|
| Primes to 10^8, bytes | 1,642 | 203 |
| Primes to 10^8, bits | 2,161 | 773 |
| 16 queens | 9,136 | 1,717 |
| 17 queens | 63,407 | 11,981 |
| Matrix 1024 x 1024 | 6,539 | 1,175 |
| Primes to 10^10 with EAM | 570 | 262 |

## Run it

On an ARM64 machine with cc, rustc, go, java, node and blood installed (or `--only=EXONOMS,C`):

```
sh tools/test/build.sh
sh ui/axui/build.sh --program benchmarks/languages/compare.axc build/compare
build/compare --runs=3 --limit=120 languages.json
```

Off ARM64, `--quick --runner=qemu-aarch64` checks the answers; such times mean nothing.
`.github/workflows/benchmark-languages.yml` does all of it on a GitHub `ubuntu-24.04-arm` runner and prints every record,
so `RESULTS.json` can be rebuilt from its log.

Method: one untimed run of every program, then the timed runs in rotating order. Wall time of the whole process, so
start-up is included for all. Every output is checked against the known answer. A run over the limit is stopped and that
language skips the larger sizes of the workload.

Builds: C `cc -O3 -march=native`, Rust `rustc -C opt-level=3 -C target-cpu=native`, Go `go build`, Java `javac` and the
default JVM, Blood `blood build --release` for this CPU (its release archive at a pinned SHA-256, not its install
script), Node.js and CPython as installed.

Python's times, and those of the old compiler, come from `compare_arm64.py`, run on the same machine:
`compare.axc` may not start Python (tools/lang/allowed.txt).
