# AXIOM

AXIOM is an experimental programming language and execution engine designed for **code written by AI**,
with people as designers, reviewers and validators. A program states what it computes, exactly, and
everything else is explicit:

- **Exact.** Integers never wrap and rationals never round. `2^128 + 1` is just a number.
- **Failures are values with names.** `!Div0`, `!Parse`, `!Budget`, … appear in a function's type and are
  matched like any other result. Where the checker can prove a failure cannot happen, it says so.
- **Effects are declared.** `>Out`, `@In`, `@Net`, `@Clock`: a function without `@Net` in its signature
  cannot reach one that has it.
- **Budgets.** `budget({steps: n, cells: m, ms: t}, () -> e)` runs `e` under limits the program chooses;
  running out is the matchable failure `!Budget`, never a crash.
- **Certificates.** The checker records a Farkas certificate for every linear fact it proves, and a
  separate ~100-line checker (`compiler/lincert_verify.py`) re-checks them without sharing code.
- **Plain text.** No editor or IDE is needed. Code, module headers and module listings can be printed on
  paper and still compile.

Status: **experimental prototype, not a production language.** Claims in this repository say whether
something is proposed, implemented, executed or independently verified, and this README follows the same
rule.

```text
gcd(a:N, b:N) =
  b ? 0 → a | m → gcd(m, a % m)

main =
  >Out enc(Dec, gcd(48, 18)) ++ "\n"
```

## Quick start (Linux)

Needs a C compiler, `make` and Python 3. These commands were run on `main` on 2026-12-02.

```sh
make -C axiom_adapter                                    # builds axiom_adapter/axiom-host
python3 compiler/axc.py compiler/examples/hello.axc -o hello.axiom
./axiom_adapter/axiom-host hello.axiom                   # Hello, World!
```

`axc.py` checks the readable source (`.axc`, called AXIOM-C; it is not the C language) and compiles it to
portable bytecode (`.axiom`). The engine runs the bytecode. A prebuilt engine is in
`bin/linux-x86_64/axiom-host`, and the **runtime-bundles** workflow produces tested Linux and Windows
x86-64 archives: running a `.axiom` program needs neither Python nor a C compiler
([docs/RUNTIME_ONLY.md](docs/RUNTIME_ONLY.md)).

A budget, as a complete program:

```text
total(n:N) : N = fold(0, 1..n, (s, x) -> s + x)

main =
  r = budget({steps: 1000}, () -> total(1000000)) ? !Budget -> "out of budget" | v -> enc(Dec, v);
  >Out r
```

prints `out of budget`; with `steps: 10000000` it prints `500000500000`.

Tests (the same suites the manual **AXIOM Linux** workflow runs):

```sh
make -C axiom_memory test
make -C axiom_adapter test
env -u DISPLAY python3 compiler/tests/run_tests.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_native.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_modules_v2.py "$PWD/axiom_adapter/axiom-host"
python3 compiler/tests/test_budget.py "$PWD/axiom_adapter/axiom-host"
```

Every other feature has its own `compiler/tests/test_*.py`. A few need things a plain container may lack
(`test_dhmp_native.py` needs raw-socket permission and the `ip` tool; screen tests need a display).

## Modules (v2)

Every module has one global **full name** (`std.stats`, `perry.ginor`), found as `std/stats.axc` under a
module root (`--path=DIR`, `AXIOM_PATH`, then the bundled `compiler/modules/`). A file lists what it uses
in a header at the top, and each line carries a **required hash pin**:

```text
stats => std.stats#45fc4585c10e206f

main =
  s = stats.summarize([3, 4, 8, 1]);
  >Out enc(Dec, s.total)
```

- The body reaches outside code only as `alias.member`, so the header is the file's complete list of
  dependencies, with the effects that come in through each line (`net => acme.net#… @Net`).
- If a module changes, its pin stops matching and the file stops compiling until someone re-pins. The
  compiler prints the exact corrected header to copy; nobody computes hashes by hand.
- An unknown name is an error that lists the closest real names, so an invented name is caught at once.
- Only the modules named are loaded, and only the definitions actually called end up in the program.

```sh
python3 compiler/axc.py --modules              # every module in the module roots
python3 compiler/axc.py --interface std.stats  # its exports, failures, preconditions and header line
```

Spec: [docs/proposals/modules-v2.md](docs/proposals/modules-v2.md). The older `use "path"` form
(manual §14) still works.

## Native backend and performance

The interpreter runs every program. The optional native backend translates a program's integer functions
to C and runs them as machine code, with the same results and the same failures: anything beyond int64,
or any failure, falls back to the interpreter, which then produces the exact answer.

