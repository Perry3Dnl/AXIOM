# AXIOM tool server for AI models (MCP), written in AXIOM

`axiom_mcp.axc` lets an AI model write AXIOM the way a person would: check the program, read the
error, fix it, run it. It speaks the [Model Context Protocol](https://modelcontextprotocol.io/) over
stdin/stdout, so any MCP client (Claude Code, Claude Desktop, other agents) can use it. The server
is an AXIOM program. `axs`, the compiler written in AXIOM, compiles it to a native ARM64 Linux
executable. It uses `run_process` and `program_args` ([docs/PROCESSES.md](../../docs/PROCESSES.md))
to drive the toolchain.

Start with the guide: [docs/AI_GUIDE.md](../../docs/AI_GUIDE.md).

## Build and connect

```sh
sh tools/mcp/build.sh            # writes tools/mcp/build/axiom-mcp (and axs1 and axiom-test, which it uses)
claude mcp add axiom -- /path/to/axiom/tools/mcp/build/axiom-mcp /path/to/axiom
```

In this repository Claude Code finds the server by itself: `.mcp.json` names `tools/mcp/serve.sh`,
which builds the server when it is missing or out of date (a few seconds) and starts it, under
qemu-aarch64 on a machine that is not ARM64. `.claude/settings.json` enables it. For sessions that do
not start in this folder, add it once for the user:
`claude mcp add --scope user axiom -- sh /path/to/axiom/tools/mcp/serve.sh`.

By hand: on a machine that is not ARM64, put `qemu-aarch64` in front (`apt install qemu-user`):
`claude mcp add axiom -- qemu-aarch64 /path/to/axiom/tools/mcp/build/axiom-mcp /path/to/axiom`.
The one argument is the repository root. Other clients: a stdio server with that command line.

`build.sh` follows the documented bootstrap. The engine runs `axs.axc` once to write `axs1`, the
shared checker checks the server, and `axs1` compiles it. The same steps are in
`core/native/self/compile-checked.sh`.

## Tools

| Tool | What it does |
|---|---|
| `axiom_check` | the shared checker (axcheck, written in AXIOM: `core/native/self/axcheck.axc`): ok, or errors with line:column, plus a hint for the usual fix |
| `axiom_run` | check, compile to native ARM64 code (or WebAssembly with `target: "wasm"`), run under bounds; stdout, stderr, exit code, `kind` and meaning, which compiler built it |
| `axiom_test` | run test programs (`axiom.test`, or `#>`/`#<`/`#exit` lines) with the AXIOM test runner `tools/test/axiom_test.axc`; per program `ok`, `kind`, checks and every failed check with got/expected |
| `axiom_context` | what can be written at a line:column (`axcheck --at`): names, domains, facts, callables, unproven checks |
| `axiom_modules` | every module full name (`axcheck --list-modules`) |
| `axiom_interface` | a module's identity, exact pinned header line, uses, exports and preconditions (`axcheck --interface`) |
| `axiom_look` | what to know before writing (`axcheck --look`): a feature by any word for it, what is in a file, one definition with what it uses, a module |
| `axiom_guide`, `axiom_examples` | the guide and its examples |

Resources: `axiom://guide`, `axiom://manual`, `axiom://native-gaps`, `axiom://examples/NAME`.
Programs are given as `source` (text) or `path` (a `.axc` file, relative to the repository root;
for `axiom_test` also a folder, meaning every `*_test.axc` in it). A path is resolved, links
included, and refused unless it lies inside the repository.

## Results for machines

Every run and test result has `ok` and a `kind`:

| kind | meaning |
|---|---|
| `ok` | it ran and passed |
| `check_rejected` | the shared checker refused it (errors with line:column and hints) |
| `compile_rejected` | the checker accepted it but no native compiler realizes it (each compiler's reason) |
| `assertion_failed` | an `axiom.test` check failed (`failed_checks`: name, got, expected) |
| `axiom_failure` | an AXIOM failure reached `main` (exit 1). `failure` is null: native code does not name it yet |
| `beyond_native` | exit 3: a value beyond 63-bit integers, or stack or memory full |
| `timeout` | stopped at the time limit |
| `output_limit` | stdout, stderr or a written file reached `max_output_bytes` |
| `exit_mismatch`, `output_mismatch` | a test's `#exit` or `#>` lines were not met |
| `process_failure` | it could not start, or a signal ended it |
| `unavailable` | the target needs something the server lacks (node for WebAssembly); nothing ran |

A missing tool or an unsupported target is never reported as `ok`.

## Native only

`axiom_run` never interprets. `axs`, the compiler written in AXIOM, compiles the checked program; the
checker writes the JSON hints axs needs. When axs cannot realize the program, the answer gives its reason. With `target: "wasm"`, `axs`
writes WebAssembly and `node web/wasm/run.mjs` runs it. `axiom_test` uses the same compilers
through the test runner.

## Bounded execution

What the server guarantees for every program it runs:

- **Explicit arguments.** Programs are started with `run_process` and an argument list. No shell
  parses anything from a request (the one `sh -c` is a fixed string that changes folder and
  `exec`s its arguments).
- **Paths.** A `path` must resolve inside the repository. Given `source` is written to a fresh
  temporary folder.
- **Time.** `timeout -k 2 SECONDS` (default 10, at most 120 per program). At the limit the whole
  process group gets SIGTERM, then SIGKILL two seconds later, so children do not outlive it.
- **Output.** `prlimit --fsize` caps stdout, stderr and every file the program writes at
  `max_output_bytes` (default 1 MiB, at most 16 MiB). Output goes to memory files, so the cap holds
  there too; going past it ends the program (`output_limit`).
- **Cleanup.** The program runs in an empty temporary folder. Files it writes are listed, then the
  folder is removed.

What it does not do: it is not an operating-system sandbox. The program runs as the server's user,
can read what that user can read, and has no memory limit (qemu reserves large address ranges).
The language checks still hold: a program only has the effects its checked signature declares, and
budgets (`docs/BUDGETS.md`) bound steps and cells inside the language. Those are not OS isolation.
Run the server only for programs you are willing to run on that machine.

## What is still not AXIOM

The server is AXIOM, and so are all the tools it starts: the checker (axcheck, also for
`axiom_context`, `axiom_modules` and `axiom_interface`), the compiler (axs) and the test runner. Starting the tools now goes through
`run_process`, so nothing in the server has to change except the command it starts.

## Protocol

The server is dual-era:

- Requests that carry `_meta` with `io.modelcontextprotocol/protocolVersion` 2026-07-28 are served
  statelessly.
- `server/discover` lists the supported versions.
- A request for an unknown version gets error -32022 with the supported list.
- Clients that open with `initialize` (2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05) get that
  handshake.

The JSON reader works on bytes and checks every bound, because a failure that reaches `main`
would end the server. It decodes string escapes, `\u` and surrogate pairs included. When input
ends, `@In.line` is `!Empty`, and the server stops there (exit 1).

## Verification

`tools/mcp/build/axiom-mcp ROOT --self-check` is the check, and it is written in AXIOM. It runs
every guide example through the same code as `axiom_run` and compares the output and exit code
with the lines written in the example. Then it sends 16 protocol requests through the server's
own handler, and 11 requests for the write, check, test and correct loop (fixtures in
`tools/mcp/fixtures`). They cover:

- discover and the tool list
- an error with its hint
- a native run and a pinned header
- a refused version and the legacy handshake
- notifications, a resource and a context query
- a request with `\u` escapes and an emoji
- an unknown method and a malformed line
- a failing test (`assertion_failed` with got/expected), the corrected test passing, a folder of
  tests, test source the checker refuses, and the same test as WebAssembly
- a run refused by the checker, the time limit (`timeout`), the output limit (`output_limit`), a
  WebAssembly run, a path outside the repository, an unknown target

It ends with `!Failed` if anything failed. `.github/workflows/ai-tools.yml` builds the server and
runs it on an ARM64 runner. The official MCP Python SDK client (mcp 2.3.0) was also used against
it locally, under qemu-aarch64, for every tool.
