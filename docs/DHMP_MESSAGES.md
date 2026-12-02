# DHMP Message Profile 1 (DHMP-M1): large messages over DHMP

Status: implemented and tested (Linux and Windows, UDP carrier); provisional. Raw IPv6 carrier built on
Linux, not yet exercised in CI.

DHMP V1 moves one fixed-size record per packet, about 1.2 KB, and promises nothing about loss or order.
A web request or answer is often much larger. DHMP-M1 is the extension that carries whole messages of
any size up to 34 MB between two DHMP peers, with pieces, order, resending and pacing. It is what
`dhmp_request` (and `http`) uses when the other side speaks DHMP, and what `dhmp_serve` /
`dhmp_answer` use to answer.

It keeps DHMP's own shape:

- **Fixed records.** Every datagram is exactly 1232 bytes (the IPv6 minimum path, less UDP). The
  receiver drops anything of another size whole, as native DHMP does.
- **Messages, not a byte stream.** The unit is a whole message. Pieces can arrive in any order; the
  receiver places each one where it belongs and hands the message over only when it is complete.
- **A receive map instead of acknowledgements.** The receiver does not acknowledge single pieces. It
  sends its picture of the message: "all pieces below *base* have arrived, and of the next 9536 these
  have". The sender resends exactly the holes. One map record describes about 11 MB of a message.
- **Echoed stamps for timing.** Each piece carries the sender's clock; the map echoes the stamp of the
  piece seen last. That gives a round-trip time even for resent pieces.

TCP and QUIC were looked at for the questions every reliable transport must answer (when is a piece
lost, how fast may one send). The answers here are DHMP's own: whole-message maps, fixed records and
no connection state beyond one session number.

## Records

All numbers big-endian. Offsets in bytes.

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `D` `M` |
| 2 | 1 | profile version, 1 |
| 3 | 1 | kind: 1 OPEN, 2 OPENED, 3 PIECE, 4 MAP, 5 CLOSE, 6 REFUSE |
| 4 | 1 | flags: bit 0 set when the opener (client) sent it; other bits 0 |
| 5 | 1 | 0 |
| 6 | 2 | payload length |
| 8 | 8 | session number, chosen at random by the opener |
| 16 | 4 | message number |
| 20 | 4 | PIECE: piece index. MAP: base |
| 24 | 4 | number of pieces in the message |
| 28 | 4 | PIECE: message length in bytes |
| 32 | 4 | PIECE: sender's clock (µs, low 32 bits). MAP: the echoed stamp |
| 36 | 4 | CRC-32 (IEEE, as zlib) of all 1232 bytes with this field 0 |
| 40 | 1192 | payload, padded with zeros |

The CRC matters on raw IPv6, which has no checksum of its own. A record with a wrong mark, version,
kind or CRC is dropped.

- **OPEN / OPENED**: payload `DHMP-M1\0` and the largest message the sender accepts (u32). The opener
  sends OPEN again after 100, 200, 400 ms ... until OPENED arrives or the first-contact time (1.5 s)
  ends; then the peer does not speak DHMP-M1.
- **PIECE**: piece *i* of message *m* holds bytes `i·1192 ..` of it. A message of *n* bytes has
  `max(1, ⌈n/1192⌉)` pieces (an empty message is one empty piece).
- **MAP**: about message *m*; bit *j* of the payload (byte *j*/8, bit *j* mod 8, least significant
  first) is piece *base + j*. A map with *base* equal to the piece count says "complete".
- **CLOSE**: the opener is done with the session. **REFUSE**: the server does not know the session
  (it restarted, or it is full); the opener starts afresh.

The opener numbers its messages 1, 2, 3 ... in a session. The server's answer to message *m* is its
own message *m*. A new request also tells the server its previous answer arrived.

## Sending and receiving

Receiver: store each piece, then send a map after 8 new pieces, at once when a piece arrives that it
already has (its last map was lost), 0.3 ms after a gap shows, and at most 2 ms after the first piece
it has not mapped yet. A complete message is mapped twice, and again whenever a piece of it comes back.

Sender:

- A piece is **lost** when a map shows later pieces but not it, and it was sent more than
  1.25 × the round trip + 0.5 ms ago (allowing for reordering).
- If nothing new is mapped for a **resend time** (round trip + 4 × its variation, at least 20 ms,
  doubling while nothing arrives, at most 2 s), everything in flight counts as lost.
