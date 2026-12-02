# Native DHMP in AXIOM

DHMP is the standalone Direct Headerless Message Protocol. Its primary engine path
is directly over IPv6: experimental Next Header 253 for opaque application data,
254 for the separate compatibility control exchange. No UDP or TCP header is
inserted between IPv6 and DHMP data. One packet contains exactly one negotiated
fixed-size record, with zero DHMP data header/trailer bytes.

Reference reviewed at Perry3Dnl/DHMP commit
d7a3cf7102f8f6edb5c7ea997555d29586f6a9ac:
- docs/DIRECT_TRANSPORT_DIRECTION.md
- docs/WIRE_CONTRACT_V1.md
- docs/CONTROL_PLANE_V1.md
- docs/TRANSPORT_RESOLVER.md
- src/DHMP.RawIpv6/DhmpLinuxRawIpv6Socket.cs

AXIOM implements the native codec, carrier and session in C without requiring .NET.
Application computations remain AXIOM programs. This binding is a configured-peer
V1 subset, not the entire reference Connector (no discovery, Poke resolver,
Latest/Ring-3 dispatcher, pacing or integrated protected data channel).

## Engine authority and primary path

These are HOST settings, not program-selected addresses. Build and execution in
this project are restricted to GitHub-hosted runners, not the owner's PC.

- AXIOM_DHMP_ENABLE=1 enables configured DHMP authority.
- AXIOM_DHMP_LOCAL and AXIOM_DHMP_REMOTE name explicit numeric IPv6 endpoints.
  Native peers need distinct addresses. Wildcards, multicast, IPv4-mapped and
  scoped link-local addresses are rejected by this initial binding.
- AXIOM_DHMP_TRANSPORT is raw6 by default; raw6 may also be stated explicitly.
- AXIOM_DHMP_ALLOW_EXPERIMENTAL=1 acknowledges experimental 253/254 assignments.
- AXIOM_DHMP_ALLOW_PLAINTEXT=1 explicitly enables the unprotected V1 profile.

Native mode currently requires Linux raw-socket permission (CAP_NET_RAW).
Unsupported platforms, missing gates and invalid configuration do not enable the
callbacks. OS socket/permission failure during open is !Io. There is NO automatic
switch to UDP after permission failure, timeout, malformed input or rejection.
The experimental protocol numbers are not permanent IANA DHMP assignments.

Native AXIOM program:
~~~
main =
  h = dhmp_open(1, 0, 0, 0, 0, 32, enc(Utf8, "AXIOM-DHMP-TEST!"), 12345, 2000);
  sent = dhmp_send(h, enc(Utf8, "one complete native DHMP record!"));
  reply = dhmp_recv(h, 2000);
  closed = dhmp_close(h);
  >Out dec(Utf8, reply)
~~~
The program's data record must be exactly 32 bytes. (The text above is 32 ASCII
bytes.) Raw mode requires all four port arguments to be zero: DHMP has no port
field. Its conservative unknown-path maximum is 1240 data bytes (1280 - 40).
The existing opcodes 58-61 and argument layout are unchanged.

--describe reports dhmp.configured, transport (raw6 / udp / none),
raw_ipv6_built, data_protocol, control_protocol and record_limit.
This is configuration/build evidence, not a network reachability or privilege
probe; it opens no sockets and transmits nothing.

## Explicit UDP compatibility

UDP is a compatibility carrier selected with AXIOM_DHMP_TRANSPORT=udp, plus the
same authority/plaintext configuration and explicit endpoints. Its data limit is
1232 bytes (1280 - 40 - 8). Ports must be nonzero and the local/remote data and
control ports distinct. There is no TCP fallback.

The old AXIOM_DHMP_LOOPBACK=1 shorthand remains available for an explicitly
selected udp carrier with both addresses omitted: both endpoints are ::1.
It now also requires AXIOM_DHMP_ALLOW_PLAINTEXT=1. The old flag by itself does not
implicitly choose UDP. Existing UDP fixtures declare their transport explicitly.

This initial engine API exposes the selected host carrier rather than implementing
the reference Connector's automatic Poke/path resolver. Fallback is an explicit
host decision; the selected transport is observable through --describe.

## Native receive and control behavior

Native data sockets discard each wrong-sized packet as a whole before publication,
under a single receive deadline. Malformed control from the configured peer aborts.
Valid control with a different correlation cannot complete negotiation and does not
extend the deadline. The initiator rechecks ACCEPT version, size, schema and receive
capacity. A rejection is not a reason to change carriers.

Linux raw sockets request BOTH IPV6_MTU_DISCOVER=IPV6_PMTUDISC_DO and
IPV6_DONTFRAG, matching the reference backend. DONTFRAG alone does not enforce
the same policy for arbitrary raw protocol numbers. Normal operation does not
depend on source fragmentation or application reassembly.

Both peers keep separate data/control sockets. Application data that happens to
start with DHMC remains data. Send completion is local submission, not delivery.
No automatic ACK, retransmission, ordering or freshness guarantee is introduced.

## Effects, failures, lifetime and replay

dhmp_open/send/recv/close retain effect @Net and the existing conservative failure
set !Deny !Io !Range !Empty !Parse. Timeout is !Empty, malformed control or rejected
compatibility is !Parse, invalid handles/arguments are !Range. No configured
authority is !Deny. One active native session per host run; exit closes it.

--record/--replay use existing dho/dhs/dhr/dhc events. Replay requires no network
authority or sockets and reproduces returned bytes and failures. Records here are
explicitly plaintext; no protected-profile or PSK tracing support is implied.

## Relay and security boundaries

mbox_* is the separate asynchronous filesystem/GitHub relay, not native DHMP packet
I/O. Its continued availability does not replace the primary native carrier.
The VM has no GitHub client. TCP net_* remains a separate experiment.

The optional PSK setup codec/state machine is not wired into this data session.
V1 compatibility does not authenticate a peer; source-address filtering is not
authentication. The explicit plaintext gate does not claim encrypted transport.

## Hosted evidence

.github/workflows/dhmp-native.yml runs one bounded Linux job. It builds the real
engine, compiles AXIOM programs and executes raw IPv6 across two namespaces joined
by a veth link with MTU 1280. The independent Python wire peer validates exact
HELLO bytes and actual Ethernet/IPv6 Next Header 253 payloads, with control on 254.
Cases cover exact/maximum records, control-shaped application data, wrong-sized
data discard, stale/malformed control, rejection, deadline, privilege denial without
downgrade, native replay without authority and two native AXIOM peers.

The required raw test has no SKIP path. It fails if raw permissions or namespace
setup are unavailable. Explicit UDP compatibility is tested separately.
Virtual-network evidence does not establish physical-NIC or Internet reachability.
See the PR's Actions result for executed status; source code alone is not validation.

## Requests, large messages and the carrier chain

The V1 session calls above keep their explicit, configured carrier. Beside them, DHMP is also the door
for every other network use (docs/INTERNET.md): `dhmp_request` (also written `http`) sends one request
and returns its answer, and the host picks the carrier per destination: DHMP Message Profile 1 when it
knows the peer speaks it (named by the person, or advertised with `Alt-Svc: dhmp=":port"`), otherwise
HTTPS or HTTP. DHMP-M1 (docs/DHMP_MESSAGES.md) carries whole messages up to 34 MB over fixed
1232-byte records with receive maps, resending and pacing; `dhmp_serve` / `dhmp_answer` let an AXIOM
program answer such requests. `dhmp_connect("host:port", ms)` opens a stream (TCP today) used with
`dhmp_send/recv/close`.
