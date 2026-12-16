# AXIOM.Web

**Status: proposed subproject; no browser implementation or compatibility claims yet.** AXIOM programs already run in existing browsers as WebAssembly modules written by AXIOM's own compiler: see [wasm/README.md](wasm/README.md) (roadmap web.008).

## Mission

Build an independent web browser in AXIOM, using AXIOM Core, the shared UI renderer and the unified device interface. Native AXIOM websites are first-class; existing HTML, CSS, JavaScript and WebAssembly are compatibility inputs. Translate the old web into our execution and rendering model, not AXIOM into the old web. Do not use Chromium, Gecko, WebKit, Electron or a platform WebView as the browser engine. Browser application code, parsers, layout, compatibility semantics and browser policy are to be written in AXIOM; existing bootstrap tooling is not a claim of self-hosting.

## Platform contract

One browser source tree. Build the same source through the AXIOM toolchain for Windows 11, Linux and Android initially, and any future target implementing the required shared capabilities. Platform-specific windowing, input, display, accessibility, files, networking, secure storage, process isolation, clocks and GPU access belong in AXIOM Core's device/service implementations, not separate browser ports. Browser code uses explicit capability contracts and handles missing capabilities. Identical source does not imply identical binary, hardware features or performance. Track missing generic capabilities as Core issues rather than creating browser-specific native shims.

## Architecture

- Browser shell: navigation, tabs, history, bookmarks, downloads, settings and permission UI.
- Shared document/scene model: layout, text shaping, painting, hit testing, input, accessibility and invalidation, reusing AXIOM UI wherever contracts fit.
- Native AXIOM web format: versioned manifest, entry module, content type, assets, hash-pinned dependencies, declared capabilities and resource budgets. Define format and origin rules before implementation; use HTTPS and ordinary URLs. No mandatory HTML/CSS/JS/WASM output.
- Legacy HTML: standards-compatible tokenization, tree construction, DOM semantics and error recovery; CSS cascade, inheritance, layout and styling kept within compatibility modules.
- Legacy JavaScript: parse and lower to a compatibility execution representation with dynamic values, coercions, objects/prototypes, exceptions, event loop, promises and browser API semantics. Do not assume arbitrary JavaScript can be statically translated into ordinary typed AXIOM source or exact AXIOM arithmetic. Preserve specified IEEE-754 behavior where required. Legacy WebAssembly requires its own validation and semantics.
- Shared execution: use AXIOM's internal representation where semantic equivalence is established; otherwise keep explicit compatibility operations. No benchmark-specific shortcuts or weakening of AXIOM semantics.
- Networking: reuse shared HTTP/HTTPS, DNS and transport capabilities; define browser policies for redirects, cookies, caching, credentials, origins and cross-origin requests. No new transport protocol required.
- Separate privileged browser chrome from untrusted site content.

## Security gates (before executing downloaded code)

Treat native and legacy sites as untrusted equally. Default deny all host capabilities; bind grants to origin and browsing context, require explicit consent for sensitive devices, and expose no arbitrary syscalls, process creation or unrestricted file access. Enforce memory isolation, OS-backed low-privilege process sandboxing, origin isolation, validated IPC, resource limits and cancellation. Never execute arbitrary downloaded native machine code in the browser process. Validate modules, dependencies and generated code; use isolated execution with a narrowly mediated host interface. Disable active content until the isolation design is implemented and adversarially tested. Require certificate validation, secure update and cache handling, bounded parsing/decompression and no silent insecure fallback. Security guarantees require evidence, not just language-level capability declarations.

## Development roadmap

- [ ] W0 — Inventory Core capabilities and missing features; define shared interfaces, threat model, native format proposal and test harness. Do not interrupt current Core integration.
- [ ] W1 — AXIOM-written browser shell with local inert native document fixtures: address bar, tabs, navigation, scroll, resize and text input. Same source on all three initial targets as capabilities become available.
- [ ] W2 — Fetch and display inert native documents over HTTPS; validate certificates, content limits, redirects and origin metadata. No remote active code.
- [ ] W3 — Implement isolation and authority gates; enable a minimal native AXIOM interactive site only after negative security tests pass. Verify budget exhaustion, cancellation and renderer recovery.
- [ ] W4 — Legacy HTML/CSS static pages: text, links, images, forms (submission policy), box layout, cascade and responsive behavior. Start with local fixtures and a clearly documented supported subset.
- [ ] W5 — Legacy JavaScript and DOM runtime: gradually add language features and browser APIs, event handling and asynchronous behavior. Gate active legacy code on the same security boundary.
- [ ] W6 — Expand web compatibility: media, accessibility, advanced layout, storage, graphics, workers and WebAssembly; prioritize by evidence and real-world compatibility gaps.
- [ ] W7 — Harden and package native browser builds; independent security review, performance comparisons and release criteria. Full modern-web parity is a long-term goal, not an MVP claim.

## Acceptance and evidence

Use deterministic local fixtures first; test parser recovery, layout snapshots, navigation state, input, permission denial, origin separation, malformed content, resource exhaustion and cross-platform behavior. Use relevant upstream Web Platform Tests and Test262 cases as compatibility expands; record exact subset, revision and results, including failures. Compare native and legacy rendering only for equivalent fixtures. Measure startup, responsiveness, memory, rendering and compatibility without claiming superiority before matched tests.

First demonstrable milestone: the same AXIOM browser source builds and opens an inert native AXIOM page on each available initial platform; no embedded external browser and no browser-specific platform code. Later demonstrate a native interactive page and equivalent legacy page under enforced isolation.

Keep browser work separate from core optimization and physics benchmarks. Generic engine gaps are coordinated with Core maintainers; no new opcodes or shared semantics without registry coordination. Prefer local tests and narrow manual CI; no new scheduled jobs or paid runners. Record proposed, implemented, executed and independently verified status separately.

## Proposed directory structure

`web/browser/` (AXIOM shell), `web/native/` (native document format), `web/compat/` (legacy parsers and execution), `web/tests/` (fixtures and conformance). Create source directories when their first real implementation lands; do not add placeholder code or claim compilation support prematurely.

Open decisions: native media type and manifest schema, browser/renderer interface, process-isolation contract per platform, compatibility IR boundary, release and conformance thresholds. Resolve with specifications and tests before committing stable interfaces.