- **Window**: at most *w* pieces in flight; *w* starts at 16. While nothing is lost it grows by one per
  mapped piece; after that by about one per round trip. A round with losses takes it down by a sixth
  (losses on radio and long links are often random, not a sign of a full path); a silent path, by
  half. Never below 16.
- **Pacing**: sends are spread over the round trip (round trip / *w* apart), with bursts of at most
  2 ms after a pause.
- The sender stays within the 9536 pieces one map can describe.

## Requests and answers

A request message: `Q`, 1, method length (u8) and method, URL (u16 length + bytes), headers (u16 count,
then for each name and value a u16 length + bytes), body (u32 length + bytes). An answer: `A`, 1,
status (u16), headers, body. Names are HTTP tokens and values have no CR, LF or NUL, as for `http`.
A request the server cannot read gets status 400 from the host; the program never sees it.

Limits: a request up to 17 MB, an answer up to 34 MB, 100 headers, 64 KB of headers.

## In AXIOM

Client: nothing changes. `dhmp_request` / `http` use DHMP-M1 when the host knows a DHMP peer for the
URL's host and port, and HTTP(S) otherwise (docs/INTERNET.md).

Server:

```
dhmp_serve(timeoutMs:N) : {id:N, method:Text, url:Text, headers:Seq[{name:Text, value:Text}], body:Text}
                                                        !Deny !Io !Range !Empty !Parse  @Net
dhmp_answer(id:N, status:N, headers:Seq[{name:Text, value:Text}], body:Text[, timeoutMs:N]) : B
                                                        !Deny !Io !Range !Empty !Parse  @Net
```

`dhmp_serve` waits for the next complete request (`!Empty` if none came in time). `dhmp_answer` returns
once every piece of the answer has been sent; resending goes on during later calls, and at the end of
the run the host waits up to 3 s for answers still in flight. An unknown id is `!Range`. One request
at a time per client session; up to 16 client sessions.

```
Req = {body: Text, headers: Seq[{name: Text, value: Text}], id: N, method: Text, url: Text}
reply(rq:Req) : B = dhmp_answer(rq.id, 200, [], "you sent " ++ enc(Dec, len(rq.body)) ++ " characters")
one(i:N) : B = reply(dhmp_serve(60000))
main = (done = [one(i) | i <- 1..100]; >Out "served " ++ enc(Dec, len(done)) ++ "\n")
```

## Authority

| Setting | Meaning |
|---|---|
| `AXIOM_DHMP_SERVE=udp:[::1]:9400` | listen here (also `udp:0.0.0.0:9400`, or `raw6:[2001:db8::7]` on Linux with `AXIOM_DHMP_ALLOW_EXPERIMENTAL=1`) |
| `AXIOM_DHMP_ALLOW_PLAINTEXT=1` | required to serve; DHMP-M1 has no encryption or authentication yet |
| `AXIOM_DHMP_PEERS=example.org=udp:[2001:db8::7]:9400, api.test:8080=udp:10.0.0.5:9400` | the person names DHMP peers for origins (a name without a port means every port) |

Without `AXIOM_DHMP_SERVE` and the plaintext permission, `dhmp_serve` is `!Deny`. `--describe` shows
`"dhmp": {"profile": "DHMP-M1", "named_peers": n, "serve": "udp:…" | false}` under `Net`.

## Not yet

Encryption and peer authentication (the DHMP security plan); several requests at once in one session;
more than one message in flight per direction; IPv6 path MTU above 1280; a raw IPv6 test in CI. The
congestion control is basic: a window with pacing, not yet tuned for shared, congested paths.

## Built in

| Part | File |
|---|---|
| records, maps, resending, pacing, sessions, client and server | `axiom_adapter/axiom_dhmp_msg.c` |
| request and answer messages, carrier choice, Alt-Svc, serving | `axiom_adapter/axiom_web.c` |
| opcodes 80 DHSERVE and 81 DHANSWER | `axiom_adapter/axiom_vm2.c` |
| record/replay `dsv`, `dan` | `axiom_adapter/axiom_trace.c` |
| tests: AXIOM to AXIOM directly and through a relay losing 10% and 30%, an independent Python peer, Alt-Svc, fallback, record/replay | `compiler/tests/test_dhmp_request.py` |
