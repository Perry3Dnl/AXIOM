# AXIOM UI implementation direction

Owner decision, 2026-12-02: the UI itself must be drawn and implemented in AXIOM.
The native-widget Android demo established interactivity, but its Java renderer
is not the architecture to extend as AXIOM UI.

## AXIOM owns

- Layout and clipping.
- Pixel generation and compositing.
- Glyph rasterisation and text placement.
- Widget appearance and interaction state.
- Coordinate hit testing, focus, event routing and application state.

## Minimal device boundary

A future host should expose a pixel surface and raw input/lifecycle facts. It may
allocate/map/present a surface, report dimensions, deliver pointer/key events and
connect platform facilities. It must not choose fonts, position controls, calculate
button appearance, implement widget hit testing or interpret a widget tree for
AXIOM. No final surface API, service number or host ABI is allocated here.

A stock Android app still needs an operating-system entry point and display/input
connection, and the current AXIOM engine is written in C. An all-AXIOM rendering
library does not eliminate those execution/platform dependencies. Replacing the
engine itself, bootstrapping AXIOM or targeting an OS-free framebuffer is separate
work, not something this UI milestone claims to have achieved.

## Migration

1. Prove rendering and coordinate-driven interaction in AXIOM itself
   ([renderer/](renderer/README.md)).
2. Define a bounded framebuffer/raw-input capability independent of widgets.
3. Connect the AXIOM framebuffer to an Android surface with minimal device glue
   (implemented as a prototype in platforms/android/PIXEL_DISPLAY.md).
   Report the glue's actual implementation language and never call it pure AXIOM.
4. Move the prototype off native controls, then add richer rendering, text,
   keyboard/focus/accessibility and a second platform using the same AXIOM renderer.

The existing Java prototype remains available while being superseded. No rewrite
of its files or core is part of the first rasterisation proof. UI work stays in ui/;
core/ remains independent.
