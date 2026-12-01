# Environment queries

Status: increment 1 implemented and executed on Linux (2026-12-01). Windows: written, not built.

An AI writing an AXIOM program should not have to guess what the machine it runs on offers. `axiom-host --describe` answers that before any program is written or run. It prints one JSON object and exits 0:

```json
{"host":"axiom-host","os":"linux","formats":[1,2],"format2_opcodes":{"min":1,"max":54},
 "limits":{"program_bytes":4194304,"trace_bytes":268435456},
 "services":{"Out":{"offered":true},"Rnd":{"offered":true},
             "In":{"offered":true,"terminal":false},"In.secret":{"offered":true,"hidden":false},
             "File":{"offered":true,"write":true,"read":false},"Scr":{"offered":false,"built":false}},
 "trace":{"format":1,"record":true,"replay":true}}
```

| Field | Meaning |
|---|---|
| `formats`, `format2_opcodes` | Program formats and the opcode range this engine accepts. A program using a higher opcode is rejected at load. |
| `limits` | Largest program file, and largest trace accepted by `--replay`. |
| `services.X.offered` | Whether using device X can succeed at all. `false` means the program will get `!Deny`. |
| `In.terminal` | Whether stdin is an interactive terminal. When it is false, input is redirected, and `In.secret.hidden` is false because there is no echo to hide. |
| `Scr.built` | Screen support was compiled in (the `axiom-host-x11` build). `offered` also requires a display that can be opened now. |
| `trace` | Record/replay support and trace format (`TRACE.md`). |

## How the answers are found

Every answer comes from a probe that has no visible effect: one byte of entropy is drawn and discarded, the display is opened and closed without grabbing it, and stdin is checked with `isatty` (`GetConsoleMode` on Windows). No file is created and no input is read.

## Limits

- **A snapshot, not a promise.** The display can go away, and a file write can still fail with `!Io` or `!Deny` for that particular path. `offered: true` means a call can succeed, not that it will.
- **`File` is shown as offered without a probe**, because checking every path is not possible. `read: false` states that the language has no file reading yet.
- **Host-level only.** A program cannot ask these questions from inside AXIOM yet.

## Next increment: asking from inside a program

A built-in such as `offers(Scr) : B @Env` lets a program choose a path without first failing. This needs:
- one format-2 opcode, to be listed in the opcode table in AGENT_COORDINATION.md before it is taken (see #7);
- one optional `AxHost` callback `offers(context, service)`;
- one `env` trace event, because the answer is an observation and replay must serve the recorded one.

It is not part of this increment.

Test: `python3 compiler/tests/test_describe.py axiom_adapter/axiom-host` (8 checks).
