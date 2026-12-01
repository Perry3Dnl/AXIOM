# AXIOM UI

Optional UI project component, separate from [core](../core/README.md).
The first milestone is a versioned, bounded snapshot/event contract and a headless
reference implementation. **It is not yet a working AXIOM UI device or Android
renderer.** The current Android Runner's interface remains Java.

Planned dependency direction: platform renderer -> UI host bridge -> AXIOM core.
Core never imports this package or Android/desktop widget APIs.

- [SPEC.md](SPEC.md): draft protocol, authority, event delivery and implementation milestones.
- protocol.py: standard-library reference validator and headless session boundary.
- examples/counter.json: proposed counter screen data, not AXIOM source or executable bytecode.
- tests/test_protocol.py: bounded contract acceptance tests.

The reference accepts descriptors and events only. It never evaluates source,
executes a command, opens a URL, accesses a user file or runs AXIOM code.
Applications will own their state and update logic in AXIOM; adapters own native
widgets. That engine binding and the first Android renderer are subsequent work.

Tests run through the UI boundary GitHub Actions workflow. No builds/tests run on
the owner's PC. No scheduled jobs or expensive Android builds are added here.
