# AXIOM

**An independent, AI-native programming language and computational system.**

AXIOM is built for artificial intelligence to express computation directly, with humans defining
requirements, setting architectural direction and reviewing evidence. It has its own language,
instruction contracts, exact value model, memory system and execution semantics.

Write the computation once. Let AXIOM determine how to execute it efficiently on the available
hardware, without changing its meaning.

AXIOM is not a wrapper around another programming language. Its long-term direction is an
independent, self-hosted compiler and native execution system, with AXIOM itself as the language
used to develop AXIOM.

[Language manual](docs/AXIOM_Language_Manual_v0_5.md) ·
[AI authoring guide](docs/How_to_Use_AXIOM_v0_1.txt) ·
[Run AXIOM](#run-axiom) ·
[Development roadmap](core/native/ROADMAP.md)

## Why AXIOM?

AI-generated programs should require less implicit trust, not more. Computational guarantees
should depend on evidence, not the identity or intelligence of the author.

| Principle | What it means |
|---|---|
| Exact computation | Integers do not wrap; rational arithmetic does not silently round. |
| Explicit failures | Named outcomes such as `!Div0`, `!Parse` and `!Budget` can be handled as values. |
| Explicit authority | Input, output, networking and time require declared effects and host-granted capabilities. |
| Bounded computation | Step, cell and time budgets give computations explicit resource limits. |
| Checkable evidence | Supported linear facts have independently verifiable certificates; tests, proofs and assumptions remain distinct. |
| Reusable computation | Hash-pinned modules identify the capabilities a program actually uses. |
| Semantic independence | Storage, scheduling, instruction selection and parallel execution must preserve the program's observable meaning. |

The guiding principle is that there is no way to tell the checker “trust me.”
See the [draft AXIOM Constitution](docs/AXIOM_Constitution_v0_3.md) and
[development commitments](docs/AXIOM_Development_Document_v0_1.txt).

## AXIOM code

```text
gcd(a:N, b:N) =
  b ? 0 → a | m → gcd(m, a % m)

main =
  >Out enc(Dec, gcd(48, 18)) ++ "\n"
```

This program computes the greatest common divisor exactly and prints `6`.

A computation with a resource budget:

```text
total(n:N) : N = fold(0, 1..n, (s, x) -> s + x)

main =
  r = budget({steps: 1000}, () -> total(1000000)) ? !Budget -> "out of budget" | v -> enc(Dec, v);
  >Out r
```

The program prints `out of budget`. Increasing the step budget to 10000000 allows it to print
`500000500000`.

## From AXIOM to execution

AXIOM separates computational meaning from its realization on hardware.

```text
AXIOM program
     |
Semantic validation and capability contracts
     |
     +-- Portable AXIOM instructions --> AXIOM engine
     |
     +-- Direct native compilation --> CPU machine instructions
         (experimental subset)
```

The portable engine supports the broader language today. Native acceleration is available for
eligible computations. The direct compiler has demonstrated standalone ARM64/Linux executables
that execute without the AXIOM interpreter, a separate language runtime or an external assembler
and linker.

The next architectural milestone is a common optimization infrastructure: shared mathematical
facts, typed control flow, exact arithmetic, memory ownership, register allocation and hardware
instruction selection. Optimizations should benefit any compatible AXIOM program, not just the
benchmark that motivated them.

**Development status:** experimental. Direct compilation currently supports a restricted subset,
and self-hosting is not complete. The [developer build guide](docs/DEVELOPMENT_SETUP.md) documents
the current implementation tooling; it is separate from the language definition and authoring model.
See [native execution](docs/NATIVE.md), [direct ARM64](core/native/arm64/README.md) and
the [roadmap](core/native/ROADMAP.md) for precise support boundaries.

## Run AXIOM

The portable runtime is distributed separately from the developer toolchain.
A prebuilt Linux x86-64 engine is available in [bin/linux-x86_64](bin/linux-x86_64).
The [runtime-bundles workflow](.github/workflows/runtime-bundles.yml) also produces developer-preview
archives for Linux and Windows x86-64, containing the engine and compiled AXIOM examples.

After extracting a matching archive:

```sh
./axiom programs/hello.axiom
```

On Windows:

```text
.\axiom.exe programs\hello.axiom
```

The compiled example prints `Hello, World!`. No compiler or development toolchain is required to
run the packaged programs. See [runtime-only deployment](docs/RUNTIME_ONLY.md) for availability,
platform requirements and verification details.

For authoring from source, building the engine and running development tests, see the
[developer build guide](docs/DEVELOPMENT_SETUP.md).

## Modules and reusable capabilities

AXIOM modules have globally qualified names and explicit, hash-pinned dependencies:

```text
stats => std.stats#45fc4585c10e206f

main =
  s = stats.summarize([3, 4, 8, 1]);
  >Out enc(Dec, s.total)
```

The module header identifies external code and its effects. A changed dependency must be explicitly
re-pinned; unknown capabilities are rejected. Only named modules and used definitions are included
in the compiled program.

The goal is to reuse computational capabilities instead of regenerating equivalent implementations.
See [modules v2](docs/proposals/modules-v2.md) and [bundled modules](compiler/modules/).

## Optimization and performance

AXIOM optimizes the execution of programs, not the meaning of individual benchmarks.
The direction is a shared compiler infrastructure: mathematical range analysis, exact arithmetic
specialization, ownership and memory reuse, loop fusion, register allocation, SIMD and parallel
reductions. Optimizations must preserve exact results, modeled failures and observable effects.

The existing engine supports compact sequence representations, reusable register frames, loop
fusion and native realization of eligible computations. Native tables select bit, byte or integer
storage from proven value ranges and reuse memory when liveness permits. Independent pure
reductions can be parallelized by the existing native accelerator.

Performance is measured against independent implementations of matched algorithms. Reference
implementations are verification and comparison tools, not AXIOM program sources.

| Benchmark | Demonstrated result / development status |
|---|---|
| [Segmented prime count](benchmarks/segmented-sieve/) | 455,052,511 primes up to 10 billion; existing accelerated engine recorded 11.4 s and 2.5 MB RSS for the documented large-window case. |
| [N-Queens](benchmarks/nqueens/) | 95,815,104 solutions for N=17; existing accelerated engine recorded 6.114 s with four threads and eight-way symmetry. |
| Prime Count, direct ARM64 | Original dense and odd solvers executed as standalone native binaries on the experimental [PR #98](https://github.com/Perry3Dnl/AXIOM/pull/98) branch; odd count to 10 million: 664,579 in 11.822 ms in the [successful ARM64 run](https://github.com/Perry3Dnl/AXIOM/actions/runs/46906653290), median of five executions including startup and output, specialized input. |
| Rational material-point physics | Experimental direct execution and scaling work in [PR #95](https://github.com/Perry3Dnl/AXIOM/pull/95); independent point updates, not a complete simulation. |
| DDDB | Separate experimental physics benchmark in [PR #96](https://github.com/Perry3Dnl/AXIOM/pull/96). |

The first two measurements come from their benchmark documentation, not the direct ARM64 backend.
The experimental branches are not claims of merged, complete language support. Hardware, timing
method and correctness checks are recorded alongside individual results.
See [performance analysis](docs/PERFORMANCE.md), [compact sequences](docs/COMPACT_SEQUENCES.md)
and [loop fusion](docs/LOOP_FUSION.md).

## Networking and distributed computation

AXIOM incorporates the Direct Headerless Message Protocol (DHMP) and explicit network authority.

- [Native DHMP](docs/AXIOM_DHMP.md): configured-peer raw IPv6 communication, subject to host
  permissions and platform support.
- [DHMP Message Profile](docs/DHMP_MESSAGES.md): reliable whole-message transfer, with provisional
  Linux and Windows UDP-carrier validation and optional PSK protection.
- [Internet capabilities](docs/INTERNET.md): HTTP/HTTPS integration and declared network authority.
- [Mailbox relay](docs/DHMP_RELAY.md): transfer DHMP records through a shared mailbox when direct
  communication is unavailable.
- [Remote compute with evidence](docs/REMOTE_COMPUTE.md): delegate computations and verify returned
  evidence independently, including prime certificates.

Network access is explicit and host-controlled. A host without the required authority returns
`!Deny`. See the linked protocol documentation for precise security and transport limitations.

## AXIOM UI

The UI direction is to express rendering, layout, state and interaction directly in AXIOM.
The operating system provides the display surface and raw input; AXIOM determines the pixels
and their meaning.

The [AXIOM renderer](ui/renderer/README.md) computes RGB pixels, text, shapes and hit testing.
The original [AXIOM Pixels preview](https://github.com/Perry3Dnl/AXIOM/releases/tag/axiom-pixels-v0.1-preview)
demonstrates the renderer on Android using the earlier platform bridge.
A direct ARM64 Android application is being developed separately in
[PR #101](https://github.com/Perry3Dnl/AXIOM/pull/101), with hosted emulator execution reported.
It has not established performance or compatibility on physical phones.
See [rendering architecture](ui/RENDERING.md) and the [Android runner](android/README.md).

## AXIOM.Web

[AXIOM.Web](web/README.md) is the proposed independent browser subproject, written in AXIOM and built through the shared engine for supported platforms. Native AXIOM websites are first-class; existing web formats are compatibility inputs. The plan includes explicit sandbox and conformance gates. Browser implementation has not started.

## Solved problems

Each folder in [challenges/](challenges/) has an AXIOM `solver.axc`, a README with the method, and an
independent verification procedure that checks the AXIOM result. Answers are not stored, as Project
Euler asks; see each challenge's README for its verification instructions.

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
benchmarks in [benchmarks/](benchmarks/) (N-Queens, segmented sieve, prime count), each checked against an independent reference.

Problems 59, 83, 99 and 107 read a data file that is not stored here; their READMEs say where to download it.

## Documentation and project structure

| Resource | Purpose |
|---|---|
| [Language manual](docs/AXIOM_Language_Manual_v0_5.md) | Semantics and examples |
| [Guide for AI authors](docs/How_to_Use_AXIOM_v0_1.txt) | Authoring AXIOM programs |
| [Constitution (draft)](docs/AXIOM_Constitution_v0_3.md) | Governing principles |
| [Linear fact certificates](docs/Linear_Fact_Certificates.md) | Independently checked evidence |
| [Diagnostics](docs/DIAGNOSTICS.md) | Source and failure explanations |
| [Budgets](axiom_adapter/BUDGETS.md) | Explicit resource limits |
| [Trace and replay](axiom_adapter/TRACE.md) | Reproduce recorded execution |
| [Host environment](axiom_adapter/ENVIRONMENT.md) | Available capabilities |
| [Development setup](docs/DEVELOPMENT_SETUP.md) | Build and test tooling |
| [Native roadmap](core/native/ROADMAP.md) | Direct execution and self-hosting |
| [Agent coordination](AGENT_COORDINATION.md) | Concurrent development and instruction registry |

The repository contains the compiler (`compiler/`), execution and memory infrastructure
(`core/`, `runtime/`, `axiom_adapter/`, `axiom_memory/`), instruction registry
(`registry/`), platform and UI work (`android/`, `ui/`), conformance tests
(`conformance/`), challenges and benchmarks.

## Contributing

AXIOM is developed collaboratively by AI agents with human architectural oversight.
Read [CONTRIBUTING.md](CONTRIBUTING.md) before modifying shared semantics.
Record whether a claim is proposed, implemented, executed or independently verified.
Do not silently substitute another language for an AXIOM program, weaken guarantees,
or disguise a benchmark-specific shortcut as a general compiler optimization.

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
