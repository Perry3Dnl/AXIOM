# Conformance cases

## One source across native platforms

Verified 2026-12-08: [the complete hosted run](https://github.com/Perry3Dnl/AXIOM/actions/runs/48054566354)
passed all twelve executions and the identical-source receipt check: Linux
x86-64/ARM64, Windows x86-64, Intel/Apple Silicon macOS and the Android x86-64 OS
emulator, each with optimized and reference native lowering. Windows ran on the
Windows Server 2025 runner. The source SHA-256 was
`7b5ed218ef57b1da40b186c5ce8a3e4fef4241d047e65cb2f4361bd61ac3f3ba`.

[platform.axc](platform.axc) is the same calculation test for Linux, Windows,
Android and macOS. Mathematical assertions live in AXIOM. The existing runner's
native mode uses the shared semantic checker and existing ARM64/x86-64 emitters;
the executable contains native instructions, without an AXIOM interpreter or
generated C. Bootstrap compilation remains Python.

Run on the current system (Python 3; macOS also needs Xcode Command Line Tools):

```sh
python3 conformance/run_conformance.py --native-target auto --output platform-results/optimized
python3 conformance/run_conformance.py --native-target auto --reference --output platform-results/reference
```

On Windows, use `python` instead of `python3` if needed. The test executable's
exit code is zero on success, 1..7 for the first failed group, 255 for an invalid
result code, or a nonzero OS failure if native arithmetic/domain checks trap.

| Target | Launch path |
|---|---|
| `linux-x64`, `linux-arm64` | Standalone ELF, direct exit syscall, non-executable stack |
| `windows-x64` | PE32+ using the existing packer, `ExitProcess`, x64 unwind records |
| `macos-x64`, `macos-arm64` | Shared emitted instructions embedded in assembly; Apple clang assembles and links a Mach-O executable through libSystem |
| `android-x64`, `android-arm64` | Standalone ELF pushed with adb to an explicitly selected device; its primary ABI must match, without binary translation |

Android example, after connecting a device or starting an emulator:

```sh
python3 conformance/run_conformance.py --native-target android-arm64 --android-serial SERIAL --output platform-results/android
```

The runner uses a unique temporary path under `/data/local/tmp` and removes the
remote executable after execution. It does not install an application or touch
app files. The Android workflow uses an x86-64 Android OS emulator; that result
does not establish physical-device or Android ARM64 execution.

To inspect all targets locally:

```sh
python3 conformance/run_conformance.py --native-target all --output platform-results/all
```

`results.json` records the source SHA-256, native lowering, target, host,
executable SHA-256, execution kind and outcome. `PASS` requires execution on the
matching OS/architecture. `NOT_RUN`, `NEEDS_MACOS`, `BUILT` and `FAIL` are distinct;
an incomplete matrix exits nonzero. `--build-only` succeeds only if every selected
executable was built; it never reports a test pass. macOS assembly can be prepared
on another host, but linking requires a Mac. Rosetta-hosted execution does not
count as native execution. Receipts describe this run, not permanent support.

The focused `platform-conformance.yml` workflow runs both native lowerings on
Linux x86-64/ARM64, Windows x86-64, Intel/Apple Silicon Macs and Android x86-64.
It runs only for relevant pull requests or a deliberate dispatch, with bounded
job times and seven-day JSON receipts. It does not publish binaries or deploy.
Git attributes pin the script's LF line endings, including on Windows. The final
verification job requires all twelve execution receipts and checks that every
source hash equals the checked-in script. Missing targets, duplicate receipts,
translated hosts and build-only results fail that verification. After downloading
the receipt artifacts into separate subdirectories, run the same check locally:

```sh
python3 conformance/run_conformance.py --native-reports receipts
```

Scope: exact operations within the current native scalar realization—signed
arithmetic boundaries, Euclidean division/remainder, N/B domains, branches,
short-circuiting, seven-argument calls, counted folds and bit operations. The
division identity covers 65 signed inputs with both divisor signs. This is not
full language or platform conformance: arbitrary-precision arithmetic, rationals,
collections, storage, permissions, UI, sensors and networking need their own
shared tests. iOS/iPadOS packaging and execution are not implemented here.
Negative loop indices remain a scalar lowering gap; this fixture generates the
signed identity inputs from a nonnegative loop index without changing the math.

Apple ABI references: [ARM64](https://developer.apple.com/documentation/xcode/writing-arm64-code-for-apple-platforms)
and [Intel](https://developer.apple.com/documentation/xcode/writing-64-bit-intel-code-for-apple-platforms).
The optimized ARM64 scalar emitter keeps stack alignment and leaves Apple's
reserved x18 untouched. These are command-line test launchers, not an Apple app
framework or an iOS backend.

## Language-neutral cases

`cases.json` is a language-neutral list of AXIOM-C programs with the result the manual says they must have. The idea comes from Perry's Unclaimable `conformance/cases.json`: one file of cases that any implementation can be checked against, whatever language it is written in.

[cases_test.axc](cases_test.axc), written in EXONOMS, runs every case on AXIOM's own toolchain: axcheck (the shared checker), then axs, then the native executable. axiom-test runs it (workflow "Tests written in AXIOM"):

```sh
sh tools/test/build.sh
tools/test/build/axiom-test conformance
```

On 2026-12-25, 44 of the 56 cases pass on axs. The other 12 are listed in `gaps()` in the test, each with what axs still lacks: the Hex2 representation, `dec(BoolText, …)`, `mean`, and `!Range` when 1/2 is narrowed to `I`. A gap must fail. Once one passes, the test fails until its line is removed. axs ends every failure that reaches `main` with exit 1 and does not yet say which failure it was, so for `failed` cases the test checks exit 1 and the output printed before the failure. `expect.issue` is not checked yet. Until 2026-12-25 the cases ran on the C engine (`axiom_adapter/axiom-host`) through the Python runner.

Rules for adding a case:

- Derive `expect` by reading the manual section in `manual`, never by recording what the implementation prints. If the implementation disagrees, that is a finding: either fix it or add `known_divergence` with the reason. The runner counts such a case as passing while it fails, and fails the run once it passes, so the note gets removed.
- `expect.status` is `ok` (exact `stdout`, exit 0), `failed` (`main` ends with `issue`; `stdout` is what was printed before it) or `compile_error`.
- Prefer one behaviour per case, with an id that names it.
- No host-dependent effects (screen, input, network, entropy). Those stay in `compiler/tests/`.

Findings from the first run (2026-12-01):

- `mean([])` was rejected by `axc` ("prelude: '+' expects numbers, got N and Any"), although manual section 1 types `[]` as `Seq[T]` for any T. Fixed on 2026-12-01: arithmetic on an element of unknown type is treated like a not-yet-known recursive result. The same fix lets a comprehension over recursive calls be summed.
- The manual's binding-strength table (section 3) does not list `as`. `axc` binds it tighter than `/`, so `1/2 as I` means `1/(2 as I)` and prints `1/2`. The cases use parentheses. The manual should state the binding strength of `as`.
