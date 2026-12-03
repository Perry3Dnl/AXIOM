# The network through DHMP: requests, streams and JSON

Status: implemented and tested on Linux (OpenSSL 3) and Windows (WinHTTP); provisional opcodes 77–81.

An AXIOM program reaches other machines through one door, DHMP. It says what it wants (a request to a
URL, a stream to a host and port) and the host picks the carrier: DHMP itself when the other side
speaks it, otherwise the ordinary internet (HTTPS, HTTP, TCP). When more servers learn DHMP, existing
programs use it without a change. No C glue, script or other language sits between the program and
the network. The engine checks every argument; the host does sockets, TLS and DHMP.

## What a program can write

```
dhmp_request(method:Text, url:Text, headers:Seq[{name:Text, value:Text}], body:Text[, timeoutMs:N])
    : {status:N, headers:Seq[{name:Text, value:Text}], body:Text}   !Deny !Io !Range !Parse  @Net
http(...)                                     the same call under its everyday name
dhmp_connect(address:Text, timeoutMs:N) : N                         !Deny !Io !Range !Empty !Parse  @Net
dhmp_send(h, data) / dhmp_recv(h, timeoutMs) / dhmp_close(h)        on that handle, as for DHMP sessions
dhmp_serve(timeoutMs:N) / dhmp_answer(id, status, headers, body)   serving requests (DHMP_MESSAGES.md)
dec(Json[T], text:Text) : T                                         !Parse
```

- **dhmp_request** is one request and its answer. Every status (200, 401, 404, 500) is a result, not a
  failure; the program decides. Redirects are not followed (a 3xx comes back with its `location`).
  Header names come back lower-case, values without surrounding blanks. The timeout defaults to 30 s
  and may be at most 600 s.
- **dhmp_connect("host:port", ms)** opens a stream (`"[v6]:port"` for IPv6; the port is required).
  `dhmp_send` sends up to 1240 bytes per call, `dhmp_recv` returns what has arrived (at most 1240
  bytes), `[]` when the other side has closed and `!Empty` when nothing arrived in time (at most 60 s).
  A closed or unknown handle is `!Range`. Today the carrier is TCP; stream handles are numbered from
  0x40000000 so they never collide with DHMP session handles.
- **dec(Json[T], t)** reads JSON into the domain T (N, I, U8, Q, B, Ch, Text, Seq[…], records, and
  type names for those). Fields of a JSON object that T does not name are skipped, so a program only
  names what it reads. A field T names must be there exactly once. Numbers are read exactly: for an
  integer domain the value must be integral (2.0 and 2e3 are fine, 2.5 is not). Q also accepts the
  `"n/d"` text that `enc(Json, …)` writes. `null` fits no domain. Inside T the name `Json` means "any
  value, kept as its own JSON text": for parts whose shape varies, such as the content blocks of a
  Messages API answer (thinking, text, tool use), which the program then reads one by one by `type`.

Failures, in plain words:

| Failure | Meaning |
|---|---|
| `!Deny` | the person running the program did not allow this destination (or the host has no network) |
| `!Range` | a malformed request: not http(s), blanks or control characters in the URL, user info in the URL, a header name that is not a token, CR or LF in a header value, a header the host must control (`host`, `content-length`, `transfer-encoding`, `connection`), a timeout of 0, a too large body or answer, an address without a port |
| `!Io` | the network failed: refused, reset, DNS, TLS (including an untrusted certificate), timeout |
| `!Parse` | the answer is not HTTP or DHMP-M1, or its body or headers are not UTF-8 |
| `!Empty` | (`dhmp_recv`) nothing arrived within the timeout |

## Which carrier

For each request the host looks at the origin (host and port of the URL):

1. **A known DHMP peer** for that origin: the request goes as a DHMP-M1 message (docs/DHMP_MESSAGES.md).
   A peer is known when the person names it (`AXIOM_DHMP_PEERS`) or when the origin advertised it in
   an earlier HTTP answer with `Alt-Svc: dhmp=":9400"` (same host, that UDP port; kept for its `ma`
   seconds, 24 h by default, at most 30 days; `Alt-Svc: clear` forgets it).
2. If that peer does not answer the first contact within 1.5 s, it is set aside for ten minutes and
   the request goes over HTTP(S). The program sees the same answer either way.
3. Otherwise HTTPS or HTTP, as the URL says.

DHMP-M1 always carries an `http://` request (no weaker than HTTP). It carries an `https://` request
only to a peer the person named, and only when the person gave a pre-shared key
(`AXIOM_DHMP_PSK_FILE`, `AXIOM_DHMP_PSK_ID`: every record encrypted and authenticated, and the peer
must prove it holds the same key) or set `AXIOM_DHMP_ALLOW_PLAINTEXT=1`. An advertisement alone never
moves an `https://` request off TLS, and an advertisement can only point to the same host. A peer that
does not hold the key is not a DHMP peer: the request goes over HTTPS instead (DHMP_MESSAGES.md,
"Protection").

