# AXIOM-owned software renderer

The target for AXIOM UI is now UI implementation in AXIOM, including layout,
rasterisation, glyph coverage, widgets and hit testing. The earlier Android
native-widget counter is a superseded experiment, not the intended renderer.

counter.axc is the first executable proof of that direction. AXIOM computes every
RGB pixel: rectangle geometry, a small original 5x7 bitmap glyph set, integer-scaled
text, button labels and surfaces, counter state and coordinate hit testing.
It uses no Java, Rust, C++ or C renderer, native widgets, native font engine, SVG,
HTML, browser layout, GPU drawing library or generated C/native module.

The existing AXIOM interpreter is still implemented in C and the existing source
compiler uses Python to emit portable bytecode. This work does not replace those
tools. "Written in AXIOM" describes the UI implementation, not a claim that the
execution engine or operating system has been rewritten.

## First proof, not Android display integration

The demo writes already-computed pixels as P3 PPM images through Out. A PPM image
viewer or the test's PNG encoder only displays/packages those RGB values; it does
not draw the UI. The host supplies pointer-release coordinates as two integer lines
through In. AXIOM chooses the button and updates the state. No host button IDs or
native controls are involved. The [Android pixel display profile](../platforms/android/PIXEL_DISPLAY.md) now connects
this same raster kernel to a live display with dirty patches and raw coordinate input.
The earlier counter APK used native widgets; the new AXIOM Pixels APK presents the
AXIOM-generated framebuffer.

Input starts with viewport width and height, one per line (128..256 each).
It then accepts x and y, one per line, for each release. Negative and outside
coordinates miss. PLUS increments up to 9999; RESET clears to zero. Rectangles
include their left/top edge and exclude right/bottom. The two buttons have a gap.
The program emits one initial frame, then one after every coordinate pair and
ends after 1000 pairs. Fonts cover the demo's ASCII labels and digits; other glyphs
are blank. Unicode shaping, scalable fonts, keyboard, accessibility, scrolling,
pointer capture, arbitrary layouts and high-performance frame delivery are future work.

The renderer is pure AXIOM functions plus Out/In effects in the demo. PPM is an
unoptimised diagnostic transport, not a production graphics API or a performance
claim. Future platforms should accept an AXIOM-produced framebuffer and raw input
without implementing widget layout, text painting or hit testing themselves.

## Hosted evidence

The software-renderer Actions workflow compiles this program to bytecode, builds
the unchanged interpreter, then runs the renderer with no optional native module.
An independent Python test checks emitted pixels against a geometric/font oracle,
pointer-edge hit tests and counter updates at different sizes, and explicit invalid
viewport rejection. It writes lossless PNG previews from AXIOM's RGB bytes using
only PNG framing/zlib; no Python UI drawing implementation is used in the app.
The independent oracle exists only in tests.

All execution is bounded and happens in GitHub Actions, never the owner's PC.