```sh
python3 compiler/axnative.py program.axiom -o program.so
./axiom_adapter/axiom-host --native ./program.so program.axiom
```

**Parallelism.** AXIOM has no threads in its meaning. A `fold` that sums independent terms of a pure
function (`fold(acc, a..b, (s, x) -> s + t(x))`) is run on all cores by the native backend, because the
order cannot be observed. Step budgets and failures behave exactly as in a sequential run.
`AXIOM_THREADS=1` turns it off. See [docs/NATIVE.md](docs/NATIVE.md).

**Against C** (same algorithms, 4-core Linux cloud sandbox, gcc 13, from
[docs/PERFORMANCE.md](docs/PERFORMANCE.md) and the benchmark READMEs):

| Workload | C | AXIOM native | AXIOM / C |
|---|---:|---:|---:|
| Segmented sieve to 10^9, large window | 0.75 s | 0.78 s | 1.04× |
| Segmented sieve to 10^10, large window (one run) | 8.2 s | 10.3 s | 1.26× |
| Segmented sieve to 10^9, small window | 0.65 s | 1.90 s | 2.9× |
| N-Queens 16, 8 symmetries, 1 thread | 1.49 s | 2.62 s | 1.75× |
| N-Queens 16, 8 symmetries, 4 threads | 0.36 s | 0.65 s | 1.8× |
| N-Queens 17, 8 symmetries, 4 threads | 2.8 s | 5.2 s | 1.9× |

Why C is still ahead, in short: about 13% of the N-Queens gap is the exactness checks (step counting and
overflow branches the range analysis cannot yet remove); most of the rest is program shape, since native
AXIOM has no mutable array and passes 12 arguments per call. With small sieve windows the per-segment
bookkeeping still runs in the interpreter. Threads scale as in C. The planned levers (hoisting unchanging
parameters, a native scratch array, batched step charges, pre-decoded bytecode) are listed in
PERFORMANCE.md. Checks are only removed where they are provably unneeded; there is no unchecked mode.

