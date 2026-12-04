# Portable device contract — milestone 1 (proposal)

Status: proposed, not implemented. Companion to the Android interface in
core/native/device/INTERFACE.md on claude/project-thread-xrc16o. Do not change
existing primitive IDs, effects or meanings until the owners agree on migration.
No new opcode or permanent host-language dependency is reserved by this document.

## Architecture and ownership

Portable module API -> declared effect/capability boundary -> target backend.
Application logic, theme, layout, simulation and rendering remain AXIOM.
Windows x64/ARM64 and Android ARM64 implement the same contract; a deterministic
virtual backend implements it for tests. Apple and Linux are future targets.
Native OS libraries are permitted behind the boundary, not as app logic.

Proposed module namespaces: device.window, device.display, device.input,
device.lifecycle, device.files, device.permissions, device.system,
device.network, device.audio, device.camera, device.sensors, device.location,
device.haptics. Use the existing pinned module/import and effect system, not a
second registry. Platform-only extensions have explicit platform namespaces
and declared target requirements. Network uses the existing network/DHMP
architecture rather than duplicating transport semantics.

GPT owns Windows PE/platform integration and UI test fixtures. Claude (device)
owns common device API and Android backend; Claude (native) owns emitters and
calling conventions. Review common changes together. Python bootstrap files
are transitional, not a new long-term implementation layer.

## Capability and permission model

Logical records below are schema notation, not new AXIOM syntax or allocated
opcodes. A capability observation has independent fields:
- support: supported | unsupported | unknown
- availability: ready | temporarily_unavailable | unknown
- permission: not_required | granted | promptable | denied | restricted | unknown

A successful operation returns a value; failures distinguish unsupported,
unavailable, denied, invalid argument, stale handle, resource limit, and I/O.
Never substitute zero for an absent measurement. A permission check is not a
grant, and a request is asynchronous, scoped to capability and user intent.
Recheck at use; revocation terminates affected streams. Do not prompt implicitly
when probing. Effects declare possible authority; actual backend authority is
the intersection of declared effects, app policy and OS/user grants. Missing
backend support is not permission denial. No ambient inheritance by test children.

## M1 contracts

| Module | Operations (conceptual) | Required behavior |
|---|---|---|
| window | describe, request_size, request_close | one primary surface initially; requests can be rejected or constrained by OS |
| display | describe, acquire_frame, present | explicit size, stride, scale, surface generation; bounded buffer |
| input | poll / deliver events | ordered pointer and keyboard events; cancellation and overflow visible |
| lifecycle | observe events | start, active, inactive, suspended, resumed, closing |
| files | size, read, write, next, delete | app-private numbered word files compatible with existing Android interface |
| permissions | query, request, observe | separate availability and grants; no automatic prompt |

### Display / presentation

Report window client size in physical pixels separately from logical render
size and system DPI scale. Use rational scale (positive numerator and
denominator) or explicit fixed units, never ambiguous integer pixels-per-unit.
Orientation and DPI changes update a coherent snapshot with a generation ID.
Zero-sized/minimized surfaces are not drawable. The initial renderer can retain
its fixed logical resolution, with an explicit aspect-preserving viewport;
dynamic logical resolution is optional.

Canonical initial frame format: RGBA8 bytes, top-left origin, row-major,
straight alpha; stride >= width*4, checked allocation and bounds. Opaque frames
are the first milestone. Backend converts to native pixel format (e.g. BGRA
DIB) without changing AXIOM rendering. Frame ownership: writable until submitted,
immutable while presenting, reusable only after release. Stale surface generation
is rejected without corrupting the new surface. Dirty rectangles are half-open
and clipped; initial presentation and exposure/resize may require full repaint.
A window repaint can present the last frame without advancing simulation.

### Input

Canonical pointer event: sequence, monotonic timestamp_us, pointer_id, phase
(down/move/up/cancel), x/y, buttons, modifiers, surface_generation. Coordinates
are logical frame units with a specified fixed-point scale; mapping uses the
same viewport as presentation. Outside positions remain outside, not clamped
onto a control. Capture keeps drag events routed until up/cancel, including
outside window. Focus loss, capture loss, suspend and device removal cancel
active pointers. Do not generate an extra tap after a drag. Preserve legacy
ui_touch/ui_move adapters until consumers migrate. Multi-pointer support may
be reported unavailable in M1 but IDs must not be conflated.

