# AXIOM tool server for AI models (MCP)

`axiom_mcp.py` lets an AI model write AXIOM the way a person would: check the program, read the
error, fix it, run it. It speaks the [Model Context Protocol](https://modelcontextprotocol.io/) over
stdin/stdout, so any MCP client (Claude Code, Claude Desktop, other agents) can use it.

Start with the guide: [docs/AI_GUIDE.md](../../docs/AI_GUIDE.md).

## Tools

| Tool | What it does |
|---|---|
| `axiom_check` | the shared checker (`compiler/axc.py`): ok, or errors with line:column, plus a hint for the usual fix |
| `axiom_run` | check, compile to native ARM64 code, run; stdout, exit code and its meaning, which native compiler built it |
| `axiom_context` | what can be written at a line:column (`axc.py --at`): names, domains, facts, callables, unproven checks |
| `axiom_modules` | every module full name |
| `axiom_interface` | a module's exports, preconditions and its exact pinned header line |
| `axiom_guide`, `axiom_examples` | the guide and its verified examples |

Resources: `axiom://guide`, `axiom://manual`, `axiom://native-gaps`, `axiom://examples/NAME`.
Programs are given as `source` (text) or `path` (a `.axc` file in the repository).

## Native only

`axiom_run` never interprets. It tries `core/native/arm64/bytecode_native.py`, then `axs`
(`core/native/self/axs.axc`, the compiler written in AXIOM). When neither realizes the program,
the answer lists both reasons. `axs` is built once from source with the documented bootstrap (the
engine runs `axs.axc` once) and kept in `~/.cache/axiom-mcp/`, keyed by the hash of `axs.axc`.
On ARM64 Linux executables run directly; elsewhere `qemu-aarch64` runs them (`apt install
qemu-user`). A program runs in an empty temporary folder that is removed afterwards. It is not a
sandbox: run the server only for programs you are willing to run on that machine.

## Setup

```sh
make -C axiom_adapter axiom-host          # once: needed to bootstrap axs
claude mcp add axiom -- python3 /path/to/axiom/tools/mcp/axiom_mcp.py
```

Other clients: a stdio server with command `python3` and argument
`/path/to/axiom/tools/mcp/axiom_mcp.py`. Python 3 standard library only.

## Protocol

Dual-era: requests carrying `_meta` with `io.modelcontextprotocol/protocolVersion` 2026-07-28 are
served statelessly, `server/discover` lists the versions, and clients that open with `initialize`
(2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05) get that handshake. Tested with the official
Python SDK client (mcp 2.3.0, which negotiated 2025-11-25).

## Verification

`python3 tools/mcp/axiom_mcp.py --self-check` runs every guide example through `axiom_run` and
compares its output and exit code with the lines written in the example, then talks to a second
copy of the server over a real stdio session (discover, tools, an error with its hint, a native
run, a pinned header, a refused version, the legacy handshake, a notification, a resource, a
context query). The workflow `.github/workflows/ai-tools.yml` runs it on an ARM64 runner.

## Why this file is not AXIOM yet

AXIOM programs can read lines and write text, so the protocol itself would fit in AXIOM. What is
missing is the work behind each tool: an AXIOM program cannot start another program, and the
checker is still `compiler/axc.py` (self-hosting stage 4). This server only connects those
existing tools to the protocol and adds no new Python dependency to the toolchain. Once `axs`
contains the checker, the natural home of the server is `axs` itself (a mode of the native
compiler), with no Python left.
