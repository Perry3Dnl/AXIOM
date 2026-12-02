# Earlier AXIOM native-widget counter experiment

The current APK launches the [AXIOM pixel display](PIXEL_DISPLAY.md), not this
native-widget screen. This document describes the retained internal experiment.

## Historical counter profile

A separate developer-preview app under ui/. The existing Android Runner and core
engine source are unchanged. Requires Android 9+ and ARM64 or x86_64. The APK embeds
the existing interpreter compiled with the Android NDK, and portable counter.axiom
compiled from ui/examples/counter.axc at build time. No C compiler or Python on phone.

Tap **Start AXIOM counter** to grant this bundled program UI access. It supplies
the complete screen and counter state. Increment and Reset send activation IDs to
AXIOM; Android does not calculate the counter. Stop terminates the isolated process,
including while it is blocked waiting for an event. Leaving the app also stops it.

This is the experimental **counter activation profile**, not a new AXIOM UI device
or final host ABI. It uses existing Out/In callbacks. Program startup reads a
host-generated session token through @In.line. present emits a decimal UTF-8 byte
length, LF and exactly that many JSON bytes. Each frame is validated, staged as native
widgets, committed and acknowledged before the engine continues. A live activation
delivers one ASCII target ID through @In.line. Session/revision/sequence and enabled
target checks remain in the adapter; only one activation may be pending. No new VM
opcode, registry service ID, compiler feature or core dependency is introduced.

Supported widgets: text, button, row, column, scroll. Input widgets/change events
are deliberately rejected by this profile until a full typed event binding exists.
The adapter accepts only the bundled program through its normal UI; importing UI
programs is future work. The activation transport is not JSON event decoding inside
AXIOM. Limits: 64 KiB program/frame, 256 nodes, 16 tree levels, 64 children per group,
10 seconds for a program to produce/acknowledge a response. Idle event waiting has
no fixed timeout. The counter program stops after 1000 activations. It resets on
restart; rotation/backgrounding stop the worker. No file/network/DHMP devices offered.

The renderer creates controls before replacing the current screen. Validation and
construction failures stop the worker and keep the prior screen. Native rendering
rollback under OS/resource failure is not proven. The headless protocol remains the
portable contract reference. JSON parsing rejects invalid UTF-8, duplicate keys,
unknown fields, noninteger protocol numbers, stale revisions and unknown widgets.

Hosted acceptance builds ARM64/x86_64, runs the same bytecode through the console
engine, then uses an Android 10 x86_64 emulator to click Increment/Reset, stop and
restart a worker waiting for input, and run a test-only AXIOM variant adding seven.
The variant checks that arithmetic comes from AXIOM, not a hardcoded Android counter.
It also checks session/parse/ordering failures. Physical ARM64 testing is separate.
Debug-signed APK is a preview, not production release signing.

Use the AXIOM UI Android counter Actions workflow for builds/tests. All execution
for this work takes place in GitHub Actions, never the owner's PC.