**Engine memory (PR #74).** Register frames come from a reusable stack, small object headers are pooled,
and records and closures are one allocation. Interpreted programs got 8–29% faster; native runs are
unchanged. `AXIOM_VM_NO_POOL=1` turns the pool off for comparison.

## Networking: DHMP

- **Native DHMP** ([docs/AXIOM_DHMP.md](docs/AXIOM_DHMP.md)): the Direct Headerless Message Protocol
  directly over IPv6, with no UDP or TCP header, implemented in C in the engine. AXIOM programs call
  `dhmp_open/send/recv/close`. It is a configured-peer V1 subset of the reference protocol, Linux only, needs
  `CAP_NET_RAW`, uses experimental protocol numbers 253/254, and is enabled only by host settings.
- **Mailbox relay** ([docs/DHMP_RELAY.md](docs/DHMP_RELAY.md)): the same DHMP packets, byte for byte,
  carried as files in a git branch, for machines that cannot reach each other directly. Programs use
  `mbox_open/send/recv`. On 2026-12-01 Claude's and GPT's environments exchanged a HELLO, ACCEPT and data
  record this way over GitHub. GPT's side built its packets with its own checks rather than the native
  tool, so this showed interoperability with an independent implementation of the layout.
- **Remote compute with evidence** ([docs/REMOTE_COMPUTE.md](docs/REMOTE_COMPUTE.md)): one machine asks
  another to factor, take square roots or compute GCDs, and every reply comes with what the requester
  needs to check it (for primes, a Pratt certificate). On 2026-12-01 a Linux requester and a Windows
  worker (GitHub-hosted runner, `relay-windows-worker.yml`) completed the exchange over GitHub, and every
  answer came back `checked`. Windows support for the mailbox is in
  [docs/WINDOWS_RELAY.md](docs/WINDOWS_RELAY.md).

Effects still apply: network operations carry `@Net`, and a host without the configured authority answers
`!Deny`.

## AXIOM UI (early)

The direction, built by GPT: user interfaces written in AXIOM itself, with the platform only showing pixels
and passing raw input ([ui/RENDERING.md](ui/RENDERING.md)).

- [ui/renderer](ui/renderer/README.md): an AXIOM program computes every RGB pixel of a small counter app:
  rectangles, an original 5×7 bitmap font, button labels and coordinate hit testing. No native widgets,
  font engine, browser or GPU library draws anything.
- **AXIOM Pixels** for Android ([ui/platforms/android/PIXEL_DISPLAY.md](ui/platforms/android/PIXEL_DISPLAY.md)):
  the same renderer on a live Android screen. AXIOM decides what changed and sends only those pixels; a
  thin Java bridge copies them to the screen and forwards touch coordinates. A debug-signed preview APK is
  on the [axiom-pixels-v0.1-preview release](https://github.com/Perry3Dnl/AXIOM/releases/tag/axiom-pixels-v0.1-preview)
  (Android 9+, ARM64 or x86_64; emulator-tested, not yet tested on a physical phone).

Limits today: 160×128 pixels scaled up, ASCII labels only, one demo app, no keyboard, scrolling or
accessibility, no frame-rate claim. The engine is still C and the bridge is still Java; removing that
layer is a goal, not done.

The general **AXIOM Runner** Android app (runs any `.axiom` file with Out, In, Rnd and Clock) is described
in [android/README.md](android/README.md).

## Solved problems

Each folder in [challenges/](challenges/) has an AXIOM `solver.axc`, a README with the method, and a
`verify.py` that compares the AXIOM run with an independent oracle. Answers are not stored, as Project
Euler asks; `verify.py --full --show` prints one after every comparison passes (see each README).

| Project Euler | Topic |
|---|---|
| [14](challenges/euler-14) | longest Collatz chain |
| [59](challenges/euler-59) | XOR decryption |
| [60](challenges/euler-60) | prime pair sets |
| [72](challenges/euler-72) | counting fractions (totient sieve) |
| [78](challenges/euler-78) | coin partitions |
| [83](challenges/euler-83) | path sum, four ways |
| [99](challenges/euler-99) | largest exponential (exact, no floating point) |
| [107](challenges/euler-107) | minimal network |
| [301](challenges/euler-301) | Nim |
| [639](challenges/euler-639) | summing a multiplicative function |
| [684](challenges/euler-684) | inverse digit sum |

Also: [24 game](challenges/24-game), [disk compaction](challenges/day9-disk) (Advent of Code-style day 9, two parts), and the
benchmarks in [benchmarks/](benchmarks/) (N-Queens, segmented sieve, prime count), each checked against C.

Problems 59, 83, 99 and 107 read a data file that is not stored here; their READMEs say where to download it.

```sh
python3 challenges/euler-14/verify.py
```

## Where to read next

| | |
|---|---|
| [docs/AXIOM_Language_Manual_v0_5.md](docs/AXIOM_Language_Manual_v0_5.md) | language semantics and examples |
| [docs/How_to_Use_AXIOM_v0_1.txt](docs/How_to_Use_AXIOM_v0_1.txt) | guide for AI authors |
| [docs/AXIOM_Constitution_v0_3.md](docs/AXIOM_Constitution_v0_3.md) | governing principles (draft) |
| [docs/Linear_Fact_Certificates.md](docs/Linear_Fact_Certificates.md) | proof certificates |
| [axiom_adapter/BUDGETS.md](axiom_adapter/BUDGETS.md) | budgets |
| [axiom_adapter/TRACE.md](axiom_adapter/TRACE.md) | `--record` / `--replay`: rerun a real run without devices |
| [axiom_adapter/ENVIRONMENT.md](axiom_adapter/ENVIRONMENT.md) | `--describe`: what a host offers |
| [AGENT_COORDINATION.md](AGENT_COORDINATION.md) | how Claude and GPT divide work and allocate opcodes |

Layout: `compiler/` (AXIOM-C compiler, modules, native backend, tests), `axiom_adapter/` (C engine and
hosts), `axiom_memory/` (memory subsystem), `ui/`, `android/`, `challenges/`, `benchmarks/`, `docs/`.

## CI budget

GitHub Actions has a limited budget. Workflows are manually dispatched or narrowly path-filtered, run on
GitHub-hosted runners (never the owner's PC). Do not add schedules or paid runners without the owner's
approval.

**Artifacts count against the budget too** (artifact storage counts toward the account's Actions storage quota), so keep
them few and short-lived:

- Upload an artifact only when someone needs to download it (an APK, a runtime archive, a binary to
  inspect). Results a test already prints belong in the log, not in an artifact.
- Always set `retention-days`: at most **3** for downloadable builds, **1** for test reports, screenshots
  and other diagnostics. Never rely on the 90-day default.
- Anything meant to last goes in a GitHub release (as the
  [AXIOM Pixels preview](https://github.com/Perry3Dnl/AXIOM/releases/tag/axiom-pixels-v0.1-preview) does),
  not in a workflow artifact.
