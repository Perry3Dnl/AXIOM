# Experimental TCP loopback milestone

Status: implemented in source; not built or executed yet. Not an admitted capability.

The compiler exposes two provisional capabilities:

- `net_send(port:N, message:Text) : B !Deny !Io !Range @Net`
- `net_recv(port:N) : Text !Deny !Io !Range !Parse @Net`

They use native TCP on IPv4 loopback only (127.0.0.1). A call opens and closes its own socket(s). The receiver listens for one connection and reads one frame; the sender returns true when its frame has been written to the local socket, not when a peer acknowledges processing it. The wire frame is a four-byte unsigned big-endian byte count followed by exactly that many UTF-8 bytes. Maximum payload: 65536 bytes. Port range: 1–65535. Both operations use a five-second monotonic I/O deadline; failures, including incomplete messages and timeouts, return !Io. Invalid received UTF-8 returns !Parse. A host without the optional callbacks returns !Deny.

The console host does not enable these callbacks unless launched with AXIOM_LOOPBACK=1. No DNS, remote IP addresses, authentication, TLS, encryption, persistent sockets, or remote execution is provided. Other local processes can connect to a listening port. Do not send secrets. This framing is not a finalized AXIOM protocol.

Provisional format-2 opcodes 55 NETSEND (rrr) and 56 NETRECV (rr); existing opcode meanings unchanged. The registry/format revision remains experimental; older engines reject these unknown instructions.

Linux: make -C axiom_adapter, then python3 compiler/tests/test_network.py axiom_adapter/axiom-host.
Windows: build_windows.cmd from the x64 MSVC prompt, then python compiler/tests/test_network.py axiom_adapter/WindowsAdapter.exe from repository root.

The test harness launches two actual AXIOM programs, verifies their UTF-8 transfer, checks denied access, invalid port and bounded receive. It uses no external network or CI. Port allocation has a small local race between selecting a free port and starting the listener.

Next: execute the tests on both hosts, add malformed-frame and short-read cases, reconcile opcode allocation with other development branches, then consider bidirectional connections and protocol design.
