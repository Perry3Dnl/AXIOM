# Record and replay of effects

Status: implemented and executed on Linux (2026-12-01). Windows: compiled into `build_windows.cmd`, not built or run.

A program's only contact with the world is the `AxHost` services: `>Out`, `@Rnd`, `@In.line`, `@In.secret`, `>File`, `@File`, the `Scr` observation, and the clock read by time budgets (`@Clock`). `axiom_trace.c` wraps those services:

- **Record**: run the program against the real devices and write each service call, with everything the device answered, to a trace file.
- **Replay**: run the program again and answer each service call from the trace, in order, without touching any device. Output is still shown on stdout so you can see it, but the recording decides the result.

```sh
axiom-host --record run.axtrace program.axiom      # real devices; run.axtrace written as it goes
axiom-host --replay run.axtrace program.axiom      # no devices; same output, same result
axiom-host --record run.axtrace --record-secrets program.axiom   # also keep @In.secret lines
```

Uses: reproduce a bug report exactly (including the random bytes, the input typed and the screen seen); turn one real run into a regression test that needs no keyboard, display or randomness; check that a changed compiler or engine still makes the same effects for the same observations.

## Guarantees

- Real runs stay unpredictable. Recording takes `@Rnd` bytes from the real entropy source and only copies them into the trace. Replay reads entropy bytes from the trace and nothing else. There is no seed and no replay mode that generates entropy.
- Replay has no side effects other than stdout. `>File` is checked (same path, same bytes) and answered with the recorded result, but no file is written.
- Divergence is reported, never papered over. If the program asks for a different effect than recorded, writes different output, writes another file path or content, asks for a different entropy size or screen region, ends with a different result, or ends before the recording does, the run reports
  `{"status":"failed","issue":"F_REPLAY_DIVERGED","event":N,"detail":"..."}` with the 1-based event number, and exits 1.
- A run's own failure is part of the recording. A program that ended with `!Empty` replays to the same `!Empty` report and exit code.
- The trace is written and flushed one event at a time, so a run that crashes leaves a usable prefix. Replaying it ends with "the recording has no end event (truncated)" at the point where the crash happened.
- The program's size and FNV-1a hash are recorded. Replaying a different program is allowed (a recompiled program should make the same effects) and prints a `note` line on stderr. The effects decide pass or fail, not the bytes.

## Format 1

UTF-8 text, one event per line, fields separated by one space. Bytes are lowercase hex; `-` is empty.

```
AXTRACE 1 <program length> <program fnv1a64, 16 hex>
out <ok 0|1> <bytes>                         write_text
rnd <ok 0|1> <n> <bytes, n of them if ok>    entropy (n = 0 is the authorization check)
line <r -1|0|1> <bytes if r = 1>             read_line: 1 line, 0 end of input, -1 unavailable
secret <r> <bytes>  |  secret 1 * <length>   read_secret; the second form is redacted
file <r -1|0|1> <path bytes> <content bytes> write_file: 1 ok, 0 I/O failure, -1 denied
fread <r -1|0|1> <path bytes> <bytes if r = 1> read_file (@File[path]): the whole content; replay returns it and never reads the disk
dlist <r -1|0|1> <path bytes> <names if r = 1> list_dir (@Dir[path]): each name ended by a NUL, folders with a final /, in the host's order; replay returns them and never reads the disk
fop <r -1|0|1> <op> <path a> <path b>      file_op: 1 make_dir, 2 remove_file, 3 remove_dir, 4 rename a to b (b = a otherwise), 5 set mode 0755; replay answers r and never touches the disk
sbeg <ok> <w> <h>                            screen_begin
sread <ok> <x> <y> <w> <h> <rgb bytes>       screen_read
send                                         screen_end
clk <ok 0|1> <ms>                            clock_ms: monotonic milliseconds (time budgets, BUDGETS.md)
env <service id> <answer 0|1>                offers("Service") (ids in ENVIRONMENT.md)
mbo <r> <role> <size> <schema, 16 bytes> <corr> <handle, 0 unless r = 1>    mb_open (relay mailbox)
mbs <r> <handle> <record bytes>              mb_send; nothing is written during replay
mbr <r> <handle> <record bytes if r = 1>     mb_recv; the mailbox and its cursor are not touched during replay
dho <r> <a0> … <a7> <schema, 16 bytes> <handle, 0 unless r = 1>   dh_open (native DHMP, gpt/network-trace)
dhs <r> <handle> <payload bytes>             dh_send; nothing is sent during replay
dhr <r> <handle> <timeout> <capacity> <payload bytes if r = 1>    dh_recv; a recorded -3 timeout is replayed at once, without waiting
dhc <r> <handle>                             dh_close
http <r> <method> <url> <hash> <status> <head> <body>   dhmp_request / http, whatever carried it (docs/INTERNET.md); r one of 1 0 -1 -2 -4; hash: FNV-1a 64 of the header names and the body (header values are never written); head and body only for r = 1; replay sends nothing
tco <r> <host> <port> <timeoutMs> <handle>   dhmp_connect (a stream)
tcs <r> <handle> <bytes>                     dhmp_send on a stream
tcr <r> <handle> <timeoutMs> <max> <bytes if r = 1>   dhmp_recv on a stream (r -3: nothing arrived)
tcc <r> <handle>                             dhmp_close on a stream
dsv <r> <timeoutMs> <id> <method> <url> <head> <body>   dhmp_serve (docs/DHMP_MESSAGES.md); header values written as "*" unless --record-secrets; "- - - -" when r is not 1
dan <r> <id> <status> <hash>                 dhmp_answer; hash as for http, over the answer's header names and body
end <AxRunStatus> <failure name bytes> <instruction>
```

