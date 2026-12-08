# Platform compatibility: first implementation contract

Status: proposed; Android device backend exists, desktop backends not verified by this document.

## Priority and ownership
Keep AXIOM.Web paused and physics as a benchmark. Finish shared Core platform capabilities. Android location and permission prompts are being developed in #115; self-hosting in #112. Do not duplicate those changes. Start desktop work on Windows 11 x86-64 and Linux x86-64, then Linux ARM64 parity. All application code must remain AXIOM, with native OS calls behind shared effects; bootstrap tooling is transitional.

## Baseline portability profile
Use the existing device interface (INTERFACE.md) as the current ABI. No new opcodes or effects in this change. A backend must implement its supported operations or reject compilation explicitly; for an implemented operation with absent hardware, return its documented unavailable result. Unsupported compilation is distinct from runtime permission denial or absent hardware. Never fake successful operations. Application packaging, ABI, entry points and host calls are backend concerns.

| Capability | Android ARM64 | Windows x86-64 | Linux x86-64 / ARM64 |
|---|---|---|---|
| Device API | Existing sensor/screen/private file backend | Planned | Planned |
| Native app lifecycle / window / input | Existing experimental UI path | Verify and implement | Verify and implement |
| Private numbered word files | Existing backend | Next desktop milestone | Next desktop milestone |
| Location | #115 in review | Later | Later |

This is a work allocation, not an exhaustive audit of every compiler feature.

## P1: private storage parity
Implement desktop numbered file operations in generic platform backend, using an app-specific private root. Preserve little-endian signed 64-bit words, file numbers 0..999999999, indices 0..1048575, zero-filled gaps, missing size -1, next-file enumeration by numeric order, write/delete return status and invalid argument faults. Reject nonregular files and traversal; do not follow symlinks or Windows reparse points. Open relative to a trusted directory or use a platform mechanism with equivalent containment; avoid check-then-open races. Define partial I/O, malformed lengths and concurrent mutation behavior before declaring parity. No global current-directory or unrestricted file authority.

Acceptance fixture: empty root; missing file; write at index 3 then read zeros and value; negative and max signed word; overwrite; sparse numbering and numeric enumeration; delete then verify absence; restart persistence; independent on-disk bytes. Negative cases: boundary arguments, directories, symlink/reparse point, FIFO where applicable, malformed length and denied storage. Run the same AXIOM test source across backends once available.

## P2: window / display / input
One application lifecycle and renderer contract; display dimensions in pixels, orientation from actual surface, density/scale with documented units, explicit unknown values; normalize input coordinates and lifecycle ordering. Implement desktop native window and event loop; reuse existing renderer. Test resize, close, input, lost focus, multiple DPI settings and cleanup.

## P3: permission and capability parity
Separate hardware existence, host authority and operational availability. Missing sensors must never fabricate readings. Coordinate location with #115. Define request/deny/revoke and foreground/background behavior for every sensitive effect. No implicit elevation or bypass of OS restrictions.

## Evidence and budget
Add common AXIOM fixtures and backend-specific independent verification as each implementation lands. Track proposed, built, executed and independently verified separately. Prefer local tests, no automatic broad CI matrix or artifacts unless needed, and no new scheduled jobs. No desktop parity claim until actual target execution is recorded.

## 2026-12-07 evidence update

Android interface #114 and location/permission #115 are merged; the allocation
above mentioning #115 in review is historical. Linux x86-64 now has a headless
numbered-storage backend in `core/native/linux/files.S`, with explicit private-root
provisioning. `check-storage.sh` executes a common AXIOM source, independently
checks bytes, then checks restart persistence, canonical multi-batch enumeration,
file/index limits and unsafe entries on the real host filesystem. Root selection,
partial I/O and concurrency limits are specified in `core/native/linux/README.md`.
Windows storage, Linux ARM64 and Linux windows remain pending. No new opcode or
cross-platform parity claim; no CI workflow added.

### Windows storage implementation, target verification pending

Windows x64 now has direct headless file routines and PE packaging; see
`core/native/windows/STORAGE.md`. The common AXIOM fixture passes through native
x64 routines against API models on Linux, and the PE passes structural checks.
Neither the Windows launcher nor native NTFS/ACL/reparse behavior has been executed
here. Windows UI integration, private-root selection and real Windows validation
remain pending. Shared compiler bootstrap now lives in `device/compile-storage.sh`;
the Linux real-filesystem suite still passes. No new CI job or dispatch.
