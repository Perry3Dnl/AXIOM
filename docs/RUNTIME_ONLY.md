# Run AXIOM with just the engine and program

The supported runtime-only path is:
AXIOM bytecode program (.axiom) -> prebuilt AXIOM engine -> execution.

The user's machine does not need a C compiler, Python, the source checkout or an
optional native module to run that bytecode. The existing interpreter implements
the full currently supported bytecode language; it is not the integer-only subset
accepted by the optional C-generating backend.

## Separate authoring, building and execution

| Stage | Input -> output | Tools required on that machine |
|---|---|---|
| Build the engine | Engine C implementation -> OS/CPU executable | C compiler and build tools; performed in Actions |
| Author from source | Human-readable AXIOM-C (.axc) -> AXIOM bytecode (.axiom) | Python AXIOM frontend; no C compiler |
| Run a program | .axiom + prebuilt engine -> results/effects | Matching engine and standard OS libraries |
| Optional accelerator | Selected bytecode functions -> C -> native library | Separate opt-in build tools; not required or included |

AXIOM-C is the readable AXIOM source notation, not the C programming language.
A .axiom file is portable bytecode, not an OS executable. Running source .axc
directly without the frontend is not implemented by this distribution.

No new interpreter is needed for this deployment model. This change makes the
existing engine easy to distribute and tests the absence of a runtime toolchain
dependency. It does not claim interpreter speed equals compiled machine code.

## Hosted packages

The runtime-bundles workflow builds and validates these developer-preview artifacts:

| Target | Archive | Engine |
|---|---|---|
| Linux x86-64 | axiom-linux-x86_64.tar.gz | axiom |
| Windows x86-64 | axiom-windows-x86_64.zip | axiom.exe |

Download them from the workflow run's Artifacts section. They are CI artifacts,
retained for 14 days, not published stable releases. The workflow can be run
manually to regenerate packages for its selected repository revision.

Each archive contains the engine, four compiled example programs, README.txt,
runtime.json with build identity and host information, and SHA256SUMS.json.
Source, Python tooling, generated C and optional native libraries are excluded.
The hashes check integrity and are not a publisher signature.

Example invocation after extracting on a matching system:
~~~
./axiom programs/hello.axiom
~~~
Windows:
~~~
.\axiom.exe programs\hello.axiom
~~~
These document the deployment interface. Project execution in this session stays
on GitHub-hosted runners, not the owner's PC.

A release package is OS/CPU-specific. Linux uses normal system libraries and the
hosted build's libc environment, recorded in runtime.json; it is not a universal
static Linux executable. Windows is built with /MT so no separate MSVC C runtime
installation is required; normal Windows system DLLs are still required.

## Programs and capabilities

The exact same .axiom program bytes are compared between the two OS packages.
Code portability does not imply identical host devices or privileges: a program
can inspect offers(), and --describe reports the host's available services.
Native raw-IPv6 DHMP remains Linux-specific; see AXIOM_DHMP.md.

hello.axiom prints a greeting.
semantics.axiom exercises exact big/rational arithmetic, sequences, records and
a closure, bitwise operations, scatter, failure matching and a step budget.
input.axiom echoes one UTF-8 input line.
failure.axiom deliberately exits with the explicit failure !Expected.

## Acceptance checks

Build-time Python packages precompiled bytecode. The acceptance test then extracts
only the archive into a fresh directory, starts the engine there by absolute path
and gives it a PATH containing an empty directory. Compiler/Python tool commands
are confirmed absent from that child search path; no --native library is supplied.
It verifies output, Unicode input, exit status, explicit failure, and record/replay.
Python is the external CI test driver, not a dependency shipped to the program.

A final hosted job compares the four bytecode files byte for byte across OS builds.
All jobs are bounded and path-filtered, with no schedule or user-PC execution.

An interpreter-only package preserves AXIOM checks, exact arithmetic and host
boundaries. It is not a sandbox against implementation bugs; this packaging work
does not establish production security or add a replacement memory allocator.
