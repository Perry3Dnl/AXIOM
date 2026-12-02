# Ordinary internet: http, tcp and JSON

Status: implemented and tested on Linux (OpenSSL 3) and Windows (WinHTTP); provisional opcodes 77–82.

DHMP is AXIOM's own protocol. This is the other half: an AXIOM program talking to the normal
internet, such as a web API, by itself. Nothing in between: no C glue, no script, no other
language. The engine checks every argument; the host does the sockets and TLS.

## What a program can write

```
http(method:Text, url:Text, headers:Seq[{name:Text, value:Text}], body:Text[, timeoutMs:N])
    : {status:N, headers:Seq[{name:Text, value:Text}], body:Text}   !Deny !Io !Range !Parse  @Net
tcp_open(host:Text, port:N, timeoutMs:N) : N                         !Deny !Io !Range         @Net
tcp_send(h:N, data:Bytes) : B                                        !Deny !Io !Range         @Net
tcp_recv(h:N, max:N, timeoutMs:N) : Bytes                            !Deny !Io !Range !Empty  @Net
tcp_close(h:N) : B                                                   !Deny !Io !Range         @Net
dec(Json[T], text:Text) : T                                          !Parse
```

- **http** is one HTTP/1.1 exchange over `http://` or `https://`. Every status (200, 401, 404, 500)
  is a result, not a failure; the program decides. Redirects are not followed (a 3xx comes back with
  its `location` header). Header names come back lower-case, values without surrounding blanks.
  The timeout defaults to 30 s and may be at most 600 s.
- **tcp_*** is a plain TCP connection. `tcp_recv` returns 1 to `max` bytes as they arrive, `[]` when
  the other side has closed, and `!Empty` when nothing arrived in time. Handles are program-local
  numbers; a closed or unknown handle is `!Range`.
- **dec(Json[T], t)** reads JSON into the domain T (N, I, U8, Q, B, Ch, Text, Seq[…], records, and
  type names for those). Fields of a JSON object that T does not name are skipped, so a program
  only names what it reads. A field T names must be there exactly once. Numbers are read exactly:
  for an integer domain the value must be integral (2.0 and 2e3 are fine, 2.5 is not). Q also
  accepts the `"n/d"` text that `enc(Json, …)` writes. `null` fits no domain. Inside T the name
  `Json` means "any value, kept as its own JSON text": for parts whose shape varies, such as the
  content blocks of a Messages API answer (thinking, text, tool use), which the program then reads
  one by one by their `type`.

Failures, in plain words:

| Failure | Meaning |
|---|---|
| `!Deny` | the person running the program did not allow this destination (or the host has no network) |
| `!Range` | a malformed request: not http(s), blanks or control characters in the URL, user info in the URL, a header name that is not a token, CR or LF in a header value, a header the host must control (`host`, `content-length`, `transfer-encoding`, `connection`), a timeout of 0, a too large body or answer |
| `!Io` | the network failed: refused, reset, DNS, TLS (including an untrusted certificate), timeout |
| `!Parse` | the answer is not HTTP, or its body or headers are not UTF-8 |
| `!Empty` | (`tcp_recv`) nothing arrived within the timeout |

## Authority: the person decides, never the program

A program cannot grant itself network access. The console host offers `@Net` only when the person
starting it says where the program may go:

| Setting | Meaning |
|---|---|
| `AXIOM_NET=api.anthropic.com` | allowlist, comma separated; `name` allows every port of that name, `name:port` one port, `[::1]:8080` IPv6, `*` everything. Unset: everything is `!Deny` |
| `AXIOM_NET_CA=ca.pem` | (Linux) extra trusted certificate authorities besides the system ones, e.g. a company CA or a test CA |
| `AXIOM_NET_PROXY=http://host:port` | (Linux) reach destinations through an HTTP CONNECT proxy; Windows uses the system proxy |

Certificates and host names are always verified (TLS 1.2 or newer). There is no switch to turn
verification off. The allowlist is checked against the host name in the URL before any connection.

`offers("Net")` tells a program whether it may use the network right now (service 7).
`axiom-host --describe` reports `"Net": {"offered": …, "http": true, "https": …, "tls": "openssl" | "winhttp" | "none", "tcp": true}`.

## Effects, modules v2 and records

`@Net` is an ordinary effect: a function that calls `http` has it, its callers have it, an export
must declare it with its failures, and a header line that uses such an export must name it:

```
web => perry.web#1226f693544ba98d @Net
```

The compiler prints the corrected header line when `@Net` is missing.

Record and replay (`--record` / `--replay`, TRACE.md) cover http and tcp. A recording keeps the
method, the URL, a hash of the header names and the body, and the whole answer. It never keeps a
header value, so an API key in `x-api-key` is not written to the recording. Replay answers from the
recording without network or authority; a different request is `F_REPLAY_DIVERGED`.

## Example: ask Claude a question

`compiler/examples/ask_claude.axc` is a complete program: it reads the API key (typing not shown)
and a question, sends one HTTPS POST to `https://api.anthropic.com/v1/messages`, and prints the text
blocks of the answer.

```
python3 compiler/axc.py compiler/examples/ask_claude.axc -o ask_claude.axiom
AXIOM_NET=api.anthropic.com axiom_adapter/axiom-host ask_claude.axiom
```

## How it is built

| Part | File |
|---|---|
| opcodes 77 JSONDEC, 78 HTTP, 79–82 TCPOPEN/TCPSEND/TCPRECV/TCPCLOSE; argument checks; JSON reader | `axiom_adapter/axiom_vm2.c` |
| host interface (`AxHost.http`, `tcp_*`, appended after `read_file`) | `axiom_adapter/axiom_runtime.h` |
| allowlist, URL parsing, sockets, HTTP/1.1 (Content-Length, chunked, until close), OpenSSL; WinHTTP on Windows | `axiom_adapter/axiom_web.c` |
| record/replay events `http`, `tco`, `tcs`, `tcr`, `tcc` | `axiom_adapter/axiom_trace.c` |
| `http`, `tcp_*`, `dec(Json[T], …)` | `compiler/axc.py`, `compiler/axc_parse.py` |
| tests (local HTTP, HTTPS with a throw-away CA, TCP, JSON, replay, modules, `--live`) | `compiler/tests/test_internet.py` |

Build: Linux `make -C axiom_adapter` links `-lssl -lcrypto` (`make AX_TLS=none` builds without
https). Windows `build_windows.cmd` links `winhttp.lib`. Android and other hosts are unchanged: they
do not install the callbacks, so `@Net` is `!Deny` there.

Limits: request body 16 MB, answer body 32 MB, header block 64 KB, 100 request headers, 64 open TCP
connections, `tcp_recv` at most 1 MB per call.

Not yet: response bodies that are not UTF-8 (binary downloads), streaming answers (server-sent
events), HTTP/2, a server side (listening), TLS for `tcp_*`, `AXIOM_NET_CA` on Windows. A `budget`
with `ms` is checked between instructions, so a call is bounded by its own timeout. On Windows, WinHTTP may wait somewhat past a short timeout; an answer that arrives late is still `!Io`.