## Authority: the person decides, never the program

A program cannot grant itself network access. The console host offers `@Net` only when the person
starting it says where the program may go:

| Setting | Meaning |
|---|---|
| `AXIOM_NET=api.anthropic.com` | allowlist, comma separated; `name` allows every port of that name, `name:port` one port, `[::1]:8080` IPv6, `*` everything. Unset: everything is `!Deny`. Checked against the URL's host before any carrier is chosen |
| `AXIOM_NET_CA=ca.pem` | (Linux) extra trusted certificate authorities besides the system ones |
| `AXIOM_NET_PROXY=http://host:port` | (Linux) reach TCP and HTTP(S) destinations through an HTTP CONNECT proxy; Windows uses the system proxy |
| `AXIOM_DHMP_PEERS=…` | DHMP peers the person names for origins (DHMP_MESSAGES.md) |
| `AXIOM_DHMP_SERVE=…` with `AXIOM_DHMP_PSK_FILE`/`AXIOM_DHMP_PSK_ID` or `AXIOM_DHMP_ALLOW_PLAINTEXT=1` | let a program serve requests over DHMP (DHMP_MESSAGES.md) |
| `AXIOM_DHMP_PSK_FILE=path`, `AXIOM_DHMP_PSK_ID=n` | protect DHMP sessions with a pre-shared key (DHMP_MESSAGES.md, "Protection") |

Certificates and host names are always verified for HTTPS (TLS 1.2 or newer). There is no switch to
turn verification off.

`offers("Net")` tells a program whether it may use the network right now (service 7).
`axiom-host --describe` reports `"Net": {"offered": …, "http": true, "https": …, "tls": "openssl" | "winhttp" | "none", "tcp": true, "dhmp": {"profile": "DHMP-M1", "named_peers": n, "serve": …, "protected": …, "crypto": …}}`.

## Effects, modules v2 and records

`@Net` is an ordinary effect: a function that calls `dhmp_request` has it, its callers have it, an
export must declare it with its failures, and a header line that uses such an export must name it:

```
web => perry.web#1226f693544ba98d @Net
```

The compiler prints the corrected header line when `@Net` is missing.

Record and replay (`--record` / `--replay`, TRACE.md) cover every call. A request is recorded with its
method, URL, a hash of the header names and the body, and the whole answer, whatever carried it. It
never keeps a header value of an outgoing request, so an API key in `x-api-key` is not written to the
recording. Replay answers from the recording without network or authority; a different request is
`F_REPLAY_DIVERGED`.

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
| opcodes 77 JSONDEC, 78 DHREQ, 79 DHCONN, 80 DHSERVE, 81 DHANSWER; streams through 59–61; argument checks; JSON reader | `axiom_adapter/axiom_vm2.c` |
| host interface (`AxHost.http`, `tcp_*`, `serve`, `answer`, appended after `read_file`) | `axiom_adapter/axiom_runtime.h` |
| allowlist, carrier choice, Alt-Svc, sockets, HTTP/1.1, OpenSSL; WinHTTP on Windows | `axiom_adapter/axiom_web.c` |
| DHMP-M1 | `axiom_adapter/axiom_dhmp_msg.c` |
| record/replay events `http`, `tco`, `tcs`, `tcr`, `tcc`, `dsv`, `dan` | `axiom_adapter/axiom_trace.c` |
| `dhmp_request`, `http`, `dhmp_connect`, `dhmp_serve`, `dhmp_answer`, `dec(Json[T], …)` | `compiler/axc.py`, `compiler/axc_parse.py` |
| tests | `compiler/tests/test_internet.py`, `compiler/tests/test_dhmp_request.py`, `compiler/tests/test_dhmp_protect.py` |

Build: Linux `make -C axiom_adapter` links `-lssl -lcrypto` (`make AX_TLS=none` builds without
https). Windows `build_windows.cmd` links `winhttp.lib`. Android and other hosts are unchanged: they
do not install the callbacks, so `@Net` is `!Deny` there.

Limits: request body 16 MB, answer body 32 MB, header block 64 KB, 100 request headers, 64 open
streams, 1240 bytes per stream send or receive.

Not yet: response bodies that are not UTF-8 (binary downloads), streaming answers (server-sent
events), HTTP/2, streams carried by DHMP itself, TLS for streams, `AXIOM_NET_CA` on Windows. On
Windows, WinHTTP may wait somewhat past a short timeout; an answer that arrives late is still `!Io`.
