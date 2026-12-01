# DHMP-inspired execution storage (experimental)

Reference patterns are taken from the project's original DHMP .NET repository:
- src/DHMP.Server/DhmpSequentialBacklog.cs: BeginDirectWrite / CommitDirectWrite / CancelDirectWrite, private destination and publication metadata.
- src/DHMP.Server/DhmpLatestStateWindow.cs: stationary reusable storage, rotating logical roles.
- src/DHMP.Client/DhmpClient.cs: completed synchronous path avoids constructing a resumable state machine.

The AXIOM implementation ports the ownership and fast-path contracts to native C, not the C# source or .NET dependencies. It does not import Latest-mode message dropping or weaken the language's observability guarantees.

## Register frames

The interpreter uses a fixed, lazily allocated 4096-Val arena per VM execution. Nested frames reserve a nonmoving contiguous slice and return it at exit. Values are retained and released exactly as in the old interpreter. Every active slot is initialized to Unit, since arbitrary structurally valid bytecode can read an unset register. Oversized frames and failed arena allocation use the original calloc path. Register storage was not a logical cell charge before, and remains outside that model. AXIOM_VM_NO_FRAMES=1 disables the arena.

## Byte destinations

UTF8 encoding can transfer ownership of its existing byte buffer into a packed sequence; decoding can borrow packed bytes during validation and decoding. Sending a packed byte sequence uses its contiguous data directly for the synchronous DHMP or mailbox callback. The ordinary checked conversion remains for other representations. Receive reserves private storage, commits an owned packed sequence only on success and charges exactly its logical capacity; a failed reservation or active cost/budget uses the prior scratch-buffer path. Opportunistic realloc may move the allocation, so this is not a universal zero-copy guarantee.

Linux raw IPv6 DHMP data now supports a private receive path via recvmsg directly into the unpublished buffer. MSG_TRUNC rejects oversize datagrams; short records are also discarded, under the same deadline. A malformed record may modify unpublished memory but cannot become an AXIOM value. Public carrier/session receive, the control channel, UDP and Windows keep their original staged receive semantics. Native wire version, exact records, control/data separation, permission gates, explicit UDP selection, and trace argument sizes are unchanged. No new opcode or host callback signature is introduced. AXIOM_VM_NO_DIRECT_BYTES=1 restores staging and disables direct byte ownership transfer. AXIOM_VM_NO_COMPACT=1 retains generic sequence storage.

## Evidence

CI checks independent raw IPv6 peer traffic and captured wire bytes, malformed/oversize records, old-path parity and cross-storage replay, plus compiler conformance, budget and sanitizer tests. A/B microbenchmarks isolate the register arena and UTF8 boundary using the same binary and bytecode. The original DHMP reference's in-memory processing ceilings are not AXIOM performance measurements.

Still open: borrowed slice views (parent lifetime/cell accounting requires careful design), proof-driven frame initialization elision, DHMP protected profiles, path discovery, pacing, physical-network validation and independent security review. No protocol reliability or security feature is silently removed.