For the `dh` events, `r` is 1 ok, 0 I/O, -1 denied, -2 range, -3 timeout, -4 incompatible or malformed (`axiom_runtime.h`). Payloads are recorded in plain text, like every other byte in a trace, so a protected (PSK) profile needs its own rule before it is traced.

For the relay events, `r` is the `AxHost` status: 1 ok, 0 I/O, -1 denied, -2 range, -4 malformed peer record, -5 pending. Any other value from a host is recorded as 0, which the engine also reads as `!Io`. Replay compares the arguments (role, size, schema, correlation, handle, the record sent) with the recording and reports `F_REPLAY_DIVERGED` when they differ.

**Naming new events.** Use the service's prefix plus one letter for the call: `mb` + `o`/`s`/`r` for the relay mailbox, and likewise `dh` + `o`/`s`/`r`/`c` for `dh_open/send/recv/close` and `nt` + `s`/`r` for `net_send/net_recv`. Put the status first, then the arguments in call order, then what the call returned. Handles are recorded as numbers, so they must be logical (rule 2 below).

A service the real host does not offer is recorded as its denial (for example `rnd 0 0 -`), which is what the engine does when the service is missing. Replay therefore offers every service, and answers from the recording.

## Limits

- **Secrets.** `@In.secret` is recorded as its length only, unless `--record-secrets` is given. A redacted trace cannot be replayed past that point: replay reports `F_REPLAY_REDACTED`. With `--record-secrets` the secret is in the file in hex.
- **Traces are sensitive.** A trace holds everything the program saw and wrote, including `@Rnd` bytes. A trace of a password generator contains the password. Store traces like the data they contain.
- **Size.** Every byte is stored twice as hex. A full-screen observation of a 1920×1080 display is about 12 MB of trace. Replay loads the whole trace into memory and refuses traces over 256 MiB.
- **Same order only.** Replay serves events in recorded order. An engine that changes how often or in what order it calls the host (for example, reading the screen in two regions instead of one, or asking for entropy in other chunk sizes) diverges even when the program means the same thing. When such a change is intended, record the trace again.
- **One run, one thread.** The engine calls the host from one thread in program order, and the trace relies on that. A future host service that delivers events asynchronously must expose them as explicit calls whose answers can be recorded (see below).
- **Not a proof.** A matching replay shows that this run made the same effects for the same observations. It says nothing about other inputs.
- The program hash is FNV-1a: an identity hint, not a security check.

## Adding an effect (for example networking)

Every new device must be reachable only through an `AxHost` service, so that this layer sees it. For each new service:

1. Everything the program can learn from the call (status, bytes received, sizes, peer address, timeouts) comes back through the call's return value or out-parameters. Nothing reaches the program any other way.
2. Values the program holds that identify a resource (a connection or listener) are allocated in program order by the engine or host, such as 1, 2, 3, and not taken from the OS (socket numbers, ephemeral ports), unless they are returned by a call and so recorded.
3. Add a `rec_` and a `rep_` function and one event line to `axiom_trace.c`, extend the format table above, and add record, replay and divergence cases to `compiler/tests/test_trace.py`. Events the trace does not know are rejected as `F_TRACE_FORMAT`, so old engines refuse new traces instead of misreading them.

## Tests

```sh
make -C axiom_adapter
python3 compiler/tests/test_trace.py "$PWD/axiom_adapter/axiom-host"
```

18 cases: entropy, input, recorded failures, files (including that replay writes nothing), five kinds of divergence or malformed trace, secret redaction, a recompiled program, and screen observation. The screen case replays `compiler/tests/step3.axtrace`, recorded with `axiom-host-x11` on `Xvfb :77 -screen 0 64x48x24` painted by `compiler/tests/paint.c`, so the headless suite now checks the screen path without a display. To record it again:

```sh
Xvfb :77 -screen 0 64x48x24 -noreset & DISPLAY=:77 ./paint
DISPLAY=:77 axiom_adapter/axiom-host-x11 --record compiler/tests/step3.axtrace step3.axiom
```

Also run locally on 2026-12-01: the same tests on an AddressSanitizer and UBSan build, and 400 randomly corrupted traces replayed on that build (no crash, every one rejected with exit 1 or replayed).
