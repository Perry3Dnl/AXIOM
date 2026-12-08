# Static HTML target

`python3 ui/axui/axui.py ui/apps/web/demo.axu --target html -o build/demo.html`

The existing AXU parser, pinned theme resolution and shared UI checks run before
HTML serialization. This is a compile-time compatibility output, not interpreted
AXIOM or an AXIOM browser. Static columns, grids, responsive fit cases, literal text, static mode and theme
styles, spacing, text wrapping and scrolling are supported. Width classes select
by viewport width, rounding fractional widths down to whole logical units. Other
elements, state, motion, and unsupported layout properties reject explicitly.
HTML text is escaped. Logical UI units map to CSS pixels in this profile;
browser fonts and layout are not pixel-identical to native rendering. Native
layout checks are not a browser accessibility or rendering proof.

The bootstrap serializer is Python, like the existing UI compiler. No Python or
JavaScript is required by the output page. Future work: shared layout fidelity,
browser tests, semantic elements, dynamic state and interaction, then native
AXIOM page rendering. No claim of native client-side computation.