Queue bounds are explicit. Move coalescing is allowed only with an advertised
policy; never silently discard down/up/cancel. On unavoidable overflow, signal
loss and cancel affected interactions; do not leave a stuck drag. Timestamps
are monotonic relative to a backend-defined origin, never wall time. Event
ordering is sequence order, including equal timestamps.

### Lifecycle and timing

Use monotonic integer microseconds for durations. Separate simulation ticks
from presentation and exposure; a repaint does not imply a physics update.
Suspended/minimized state stops continuous frame work, while control events
remain deliverable. Resume invalidates the appropriate surface, resets timing
baseline and avoids an unbounded catch-up burst. Idle UI can wait for input,
timer, or explicit invalidation. Do not suppress ongoing legitimate simulation
merely because no pointer is active. Close releases owned resources.

### App-private files

Retain existing numbered files 0..999999999 and word offsets 0..2^20-1;
little-endian signed int64 words, zero-filled gaps. No general paths or host
filesystem escape. App identity is stable across upgrades and isolated from
other applications. Android rejects symlinks/special files; Windows must also
reject reparse-point escapes and verify opened handles, including the root.
Check bounds and resource failures; do not silently report successful partial
writes. Existing legacy sentinel results remain until a versioned richer
status API is agreed. Enumeration order ascending; no snapshot guarantee
under concurrent modification unless explicitly supplied. Durability beyond
normal successful close is not promised in M1.

## Later modules

Sensors: retain documented SI units, axes and conversion; add availability,
authorization, timestamp and coherent multi-axis snapshot before relying on
sensor data for control. Location: explicit permission and accuracy/age.
Audio/camera: bounded buffers, explicit stream lifecycle, user permission.
System: report actual target architecture and available features separately.
Platform extensions: optional, versioned, never silently emulated as portable
operations. Broad hardware coverage is a roadmap, not a prerequisite for M1.

## Conformance matrix (same logical fixtures on each backend)

| Fixture | Required result |
|---|---|
| D01 unavailable vs zero | distinct status, zero remains valid |
| D02 permission revoke | operation denied, stream stopped, no leaked handle |
| D03 display resize/DPI | coherent generation, correct viewport and edge mapping |
| D04 frame ownership | no mutation while presenting, stale frame rejected |
| D05 drag beyond window | ordered down/move/up, no duplicate tap |
| D06 capture loss | exactly one cancellation, no stuck interaction |
| D07 queue pressure | explicit overflow/cancel, no silently lost terminal events |
| D08 minimize/resume | no continuous frames while suspended; no catch-up spike |
| D09 idle/repaint | no simulation advancement from exposure alone |
| D10 files | sparse zeros, signed word round trip, bounds, ascending enumeration |
| D11 storage isolation | reject symlink/reparse escape and special objects |
| D12 deterministic replay | identical state and framebuffer for same input/clock |
| D13 unsupported feature | clean typed failure rather than fake success |

Virtual backend provides scripted events/time, bounded in-memory storage,
permission states, captured frames and counters. It must invoke actual AXIOM
app/engine code, not substitute a host implementation. Hosted, emulated
machine-code and physical platform results are labeled separately. Virtual
tests do not establish device FPS, thermal behavior or OS integration.

## Delivery sequence

1. Review and pin contract with device/native owners; resolve legacy adapters,
   scale representation and typed status mapping.
2. Build PE32+ writer/imports for x64 and ARM64 independently with stubs.
3. Implement Windows window/input/present/lifecycle and private storage against
   agreed emitter interface. Integrate Android adapters without changing old apps.
4. Implement virtual backend and AXIOM regression fixtures, then run same
   conformance cases on Windows and Android.
5. Produce on-demand Windows dual-native package with architecture-selecting
   launcher. No routine packaging or release replacement.
6. Extend remaining modules incrementally.

Acceptance for first interactive desktop build: actual native emitted app code,
same shared source as Android, mouse drag/release, resize/DPI and idle tests,
explicit unsupported capabilities, no generated C or interpreter runtime.
A real Windows launch is required before claiming Windows compatibility.

CI: local first; cheap correctness gate, no default build artifacts, packaging
only on demand; short diagnostic retention. Keep existing independent oracles
until equivalent coverage passes. This proposal itself requires no CI run.
