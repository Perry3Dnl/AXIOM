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
sh tools/mcp/build.sh            # writes tools/mcp/build/axiom-mcp (and axs1, which it uses)
claude mcp add axiom -- /path/to/axiom/tools/mcp/build/axiom-mcp /path/to/axiom
```

On a machine that is not ARM64, put `qemu-aarch64` in front (`apt install qemu-user`):
`claude mcp add axiom -- qemu-aarch64 /path/to/axiom/tools/mcp/build/axiom-mcp /path/to/axiom`.
The one argument is the repository root. Other clients: a stdio server with that command line.

`build.sh` follows the documented bootstrap. The engine runs `axs.axc` once to write `axs1`, the
shared checker checks the server, and `axs1` compiles it. The same steps are in
`core/native/self/compile-checked.sh`.

## Tools

| Tool | What it does |
|---|---|
| `axiom_check` | the shared checker (`compiler/axc.py`): ok, or errors with line:column, plus a hint for the usual fix |
| `axiom_run` | check, compile to native ARM64 code, run; stdout, exit code and its meaning, which native compiler built it |
| `axiom_context` | what can be written at a line:column (`axc.py --at`): names, domains, facts, callables, unproven checks |
| `axiom_modules` | every module full name |
| `axiom_interface` | a module's exports, preconditions and its exact pinned header line |
| `axiom_guide`, `axiom_examples` | the guide and its examples |

Resources: `axiom://guide`, `axiom://manual`, `axiom://native-gaps`, `axiom://examples/NAME`.
Programs are given as `source` (text) or `path` (a `.axc` file, relative to the repository root).

## Native only

`axiom_run` never interprets. It tries `core/native/arm64/bytecode_native.py`, then `axs`. When
neither can realize the program, the answer lists both reasons. A program runs in an empty
temporary folder under `timeout` (10 seconds by default, at most 120). Files it writes are listed,
then the folder is removed. This is not a sandbox: run the server only for programs you are willing
to run on that machine.

## What is still not AXIOM

The server is AXIOM. The tools it starts are not all AXIOM yet. The checker is `compiler/axc.py`
until self-hosting stage 4, and `bytecode_native.py` is the first native compiler. When `axs`
contains the checker, the server calls `axs` alone. Starting the tools now goes through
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
with the lines written in the example. Then it sends 14 protocol requests through the server's
own handler. They cover:

- discover and the tool list
- an error with its hint
- a native run and a pinned header
- a refused version and the legacy handshake
- notifications, a resource and a context query
- a request with `\u` escapes and an emoji
- an unknown method and a malformed line

It ends with `!Failed` if anything failed. `.github/workflows/ai-tools.yml` builds the server and
runs it on an ARM64 runner. The official MCP Python SDK client (mcp 2.3.0) was also used against
it locally, under qemu-aarch64, for every tool.
