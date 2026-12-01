# AXIOM core

The core owns AXIOM program execution, value semantics, memory, bytecode validation
and capability checks. It must build and run without the optional UI component.

This directory is the core component's entry point during a staged layout migration.
The existing implementation remains at the paths in [component.json](component.json);
it has **not** been moved or duplicated yet. Active native/sequence optimization
branches and existing build scripts use those paths.

Target layout: engine, memory, compiler, registry and core conformance under core/;
the separate UI package, platform renderers and UI examples under sibling ui/.
Before moving source, coordinate with current owners and update CMake, Makefiles,
Windows scripts, Python import paths, workflows, docs and packaging together.
A successful Linux/Windows/Android build is required before that migration merges.

UI is an optional host capability, not a dependency of core. The initial UI proposal
lives in [../ui/SPEC.md](../ui/SPEC.md). It allocates no VM opcode or service number,
changes no AxHost ABI, and does not enable UI in existing programs.
