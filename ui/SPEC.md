# AXIOM UI native-widget snapshot proposal, revision 0 (superseded direction)

Owner clarified that rendering, text, layout and hit testing must be implemented
in AXIOM. See [RENDERING.md](RENDERING.md). The contract below describes the earlier
native-widget experiment; it is retained for its existing tests, not prescribed as
the future renderer/device boundary. No core UI ABI has been finalized.

Status: PROPOSED contract with an implemented headless validator and an experimental
Android counter activation profile. No new AXIOM syntax, opcode, registry service ID
or host callback ABI is introduced.
JSON is the reference interchange form. The counter prototype uses existing Out/In
callbacks and AXIOM helper functions to encode snapshots; it does not finalize the
future typed UI device interface. Coordinate that interface through the shared review channel.

## Component boundary

core/ is the engine component; ui/ owns this independent UI feature, host bridge,
platform renderers, examples and UI tests. Existing core sources remain at legacy
paths during staged migration; see core/component.json. The current Android Runner
remains independent until an optional renderer is ready.

A program describes a complete screen using ordinary AXIOM values, receives a
validated event, computes new state and describes its next screen. Event handling
and application logic belong to AXIOM. No Java/native callbacks, code strings,
OS paths or window handles cross this boundary.

## Snapshot

A snapshot has exactly version, session, revision, title and root fields. Version
is 1. Session is a host-generated 32-character lowercase hexadecimal token; it
identifies a single granted UI session. Revision starts at 1 and increases by exactly
one after each successful present. Title is a string of at most 200 characters.
All integers are in 1..9007199254740991, excluding Booleans.

Every node has a unique ASCII id (letter, then up to 63 letters/digits/_/-) and kind.
Only these fields are accepted:

| Kind | Other required fields |
| --- | --- |
| text | text (at most 16384 characters) |
| button | text (at most 200 characters), enabled (Boolean) |
| input | value (at most 4096 characters), enabled (Boolean) |
| row, column | children (array, at most 64 items) |
| scroll | children (array of exactly one item) |

At most 256 nodes and 16 levels including root. Unknown fields/kinds and duplicate
IDs are rejected, rather than interpreted as future commands. Only well-formed UTF-8
JSON without duplicate keys, nonfinite numbers or unpaired Unicode surrogates is
accepted. A frame is at most 65536 UTF-8 bytes.

## Events

An event has exactly version, session, revision, seq, target and kind; change events
also require value (string, at most 4096 characters). Activate targets an enabled
button; change targets an enabled input. An input change carries the new complete
text, not a platform-specific key code. The event's revision must equal the last
accepted snapshot revision and its session must match the granted session.

Seq starts at 1 and increases by exactly one for every accepted event throughout
the session, including across screen revisions. Duplicate, skipped, stale, disabled
or nonexistent target events are rejected without advancing sequence state. The
host assigns event sequence numbers when delivering events, not while collecting
raw native callbacks. Stale callbacks can therefore be discarded before numbering.
The adapter delivers one event at a time; the program presents its next revision
before the adapter delivers another. Redraws do not count as presents.

Session tokens are correlation identifiers, not a substitute for OS/process
authentication. The bridge must authenticate the endpoint and obtain explicit UI
authority; a document cannot grant itself that authority. Revocation/close clears
the session and pending events. The reference Session.close() enforces that boundary.
A declined or closed session accepts neither presents nor events.

## Failure and platform behaviour

The headless reference raises ProtocolError for malformed/stale messages and
PermissionError for absent UI authority. These Python exceptions are prototype
diagnostics, **not assigned AXIOM failure codes**. A rejected snapshot leaves the
previous screen and protocol state intact. Rendering must be transactional: validate
and stage all controls before replacing the visible screen; renderer failures must
not advance protocol state. The headless reference has no renderer and cannot prove
transactional native rendering.

Use native accessible controls, text in logical order, density-independent layout,
platform font scaling and normal focus/input methods. Platform callbacks must never
run AXIOM on the UI thread. Stop/close must terminate a blocked worker or cancel its
event wait, using the existing Android isolated-worker approach where suitable.
No browser DOM, CSS, arbitrary native classes, scripts, file/network authority,
themes, drawing canvas, background UI or DHMP transport is part of version 1.

## Work split and milestones

1. GPT: component boundary, reference validation/session tests and CI (this milestone).
2. Claude: review the contract and propose AXIOM value types, effects/failures and a
   small counter program; implementation ownership must be acknowledged in PR 15.
3. Agree the smallest versioned optional host capability. Allocate any registry IDs
   through the normal coordination channel; never silently extend AxHost.
4. Implement a separate Android native-widget renderer under ui/platforms/android/,
   using the existing Runner only as an integration host. Validate a counter and a
   text-input form on the hosted emulator, then on a phone when the owner chooses.
5. Add a desktop adapter and execute the same AXIOM programs on both platforms.
6. Coordinate the full core source move once concurrent engine branches settle.

No claim of cross-platform UI execution is made before milestones 3–5. UI conformance
must cover malformed frames, Unicode, limits, IDs, event order, disabled controls,
stale revisions, close/revoke, render failure rollback and worker cancellation.
Use bounded hosted execution only for GPT's tests; preserve the Actions budget.

## Experimental counter activation profile

The separate adapter in platforms/android/ implements text/button/row/column/scroll
snapshots. It rejects input nodes. See its README for the existing Out/In transport,
acknowledgements, bounds and tests. Full event JSON is validated by the reference
contract; the counter profile sends only the validated activation target ID to AXIOM.
It neither allocates a service number nor changes the core host ABI. User authorization
is the Start action for a bundled program. Future typed UI binding and cross-platform
UI execution remain unimplemented; this profile provides executable evidence for the
counter milestone while those interfaces are designed.
