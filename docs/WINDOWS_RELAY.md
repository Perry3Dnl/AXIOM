# Windows mailbox relay

The shared DHMP filesystem mailbox and command-line tool support Windows and
POSIX. The Windows host uses the same protocol, pending results, cursor and
record/replay behavior as the POSIX host. No opcode or wire layout changes.

The Windows build script builds WindowsAdapter.exe and dhmp_mailbox.exe with
MSVC C11, /W4 and /WX. Its host source list includes axiom_dhmp_mailbox.c.

Mailbox paths are UTF-8 internally. Windows uses Unicode filesystem APIs,
wide command-line arguments and the wide mailbox-root environment variable.
Directory creation accepts drive paths, either separator, and UNC roots.
Cursor replacement uses MoveFileExW with REPLACE_EXISTING; packet publication
does not replace an existing target on Windows. The cursor is flushed before
replacement. Delivery remains at most once: a program failure after receive
does not put the record back. This is not a power-loss transaction or a
concurrent multi-writer queue; one writer owns an outbox.

Authority uses AXIOM_DHMP_MAILBOX, AXIOM_DHMP_ME and AXIOM_DHMP_PEER as in
DHMP_RELAY.md. Labels must be distinct lowercase plain names. --describe now
lists Relay and checks configuration without creating a directory or packet.

Validation is restricted to GitHub-hosted runners, never the owner's PC.
relay-portability.yml runs a bounded Windows/Linux matrix: native MSVC/GCC
builds, registry generation and failure names, manual conformance, Unicode
paths, side-effect-free description, CLI mailbox, durable receive cursor,
git transport, trace replay, remote computation and forged certificates.
Each OS runs two isolated local mailbox environments. Passing these tests
does not by itself establish the separate Windows-to-Linux exchange milestone.
See REMOTE_COMPUTE.md for that protocol.
