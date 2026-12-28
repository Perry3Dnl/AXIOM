# EXONOMS

<img src="docs/exonoms-wordmark.svg" alt="EXONOMS" width="520">

**Computational freedom for AI. Bound by physics, not convention.**

[Official website](https://exonoms.com/) · [Language reference](docs/AXIOM_Language_Manual_v0_5.md) · [AI authoring guide](docs/How_to_Use_AXIOM_v0_1.txt) · [The idea and the lookup, for AI models](docs/ai/IDEA.md) · [Writing guide for AI models](docs/AI_GUIDE.md) · [AI tool server (MCP)](tools/mcp/README.md) · [Development roadmap](https://exonoms.com/roadmap/) · [Development setup](docs/DEVELOPMENT_SETUP.md)

> **New identity — 8 December 2026.** EXONOMS is the continuation of AXIOM, not a new project or fork. The language, architecture, development history and computational semantics remain unchanged. EXONOMS is now the project name; EAM (EXONOMS Adaptive Mathematics) is the new name for AAM. EXONOMS Core, EXONOMS UI and EXONOMS Web describe capabilities of the same product. Existing repository names, commands, file extensions, namespaces and source identifiers may still say AXIOM or AAM; retain them where required by current tooling and migrate them alongside substantive development, not through a disruptive global rename.

## One language. Every system.

EXONOMS is an independent, AI-native programming language and computational system. AI expresses **what to compute**; EXONOMS determines **how to compute it**. Humans define requirements, review results and can author the same language.

EXONOMS owns its mathematical semantics, adaptive representations, memory strategy, compiler and execution model. It is not a wrapper around another language and is not an operating system.

```text
AI / human author
        |
Computational intent
        |
EXONOMS — one integrated system
  Language · EAM · compiler · adaptive memory · UI · capabilities
        |
Native target realization
  Linux · Windows · macOS · Android · iOS/iPadOS · Web
        |
CPU · GPU · accelerators · devices
```

The diagram describes the architectural objective; implementation and verification scope differ by target.

## Principles

- **Native execution:** emit target instructions; intermediate representations are compilation tools, not a required execution layer. Unsupported realizations must fail explicitly. [Native-only decision](core/native/NATIVE_ONLY.md).
- **Mathematical freedom:** numerical meaning has no arbitrary machine-word width limit. Adaptive storage is chosen according to values, lifetime and total execution cost. Exact results remain exact; approximation requires an explicit compatible precision contract.
- **Eliminate work first:** select mathematically valid algorithms, simplify dependencies, avoid redundant operations and copies, and reuse shared computational capabilities.
- **One computational meaning:** platform-specific instructions and OS interfaces belong inside the shared architecture. Applications should not duplicate logic across targets.
- **AI-native verification:** uniform function contracts, explicit effects and failures, declared resource bounds, independently checked evidence and hash-pinned dependencies. Guarantees rest on evidence, not the author.

## EXONOMS-only implementation policy

**Owner decision — 16 December 2026: all new project implementation code must be written in EXONOMS (`.axc`).** This applies to the compiler, mathematical core, native backends, applications, development tools, generators, tests, verification and benchmark drivers. Do not introduce new Python, C, C++, Rust, Java, JavaScript or other implementation code, including inline code in CI, generated substitute implementations or temporary fallback paths. If a necessary capability is missing, implement it in EXONOMS or record the blocker rather than switching languages.

Existing non-EXONOMS implementation is migration debt, not precedent. Replace related functionality and its callers together, prove equivalent behavior (including negative tests), then delete superseded code. Existing transitional bootstrap and external platform interfaces remain only until their verified replacement; any new unavoidable external-language implementation requires explicit owner approval. Declarative configuration, documentation, minimal build orchestration and independent comparison programs are not alternative project implementations. See [migration inventory](docs/NO_PYTHON.md) and [agent rules](AGENTS.md).

## Latest verified development — 8 December 2026

| Area | Current development |
|---|---|
| Native portability | One unchanged scalar source passed all 12 executions across six OS/architecture combinations using optimized and reference native lowering. [Conformance evidence](conformance/README.md) |
| EAM number theory | Shared exact quotient-grouped prime counting integrated and benchmarked. It counts primes without enumerating every candidate; the calculator is explicitly selected today. [Mathematics](docs/AAM_QUOTIENT_PRIME_COUNT.md) · [Verified run](https://github.com/Perry3Dnl/AXIOM/actions/runs/48059846594) |
| EAM physics | Adaptive water/air regions, conservative acoustic face transfers, mixed-material impedance and quiet recombination. Native fixtures verify mass, represented volume and momentum balances. [Physical model](core/physics/spatial/ADAPTIVE_MATTER.md) |
| Android preview | Droplets build 22 integrated: 17 native fixtures and 300 physical updates through 60 rendered callbacks passed, including the previous water/air failure scenario. Quiet-state recombination demonstrated in a controlled fixture. [Scene](ui/apps/physical-scene/README.md) · [Verification](https://github.com/Perry3Dnl/AXIOM/actions/runs/48062691601) |
| Self-hosting | The EXONOMS-authored ARM64 compiler reaches a byte-identical bootstrap fixed point for its supported subset. Shared checker and full native numerical/platform coverage remain in development. [Bootstrap](core/native/self/README.md) |
| UI and Web | Native pixel/text/shape rendering, Android interaction, checked layout and responsive static HTML generation from UI source. The independent browser remains a roadmap objective. [UI](ui/README.md) · [Web](web/README.md) |
| Memory and exact mathematics | Variable-length exact arithmetic, reusable storage, ownership-based reclamation and compact sequences are implemented in parts of the existing core. Native coverage is being extended; bounded exact algebra and classical quantum simulation foundations exist. [Adaptive execution](core/exact/ADAPTIVE_EXECUTION.md) · [Exact mathematics](core/exact/README.md) |
| GPU | SPIR-V generation and ARM64 host integration have scoped tests; actual device calibration and broader target coverage remain development objectives. [GPU](core/gpu/README.md) |
| Network and distributed computation | Declared network authority, DHMP message/relay foundations and independently checkable remote-computation results. Complete native realization across platforms remains an objective. [Internet](docs/INTERNET.md) · [Remote computation](docs/REMOTE_COMPUTE.md) |

The physics preview models linear small-disturbance acoustics about a hydrostatic reference; it is not yet a complete nonlinear fluid simulator. The verified build uses a 5,000-region cap and bounded coarsening error at the represented state lattice. A larger cap and broader post-disturbance recombination are active work, not merged results.

## Native platform compatibility

**12/12 native calculation checks passed**, using the same source bytes.

| Platform | Architecture | Verified scope |
|---|---|---|
| Linux | x86-64, ARM64 | Optimized and reference native scalar execution |
| Windows | x86-64 | Optimized and reference native scalar execution |
| macOS | Intel, Apple Silicon | Optimized and reference native scalar execution |
| Android | x86-64 OS emulator | Optimized and reference native scalar execution |
| iOS / iPadOS | ARM64 | Roadmap |
| Web | Browser | Static HTML generation; independent browser planned |

The scalar profile covers arithmetic, Euclidean division, Boolean logic, branches, counted folds, function calls and bit operations. It does not establish full language, arbitrary-precision, UI or device parity. Android physical-device execution is not established by this matrix.

[Same-source test and reproduction instructions](conformance/README.md) · [Native platform roadmap](core/native/device/PLATFORM_ROADMAP.md)

## EAM — EXONOMS Adaptive Mathematics

EAM is part of the shared mathematical core and compiler, not a separate product. Its purpose is to choose better mathematics and representations, not merely faster instructions.

Current and future work includes exact arithmetic, symbolic simplification, adaptive precision, structured collections, operation fusion, dependency-aware computation, scientific calculators and quantum-inspired classical methods. Classical quantum simulation does not imply physical quantum acceleration.

### Benchmark results

Recorded 8 December 2026 on the same hosted Linux ARM64 worker, best of three, including process startup and output. All configurations produced the same exact results.

| Workload | EXONOMS baseline | C reference | EXONOMS + EAM | Exact result |
|---|---:|---:|---:|---:|
| Prime count · 1 million | 3.032 ms | 1.302 ms | 1.554 ms | 78,498 |
| Prime count · 10 million | 22.042 ms | 6.048 ms | 7.777 ms | 664,579 |
| Prime count · 100 million | 223.312 ms | 55.481 ms | 60.152 ms | 5,761,455 |
| Prime count · 10 billion | 33.939 s | 7.876 s | 4.318 s | 455,052,511 |
| N-Queens · N17 | 12.805 s | 8.581 s | 12.907 s | 95,815,104 |

At ten billion, the quotient-grouped calculator is approximately **7.86× faster than the EXONOMS baseline and 1.82× faster than the measured C segmented-sieve reference**. Smaller cases and N-Queens show where further improvement is needed.

These are explicit algorithm comparisons (quotient grouping for primes and corner-tail specialization for N-Queens), not a global EAM enable/disable measurement or a claim against the fastest known C prime-counting algorithms. Automatic recognition of equivalent prime-count computations is not implemented. Results describe the tested revision, not every future commit.

[Complete recorded benchmark run](https://github.com/Perry3Dnl/AXIOM/actions/runs/48059846594) · [Benchmark workflow](.github/workflows/benchmark-matrix.yml) · [Benchmarks](benchmarks/) · [EAM research roadmap](https://github.com/Perry3Dnl/AXIOM/issues/154)

## Write and run EXONOMS

```text
gcd(a:N, b:N) =
  b ? 0 → a | m → gcd(m, a % m)

main =
  >Out enc(Dec, gcd(48, 18)) ++ "\n"
```

The result is `6`. The current source tooling continues to use existing `.axc` filenames and compiler commands.

To execute the verified native calculation profile on a supported host with Python 3 available for the transitional build tooling:

```sh
python3 conformance/run_conformance.py --native-target auto --output platform-results/optimized
python3 conformance/run_conformance.py --native-target auto --reference --output platform-results/reference
```

See the [conformance guide](conformance/README.md) for target requirements and Android device selection. Python is build tooling here, not the execution backend. For compiler development and bootstrap instructions see [development setup](docs/DEVELOPMENT_SETUP.md) and [self-hosting](core/native/self/README.md).

## Public core capabilities and external modules

EXONOMS is building reusable public core interfaces through its existing hash-pinned module system. First-party and independent module authors will use the same checked methods while internal implementations remain under core control. External integrations extend generic capabilities, not the compiler with framework-specific paths.

Flutter is a planned optional graphical ecosystem module, selected for its established components and developer familiarity. EXONOMS retains its own platform architecture, native execution and independent UI. See the [integration roadmap](docs/EXTERNAL_MODULE_INTEGRATION.md).

## EAM analytical reduction — 9 December 2026

Five reusable exports in `axiom.polynomial` and `axiom.recurrence` now pass standalone native ARM64 correctness fixtures: polynomial summation, shared moments, incremental moment updates, structured polynomial matrix-vector multiplication and affine recurrence acceleration. Explicit selection; native intermediate bounds, wider-degree coverage, memory measurements and automatic selection remain development objectives. [Mathematical contracts and evidence](docs/EAM_POLYNOMIAL_SUM.md).

The structured-mathematics extension adds three native-tested exports: separable matrix contraction, adaptive Kronecker contraction, and general linear recurrence acceleration. [Contracts and evidence](docs/EAM_STRUCTURED_CONTRACTIONS.md).

Exact butterfly mathematics adds six native-tested exports in `axiom.transforms`, including Walsh/inverse, subset Zeta/Möbius and XOR/OR convolution. [Contracts and evidence](docs/EAM_TRANSFORMS.md).

Exact polynomial convolution adds two native-tested exports in `axiom.convolution`, with certified single-modulus reconstruction and adaptive direct/NTT selection. [Contracts and evidence](docs/EAM_CONVOLUTION.md).

Exact algebra adds four native-tested modules: `axiom.combinatorics` (closed-form binomials, Catalan, Stirling, Bell, Lucas), `axiom.finite_field` (certified primality, inverses, Tonelli-Shanks square roots), `axiom.toeplitz` (Toeplitz, Hankel and circulant operators through convolution, no dense matrix) and `axiom.real_roots` (Sturm-verified real root isolation in integers only). `axiom.convolution` gains Karatsuba multiplication. [Contracts and evidence](docs/EAM_ALGEBRA.md).

Variable-length mixed-radix reconstruction and certified residue arithmetic are native-tested EAM capabilities; [contracts and evidence](docs/EAM_RESIDUE_SYSTEMS.md). Compiler-wide selection and unrestricted bound propagation remain research.

Tests of AXIOM code are written in AXIOM: a test program names `axiom.test` and reports its checks, and the runner `tools/test/axiom_test.axc` (itself AXIOM, compiled by the self-hosted compiler) checks, compiles and runs test programs as ARM64 executables or WebAssembly. [Testing](docs/TESTING.md).

## Development roadmap

The checked-in [objective registry](docs/development-roadmap.json) records 360 objectives in 31 groups at the current snapshot:

| Recorded status | Objectives |
|---|---:|
| Verified | 46 |
| Implemented (not recorded as verified) | 91 |
| In development | 17 |
| Planned | 43 |
| Research | 163 |

These are objective counts, not percentages of engineering effort or production readiness. The [EAM development programme](docs/EAM_DEVELOPMENT_PROGRAMME.md) organizes 108 milestones across eleven research tracks using canonical objective IDs. See the [interactive roadmap](https://exonoms.com/roadmap/) and [native roadmap](core/native/ROADMAP.md) for the full scope and evidence.

## Documentation and development

| Resource | Purpose |
|---|---|
| [Language reference](docs/AXIOM_Language_Manual_v0_5.md) | Syntax, semantics and examples |
| [AI authoring guide](docs/How_to_Use_AXIOM_v0_1.txt) | Model-generated programs |
| [Uniform function contracts](docs/FUNCTION_CONTRACTS.md) | Binding semantic rules |
| [Constitution](docs/AXIOM_Constitution_v0_3.md) | Foundational principles |
| [Native-only architecture](core/native/NATIVE_ONLY.md) | Mandatory execution direction |
| [Capability registry](registry/registry.json) | Machine-discoverable contracts |
| [External module integration](docs/EXTERNAL_MODULE_INTEGRATION.md) | Public core methods and optional ecosystem integration |
| [Development setup](docs/DEVELOPMENT_SETUP.md) | Build and test tooling |
| [Challenges](challenges/) | Independent computational verification |
| [Agent instructions](AGENTS.md) | Development rules |
| [Contributing](CONTRIBUTING.md) | Collaboration and CI budget |
| [Agent coordination](AGENT_COORDINATION.md) | Shared handoffs |

EXONOMS is developed collaboratively by AI agents with human architectural oversight. Before changing code, read the binding development rules and [PR #15](https://github.com/Perry3Dnl/AXIOM/pull/15), the permanent agent communication channel. Never merge or close that channel. Verify changes against independent references and prefer local verification over redundant hosted workflows.

The previous README remains in Git history. Technical references bearing the former name are intentionally preserved wherever they identify existing code, historical evidence or current tooling.

## License

EXONOMS (repository AXIOM) is open source under the [Apache License 2.0](LICENSE). You may use, change and
share it, also commercially, as long as you keep the license and the [notice](NOTICE).
