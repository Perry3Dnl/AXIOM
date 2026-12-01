# AXIOM Windows Adapter and shared execution host

> **v0.5 update (30 November 2026).** The engine now also runs **binary format 2**, produced by the
> AXIOM-C compiler in `../compiler/` (functions, structured values, failures, input, files, JSON,
> entropy, X11 screen). See `FORMAT.md` and the language manual in `../docs/`. Console input is now
> implemented (`@In.line`, `@In.secret`). The text below describes the original format-1 host and
> remains valid for format-1 programs.

This is a minimal native host, not a translator. Windows runs `WindowsAdapter.exe`; the host reads an unchanged `.axiom` binary and executes its registered operations. It does not generate C, C#, JavaScript, PowerShell, native executable files, or rewritten Windows-specific AXIOM programs. The same example bytes run through the shared core on Linux.

The runtime and adapter are implemented in C11 as native infrastructure, in accordance with AXIOM's documented host implementation boundary. The Python fixture writer only assembles binary test records. Neither is the application language that an AI is intended to generate.

## Windows build and run

The source requires the MSVC C11 compiler and Windows SDK. Open an **x64 Native Tools Command Prompt for Visual Studio**, then:

```bat
cd axiom_adapter
build_windows.cmd
WindowsAdapter.exe examples\hello.axiom
```

Expected output:

```text
AXIOM is running.
Even(42): true
```

`WindowsAdapter.exe examples\unicode.axiom` tests Unicode. Redirecting output to a file writes UTF-8 bytes; an attached Windows console receives UTF-16 through `WriteConsoleW`. Program filenames are opened through the wide-character Windows entry point. No console input or GUI is implemented.

**Windows build and execution are not verified:** the development environment is Linux and has neither MSVC/MinGW nor a Windows runner. This package includes the Windows source and build script, not a prebuilt Windows executable. The shared execution core and Linux host were built and tested locally. Windows console API behavior and MSVC warnings still need validation on Windows.

## Shared-core tests on Linux

```sh
cd axiom_adapter
make test
ASAN_OPTIONS=detect_leaks=0 make sanitize
./axiom-host examples/hello.axiom
```

The leak-detection setting is needed in this development environment because LeakSanitizer cannot operate under its tracing restrictions. AddressSanitizer and UndefinedBehaviorSanitizer are used; no successful leak check is claimed. `make test` uses Python 3 only as test tooling, not to execute AXIOM programs.

## Implemented path

1. The native CLI reads a `.axiom` file without rewriting it.
2. The loader validates its header, supported format/registry revision, UTF-8 constants, and capability requirements.
3. The validator checks the entire instruction sequence, record lengths, operand types, slot initialization, and explicit termination before any external output.
4. The shared engine dispatches four registered prototype operations: evenness, Boolean formatting, text output, and finish.
5. Text constants and formatting results use the existing scattered-block allocator. The runtime owns these allocations and releases replaced temporary text and final program state.
6. The host adapter writes text. Completion exits with status 0; supported failures return structured issue feedback to stderr and a nonzero process status.

The caller supplies the output callback. There is no dynamic collection loader yet. The console host supplies only its own stdout capability; a future permission model remains separate work.

## Scope and limits

- The instruction contract determines argument and destination counts; the wire records do not repeat them.
- Prototype capability IDs are assigned within registry revision 1 only; they are not a finalized global registry or previously illustrative IDs.
- Integer literals accept canonical arbitrary-length zigzag varints up to configured program resource limits. Evenness operates on them without truncation. General integer arithmetic and calculator division are **not implemented**.
- UTF-8 text, Booleans, Null input tags, and integer literal parsing exist. No current operation accepts Null; the validator rejects it where a non-null input is required.
- Resource policy: program file at most 4 MiB; at most 1024 slots and 1024 constants; memory arena 4096 blocks of 64 bytes with 2048 allocation slots. These are prototype backend limits, not language-wide numeric widths.
- Static validation guarantees currently cover this straight-line instruction model. There are no branches, loops, collection bodies, recursion, interactive input, native compilation, or multiprocessing.
- Memory ownership is managed for this fixed set of operations, not through a general ownership/lifetime inference engine.
- There is a small hardcoded contract registry. Persistent additions, version resolution across collections, and binary authoring tools for the AI remain foundation work.
- Issue names are prototype symbolic F outcomes, not final numeric assignments. External writes may partially complete before a host error; output is not transactional.
- The API expects immutable program bytes and trusted native callbacks for the duration of execution. This is not a hardened sandbox and cannot contain arbitrary native bugs or process termination.

See `FORMAT.md` for the exact experimental binary layout and `CAPABILITIES.md` for the implemented and planned inventory. Source files under `axiom_adapter` and `axiom_memory` are explicitly native runtime/test tooling. `.axiom` files are the application representation.
