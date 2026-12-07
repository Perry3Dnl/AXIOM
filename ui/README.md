# AXIOM UI

Optional UI project component, separate from [core](../core/README.md).

- [axui/](axui/README.md): the UI compiler: themes, layout, checks and the native emitter; [apps/perry/ui_test.axu](apps/perry/ui_test.axu) is the UI test app.
- [RENDERING.md](RENDERING.md): current direction—layout, pixels, text and hit testing implemented in AXIOM.
- [renderer/](renderer/README.md): first AXIOM software-rasterisation proof (connected to Android through the pixel display profile).
- [SPEC.md](SPEC.md): draft portable snapshot/event contract.
- protocol.py and tests/: headless reference validator/session tests.
- [examples/counter.axc](examples/counter.axc): application state, screen description and event behaviour in AXIOM.
- [platforms/android/PIXEL_DISPLAY.md](platforms/android/PIXEL_DISPLAY.md): live Android framebuffer surface and raw touch adapter.

The Android native-widget counter is a superseded architecture experiment. It still
uses Java to draw controls; it is not the target AXIOM-owned renderer. It uses
existing Out/In callbacks and a narrow activation
profile. It is not a new core UI device, full typed event API or general UI program
loader. Text input widgets and desktop rendering remain future milestones. The
existing Android Runner's Java interface is unchanged.

Dependency direction: platform renderer -> optional UI bridge -> AXIOM core.
Core never imports this package or Android/desktop widget APIs. Engine sources remain
at their current paths during the staged core/ layout migration.

Build and test using bounded GitHub Actions. No scheduled builds and no execution
on the owner's PC. See the platform README for transport, limits and test scope.
