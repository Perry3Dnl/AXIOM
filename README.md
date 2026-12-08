# AXIOM

**Development standard:** read [AGENTS.md](AGENTS.md) and the binding
[uniform function contracts](docs/FUNCTION_CONTRACTS.md) before changing code.

**An independent, AI-first, platform-independent programming language and computational framework.**

AXIOM is designed primarily for artificial intelligence and language models to author software.
Humans can also write AXIOM source, define requirements, set architectural direction and review
evidence, but human authoring convenience is not a primary design objective. The language and
framework prioritize efficient, reliable AI generation, uniform contracts, explicit computational
intent, machine-discoverable capabilities and verifiable semantics.

**Write one AXIOM source program. Preserve its computational meaning across every supported system.
Let AXIOM determine how to execute it.**

AXIOM owns its language, mathematical semantics, adaptive representations, memory management,
compiler and native execution strategy. It is not a wrapper around another programming language.
Its long-term direction includes an independent, self-hosted compiler written in AXIOM.

[Language manual](docs/AXIOM_Language_Manual_v0_5.md) ·
[AI authoring guide](docs/How_to_Use_AXIOM_v0_1.txt) ·
[Run AXIOM](#run-axiom) ·
[Benchmark results](#benchmark-results) ·
[Development progress](#development-progress) ·
[Development roadmap](core/native/ROADMAP.md)

## Project direction: one framework across operating systems

AXIOM is a computational framework above existing operating systems, not a competing operating
system. Windows, Linux, macOS, Android and iOS are target platforms; additional systems may be
supported through the same architecture. Platform support is an objective, not a claim that every
target is currently implemented or verified.

```text
AI / LLM (primary author)   Human (supported author)
                       |
                 AXIOM source
                       |
     AXIOM shared computational framework
     - Semantic validation and uniform contracts
     - Adaptive Mathematics (AAM)
     - Adaptive memory and computational optimization
     - Native compilation and hardware selection
     - Unified system capability interfaces
                       |
       Windows | Linux | macOS | Android | iOS
                       |
          CPU | GPU | Accelerators | Devices
```

- **AI expresses what to compute.** Applications specify behavior, mathematical relationships,
  effects, constraints and required precision. They reuse shared capabilities rather than
  duplicate algorithms or manage platform-specific implementation details.
- **AXIOM determines how to compute it.** AAM, the compiler and shared core select valid algorithms,
  representations, memory strategies and native instructions according to correctness and total
  execution cost. Exact semantics are preserved; approximation requires an explicit compatible
  precision contract.
- **Existing operating systems provide the environment.** Reuse their kernels, drivers,
  security, permissions, networking, filesystems and device interfaces. Building an AXIOM OS,
  kernel or general hardware-driver ecosystem is outside the project direction.
- **One computational contract across platforms.** Target-specific realization belongs behind
  shared interfaces, not in duplicated application logic. Equivalent inputs, capabilities and
  resource contracts must preserve observable semantics. Real hardware limits, unavailable
  capabilities and host permissions must be handled explicitly, not concealed by fallback execution.
- **Native execution remains mandatory.** Platform integration does not imply interpretation,
  a virtual machine or a mandatory intermediary execution layer. See
  [the native-only architecture decision](core/native/NATIVE_ONLY.md).

### AI-first design and evaluation

Language and framework decisions must prioritize predictable model-generated code, consistent
function structure, unambiguous semantics, machine-discoverable contracts and reuse of the shared
core. Human readability is welcome where compatible with these objectives, but must not override
them.

Evaluate AI authoring efficiency using token/context requirements, first-attempt compilation,
semantic correctness, capability reuse and regression rates across models. Evaluate execution
using independent correctness references, comparable workloads, time, computational work,
memory and scalability. Verify portability by running the same source and semantic assertions
on actual supported targets, distinguishing native execution from build-only or modeled evidence.
These are evaluation objectives, not measured claims.

**Development priority:** innovate where AXIOM can improve computation or AI software generation;
reuse established infrastructure where it already serves those goals. Do not expand scope merely
to reproduce existing operating-system functionality.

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

**Native execution is the sole target architecture.** AXIOM source passes through shared semantic validation, AAM mathematical analysis and target lowering to native machine instructions. Intermediate representations are compile-time tools only. Unsupported native features must be rejected explicitly rather than use a fallback.

The direct compiler has demonstrated standalone ARM64/Linux executables. Full native coverage, including arbitrary-precision arithmetic and platform capabilities, remains incomplete. Existing non-native execution machinery is scheduled for complete removal, not further expansion. See the [binding architecture decision](core/native/NATIVE_ONLY.md) and [migration issue #168](https://github.com/Perry3Dnl/AXIOM/issues/168).

## Development progress

Snapshot: **2026-12-07**. Each bar counts the **four checkpoints listed below** for that section.
Checkpoints have equal weight; these are not estimates of engineering effort, time remaining or
production readiness. A completed checkpoint needs merged implementation and recorded execution
evidence for its stated scope. Unmerged PRs and research ideas remain open.

AXIOM has one computational contract. Differences between current execution paths are implementation
gaps; target-specific storage and instruction selection must preserve that contract.

| Development section | Tracked checkpoints | Current scope and next work |
|---|---|---|
| Shared engine and compiler | ![2 of 4 checkpoints complete](docs/progress/2-of-4.svg) **2/4** | Shared contract and standalone integer-shape facts; integrate mathematical intervals and exact continuation. [#145](https://github.com/Perry3Dnl/AXIOM/issues/145), [#150](https://github.com/Perry3Dnl/AXIOM/issues/150) |
| Exact integers and rationals | ![1 of 4 checkpoints complete](docs/progress/1-of-4.svg) **1/4** | General exact arithmetic exists in the engine; adaptive kernels and full native precision are unfinished. [#143](https://github.com/Perry3Dnl/AXIOM/issues/143), [#146](https://github.com/Perry3Dnl/AXIOM/issues/146) |
| Memory and ownership | ![1 of 4 checkpoints complete](docs/progress/1-of-4.svg) **1/4** | Reference counting, reusable frames and native free lists exist; packed-copy PRs, further copy elimination and chunk reclamation remain. [#144](https://github.com/Perry3Dnl/AXIOM/issues/144), [#151](https://github.com/Perry3Dnl/AXIOM/issues/151), [#152](https://github.com/Perry3Dnl/AXIOM/issues/152) |
| Native platforms and device access | ![2 of 4 checkpoints complete](docs/progress/2-of-4.svg) **2/4** | Linux ARM64 executables and Android device milestones; desktop file/lifecycle parity still needs implementation and target validation. [#137](https://github.com/Perry3Dnl/AXIOM/pull/137), [#139](https://github.com/Perry3Dnl/AXIOM/pull/139) |
| UI and input | ![3 of 4 checkpoints complete](docs/progress/3-of-4.svg) **3/4** | AXIOM rendering, layout/styles and native Android interaction exist; complete shared desktop lifecycle/input conformance. [UI](ui/README.md) |
| GPU execution | ![2 of 4 checkpoints complete](docs/progress/2-of-4.svg) **2/4** | SPIR-V generation and ARM64 host/fallback tests exist; real-device calibration and x64 host coverage remain. [GPU evidence](core/gpu/README.md) |
| Exact algebra and adaptive mathematics | ![1 of 4 checkpoints complete](docs/progress/1-of-4.svg) **1/4** | Bounded exact sqrt(2) and quantum-simulator foundations exist; shared unbounded coefficients and broader calculators are planned. [#147](https://github.com/Perry3Dnl/AXIOM/issues/147), [#148](https://github.com/Perry3Dnl/AXIOM/issues/148), [AAM backlog #154](https://github.com/Perry3Dnl/AXIOM/issues/154) |
| Self-hosting | ![2 of 4 checkpoints complete](docs/progress/2-of-4.svg) **2/4** | AXIOM-authored native compiler and byte-identical bootstrap fixed point; checker parity and complete runtime/platform coverage remain. [Bootstrap stages](core/native/self/README.md) |
| Networking and distributed computation | ![3 of 4 checkpoints complete](docs/progress/3-of-4.svg) **3/4** | Protocol, authority/replay and relay/verification foundations exist; complete the AXIOM-authored native networking path across targets. [Network capabilities](#networking-and-distributed-computation) |
| AXIOM.Web | ![0 of 4 checkpoints complete](docs/progress/0-of-4.svg) **0/4** | Planning only; browser implementation is paused while shared Core work takes priority. [Browser plan](web/README.md) |

<details>
<summary>Checkpoint definitions and evidence</summary>

### Shared engine and compiler — 2/4

- [x] Document the common computational contract: [unified adaptive execution](core/exact/ADAPTIVE_EXECUTION.md).
- [x] Merge and execute the standalone unbounded integer-shape fact helper: [#141](https://github.com/Perry3Dnl/AXIOM/pull/141), including 34,320 interval/slot comparisons.
- [ ] Integrate unbounded interval transfer and widening into the existing compiler analyses: [#142](https://github.com/Perry3Dnl/AXIOM/pull/142), [#145](https://github.com/Perry3Dnl/AXIOM/issues/145).
- [ ] Verify shared exact continuation, ownership and resource behavior across target lowerings: [#150](https://github.com/Perry3Dnl/AXIOM/issues/150), [#153](https://github.com/Perry3Dnl/AXIOM/issues/153).

### Exact integers and rationals — 1/4

- [x] General variable-length integers and exact rational arithmetic in the existing engine: [numeric contract](docs/AXIOM_Language_Manual_v0_5.md), [arithmetic implementation](axiom_adapter/axiom_num.c).
- [ ] Integrate and validate adaptive arithmetic kernels and their allocation/failure behavior: [#140](https://github.com/Perry3Dnl/AXIOM/pull/140), [#143](https://github.com/Perry3Dnl/AXIOM/issues/143).
- [ ] Complete direct x64 arbitrary-precision integer/rational support: [#146](https://github.com/Perry3Dnl/AXIOM/issues/146).
- [ ] Complete direct ARM64 arbitrary-precision integer/rational support: [#146](https://github.com/Perry3Dnl/AXIOM/issues/146).

### Memory and ownership — 1/4

- [x] Ownership/reference-count reclamation, reusable engine frames and native size-class free lists: [engine implementation](axiom_adapter/axiom_vm2.c), [native object memory #126](https://github.com/Perry3Dnl/AXIOM/pull/126).
- [ ] Integrate packed concatenation and allocation diagnostics: [#136](https://github.com/Perry3Dnl/AXIOM/pull/136).
- [ ] Integrate fitting packed snapshot-copy optimization: [#138](https://github.com/Perry3Dnl/AXIOM/pull/138).
- [ ] Verify further last-use copy elimination and a measured chunk-retention/reclamation policy: [#151](https://github.com/Perry3Dnl/AXIOM/issues/151), [#152](https://github.com/Perry3Dnl/AXIOM/issues/152).

### Native platforms and device access — 2/4

- [x] Run one unchanged scalar calculation test on Linux x86-64/ARM64, Windows x86-64, Intel/Apple Silicon macOS and an Android x86-64 OS emulator, with both native lowerings: [shared script and scope](conformance/README.md). This verifies the calculation profile; full device and language parity remains separate.
- [x] Execute the supported standalone Linux ARM64 subset: [direct ARM64](core/native/arm64/README.md), [recorded run](https://github.com/Perry3Dnl/AXIOM/actions/runs/46906653290).
- [x] Native Android application/device-interface milestone with emulator evidence: [#101](https://github.com/Perry3Dnl/AXIOM/pull/101), [#114](https://github.com/Perry3Dnl/AXIOM/pull/114), [#115](https://github.com/Perry3Dnl/AXIOM/pull/115). This does not establish physical-device coverage.
- [ ] Integrate desktop numbered storage and verify Windows behavior on its actual target: [#137](https://github.com/Perry3Dnl/AXIOM/pull/137), [#139](https://github.com/Perry3Dnl/AXIOM/pull/139).
- [ ] Complete shared Linux/Windows/Android lifecycle, capability and permission conformance: [platform roadmap](core/native/device/PLATFORM_ROADMAP.md), [#153](https://github.com/Perry3Dnl/AXIOM/issues/153).

### UI and input — 3/4

- [x] AXIOM-authored pixel/text/shape renderer: [renderer](ui/renderer/README.md), [#75](https://github.com/Perry3Dnl/AXIOM/pull/75).
- [x] Checked layout, styles and interactive test app: [#106](https://github.com/Perry3Dnl/AXIOM/pull/106), [#107](https://github.com/Perry3Dnl/AXIOM/pull/107).
- [x] Native Android presentation and pointer interaction with emulator evidence: [#101](https://github.com/Perry3Dnl/AXIOM/pull/101), [device demo](ui/apps/device/README.md).
- [ ] Verify shared desktop input/lifecycle behavior, including resize, focus/cancel and DPI: [platform roadmap](core/native/device/PLATFORM_ROADMAP.md).

### GPU execution — 2/4

- [x] Generate SPIR-V for supported loop shapes and check exact results/overflow handling against independent oracles: [GPU evidence](core/gpu/README.md).
- [x] ARM64 machine-code GPU host, Android binding and CPU-fallback checks using the documented software-driver/emulator tests: [native GPU host](core/gpu/README.md#the-machine-code-host-arm64).
- [ ] Verify real-device GPU execution and calibrate launch/throughput costs per device.
- [ ] Complete the x64 GPU host and supported cross-target GPU/CPU parity matrix.

### Exact algebra and adaptive mathematics — 1/4

- [x] Reusable bounded exact sqrt(2) arithmetic and a classical quantum simulator with documented independent checks: [exact module](core/exact/README.md), [simulator](ui/apps/quantum/README.md).
- [ ] Shared adaptive algebraic/complex values beyond bounded coefficients: [#147](https://github.com/Perry3Dnl/AXIOM/issues/147).
- [ ] Migrate quantum coefficients and register ownership to shared exact primitives: [#148](https://github.com/Perry3Dnl/AXIOM/issues/148).
- [ ] Implement and validate the broader adaptive calculators and representation cost model: [AAM #154](https://github.com/Perry3Dnl/AXIOM/issues/154) and its linked research issues. These are ideas, not delivered features.

### Self-hosting — 2/4

- [x] AXIOM-authored compiler emits native Linux ARM64 executables for its supported source subset: [axs stages 0-2](core/native/self/README.md).
- [x] Byte-identical bootstrap fixed point and supported-program cross-stage parity: [axs stage 3](core/native/self/README.md).
- [ ] Complete AXIOM-authored checker, modules and optimizer parity: axs stages 4-5.
- [ ] Complete exact native arithmetic and platform/runtime replacement: axs stages 6-7.

### Networking and distributed computation — 3/4

- [x] DHMP codec, carrier and protected-message foundations: [protocol](docs/AXIOM_DHMP.md), [message profile](docs/DHMP_MESSAGES.md).
- [x] Declared network authority and recorded/replayed operations: [Internet capabilities](docs/INTERNET.md), [trace contract](axiom_adapter/TRACE.md).
- [x] Executed relay and independently checked remote-computation foundations: [relay evidence](docs/DHMP_RELAY.md), [remote compute](docs/REMOTE_COMPUTE.md).
- [ ] Complete AXIOM-authored native networking/cryptography and target coverage: [self-hosting stage 7](core/native/self/README.md).

### AXIOM.Web — 0/4

- [ ] Implement browser navigation and document loading.
- [ ] Implement document layout/rendering and the initial compatibility profile.
- [ ] Implement and verify the browser sandbox and permission boundaries.
- [ ] Execute the agreed browser conformance profile on supported targets.

The [browser plan](web/README.md) is documented; these implementation checkpoints have not started.

</details>

Update the count, SVG and checklist together when evidence changes. Link the implementing PR and its
validation; closing an issue or adding a research proposal alone does not complete a checkpoint.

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

### Benchmark results

These are **recorded runs**, not fresh measurements of the latest commit. Compare each AXIOM/C pair
within its own row and test conditions; do not compare times between different machines or methods.

| Workload | AXIOM time | Matched C time | Peak RSS, AXIOM / C | Execution and evidence |
|---|---:|---:|---:|---|
| Segmented prime count to 100 million, 512 KiB bit window | 0.083 s | 0.087 s | 2.3 / 2.2 MB | Existing accelerated engine; [matched algorithm and recorded table](benchmarks/segmented-sieve/README.md). |
| Segmented prime count to 10 billion, 512 KiB bit window | 11.4 s | 9.39 s | 2.5 / 2.3 MB | 455,052,511 primes; one recorded run per large case on the documented Xeon 2.1 GHz environment. [Method](benchmarks/segmented-sieve/README.md). |
| N-Queens, N=17, eight-way symmetry, four threads | 6.114 s | 3.508 s | Not recorded here | 95,815,104 solutions; Linux cloud sandbox, four cores, GCC 13, C `-O3 -march=native`, best of three on 2026-12-02. [Matched implementations](benchmarks/nqueens/README.md). |
| Odd prime count to 10 million, specialized input | 11.822 ms | Not recorded in this run | Not recorded here | Standalone ARM64 executable; 664,579 primes; median of five executions including startup/output. [Recorded ARM64 run](https://github.com/Perry3Dnl/AXIOM/actions/runs/46906653290). |

The sieve and N-Queens rows use the existing engine's native accelerator, not the standalone ARM64
backend. The sieve's C reference has a faster 32 KiB-window result of 8.3 s at 10 billion; the table
above compares the same window size. The N-Queens numbers include AXIOM host startup/loading.
The small sieve advantage is specific to this recorded workload and environment, not a general language speed claim.

### Candidate memory improvements

Local x86-64 Linux, `cc -O2`, same compiled AXIOM workload before/after. Integration is tracked in
[#136](https://github.com/Perry3Dnl/AXIOM/pull/136) and [#138](https://github.com/Perry3Dnl/AXIOM/pull/138);
these measurements do not establish native ARM64/Android performance or an improvement against C.

| Workload | Before, median | After, median | Allocation/copy result | Raw evidence |
|---|---:|---:|---|---|
| Byte concatenation, n=262,144, 32 joins | 46.45 ms | 2.55 ms | CAT backing requests: 256 MiB to 16 MiB, 16x less. | [Seven samples per variant](https://github.com/Perry3Dnl/AXIOM/blob/70dc3f156e96ac851226854b5023e59dce83fdf0/benchmarks/memory/RESULTS.json). |
| Integer/range concatenation, n=262,144, 32 joins | 52.18 ms | 32.63 ms | CAT backing requests: 256 MiB to 128 MiB, 2x less. | [Same dataset and method](https://github.com/Perry3Dnl/AXIOM/blob/70dc3f156e96ac851226854b5023e59dce83fdf0/benchmarks/memory/RESULTS.json). |
| Snapshot updates, n=8,192, 128 updates | 5.38 ms | 1.65 ms | Faster packed copying; still 128 table copies and unchanged allocation counters. | [Eleven samples per variant](https://github.com/Perry3Dnl/AXIOM/blob/d5dff7ecbf9ec44c375b58017f74919a54428144/benchmarks/memory/SNAPSHOT_RESULTS.json). |

Timing runs include process startup and I/O, exclude one warm-up, and alternate before/after variants
without concurrent test/build jobs. Allocation counters come from separate diagnostic runs; backing
requests are not RSS or peak memory. See the [memory methodology](https://github.com/Perry3Dnl/AXIOM/blob/d5dff7ecbf9ec44c375b58017f74919a54428144/benchmarks/memory/README.md)
for correctness checks, baseline revisions and limits.

Physics work is tracked separately: [ARTP](benchmarks/rational-triangle-physics/README.md) has recorded
exact-state smoke checks and preliminary timings; [direct rational point updates #95](https://github.com/Perry3Dnl/AXIOM/pull/95)
and [DDDB #96](https://github.com/Perry3Dnl/AXIOM/pull/96) are scoped experiments, not complete fluid-simulation results.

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
