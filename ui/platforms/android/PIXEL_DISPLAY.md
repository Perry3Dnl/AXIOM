# AXIOM renderer connected to Android

The APK now launches PixelActivity and displays the RGB pixels computed by the AXIOM
software renderer. It installs as AXIOM Pixels (application ID ends .pixels) beside
the previous counter app. Open the app; tap the AXIOM-drawn PLUS and RESET areas.
Back closes the worker. Returning/rotation starts a fresh counter.

All normal visible content is the AXIOM framebuffer: text, shapes, palette, layout,
hit testing and counter state. The Android layer performs bitmap presentation and
forwards pointer-release coordinates through the unchanged JNI Out/In bridge. It
does not create native buttons/labels for the AXIOM screen, call a native font engine,
recognise button IDs, or compute the counter. PixelSurface.drawBitmap is a surface
copy, not a second UI renderer. Android's system bars and error diagnostics remain
platform facilities. The bridge/entry point are Java and the existing interpreter is
C; the whole executable/OS stack is not claimed to be AXIOM-authored.

The renderer operates at 160x128, presented with nearest-neighbour scaling and
aspect-preserving letterboxing. The device bridge inversely maps that presentation
transform before sending raw integer coordinates; AXIOM handles all control hit
testing. This prototype does not claim phone-native resolution or 60 fps.

AXIOM's display_tail.axc shares the exact raster kernel from counter.axc at build
time. Initial pixels arrive in strips. Changed count values redraw a 72x24 region;
misses/unchanged values send no pixels. Dirty-region selection is AXIOM code.
Existing Out/In callbacks carry bounded length-prefixed ASCII RGB patches and a
frame-complete marker. The generic JNI framing implementation is unchanged.

Patch chunks contain AXP1, surface dimensions, x/y/width/height and exact RGB values.
AXDONE commits all pending patches atomically to the visible bitmap. Initial surface
coverage is required. At most 64 KiB/chunk, 256 patches and one surface's pixels per
commit; only one pointer event may be outstanding. Each chunk is acknowledged;
only frame-complete acknowledgements enable the next event. A 10-second response
deadline prevents a stuck program freezing the app; idle waiting is unbounded.
The AXIOM demo's 1000-event bound remains.

Hosted tests compare actual bitmap contents against independent pixel fixtures,
dispatch MotionEvent coordinates through the surface, check 1728-pixel dirty updates
and zero-pixel misses, reject malformed/incomplete patches, restart blocked workers,
and display a different AXIOM +7 program on the same adapter. No core source/ABI/
opcode changes or generated C/native program module. ARM64 and x86_64 are built;
Android 10 x86_64 emulator execution is tested, physical phones are tested separately.

This is unoptimised RGB text transport; binary buffers, higher resolution, richer
fonts, keyboard/accessibility, pointer capture and performance work remain. The
older CounterActivity native-widget experiment is kept internally for regression
tests and is not the launcher.
