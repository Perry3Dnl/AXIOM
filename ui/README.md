# AXIOM UI

Optional UI project component, separate from [core](../core/README.md).

- [SPEC.md](SPEC.md): draft portable snapshot/event contract.
- protocol.py and tests/: headless reference validator/session tests.
- [examples/counter.axc](examples/counter.axc): application state, screen description and event behaviour in AXIOM.
- [platforms/android](platforms/android/README.md): experimental native Android counter adapter.

The Android counter prototype uses existing Out/In callbacks and a narrow activation
profile. It is not a new core UI device, full typed event API or general UI program
loader. Text input widgets and desktop rendering remain future milestones. The
existing Android Runner's Java interface is unchanged.

Dependency direction: platform renderer -> optional UI bridge -> AXIOM core.
Core never imports this package or Android/desktop widget APIs. Engine sources remain
at their current paths during the staged core/ layout migration.

Build and test using bounded GitHub Actions. No scheduled builds and no execution
on the owner's PC. See the platform README for transport, limits and test scope.
