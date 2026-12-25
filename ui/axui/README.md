# AXIOM UI compiler (axui)

Builds the design in [docs/proposals/ui-design.md](../../docs/proposals/ui-design.md): styles without CSS,
layout without margins, and checks that end Proven, Invalid or Conditional. It is written in EXONOMS
(`axui.axc`, with the command line in `main.axc`); `sh ui/axui/build.sh` checks it with axcheck and compiles
it with axs to `ui/axui/build/axui`. Its output is ordinary native-profile AXIOM, which `direct.py` turns into
ARM64 machine code. It generates no C, Java or CSS.

```
sh ui/axui/build.sh                                     # build ui/axui/build/axui (qemu-aarch64 runs it off ARM64)
ui/axui/build/axui ui/apps/perry/ui_test.axu --report -o build/ui_test.axc
python3 core/native/android/direct.py build/ui_test.axc --frame 180x320 -o build/libaxiom_native.so
ui/axui/build/axui --theme axiom.theme                  # the whole theme as plain text
ui/axui/build/axui APP.axu --explain 47                 # final style of the element on line 47
ui/axui/build/axui APP.axu --uses button                # every use of a style
ui/axui/build/axui APP.axu --json                       # every result as one JSON object
ui/axui/build/axui APP.axu --target html -o page.html   # the static HTML target (HTML_TARGET.md)
```

Run it from the repository root (themes are found under `ui/themes`, and `--path DIR` adds a root).
Errors are printed on standard output, since AXIOM has no error stream yet.

## Files

| File | What it is |
|---|---|
| `ui/themes/axiom/theme.axt` | The theme `axiom.theme`: modes, tokens, scales, styles, defaults, transitions. |
| `ui/apps/perry/ui_test.axu` | The UI test app: five pages, a dialog, a live mode switch. |
| `axui.axc` | The whole compiler in EXONOMS: themes (parser, `extend`/`override`, axes, states, resolution, pins), apps (header, state, element tree, expressions with value ranges), exact layout at one width and font scale, all checks and the width proof, the report and JSON, the native emitter (style table, rectangles, touch handlers, transitions, idle skipping) and the static HTML target. |
| `main.axc`, `build.sh` | The command line, and the script that checks and compiles the two files together. |
| `tests/*_test.axc` | Tests in EXONOMS (run by `tools/test/build/axiom-test ui/axui/tests`): every output byte for byte against `tests/golden` (captured from the Python version it replaces), error cases, broken themes, the HTML baselines, the width proof against laying out every whole width, and `native_test.axc`: the UI test app's emitted program compiled by axs to WebAssembly and driven by `web/wasm/drive.mjs` with a fixed clock (pages, the pressed transition, disabled while busy, dark mode, idle frames, slider drag, list scroll), pixels checked against the theme's colours. |
| `ui/apps/android/check_ui_test.axc` | Taps through the UI test app on an Android emulator with adb and checks screen pixels against the theme (CI job `app` of `ui-test-app.yml`). Built with `sh ui/axui/build.sh --program ui/apps/android/check_ui_test.axc build/check_ui_test`. |

## The language in one screen

```
app perry.ui_test
theme => axiom.theme#bdb702cbe140a3c8        # pinned; a wrong pin prints the right line
target 360u x 640u                           # native frame is 1px = 2u
check width 320u..1440u font 1.0, 1.5, 2.0   # the proof covers every whole width and these font scales

state
  count  0..9999 = 0                         # every value has a range; assignments are proven to stay in it
  mode   light | dark | contrast = light

motion reduced when reduce == 1

screen
  with mode mode                             # run-time mode: only token values change
    column theme.screen gap: space.m inset: space.m overflow: scroll
      Text theme.title "AXIOM UI"
      row gap: space.s overflow: wrap
        Button "ADD" on: count = min(count + 1, 9999)
        Button theme.button(tone: count ? 0 -> ghost | _ -> danger) "RESET" on: count = 0
      switch page
        0
          Text "PAGE ZERO"
        _
          Text "OTHER"
      Overlay open: dialog == 1
        column theme.card
          Button "CLOSE" on: dialog = 0
```

Elements: `Text Button Checkbox Switch Slider Box` (sliders drag; the top column scrolls by drag when its content is taller than the screen). Layout: `column row grid stack`, plus `switch` (state),
`fit` (width class), `with mode`, `Overlay`. Keys at the use site are layout only (`gap inset align
overflow grow width height cols`), plus `on value enabled loading a11y open`, and `fill:` with a theme
scale on a `Box`. Setting a look (`ink: …`) on an element is an error that says to add a variant.

## Checks

| Check | Outcome in the test app | How |
|---|---|---|
| State ranges | Proven | Interval arithmetic over declared ranges; a fix like `min(count + 1, 9999)` is printed. |
| Labels | Proven | Every control has text or `a11y:`. |
| Contrast | Proven, 543 pairs | Ink against the fill it is drawn on, every mode × variant × state (disabled exempt, as in WCAG), every value of a scale. |
| Layout | Proven, 92 intervals, 485 passes instead of 3,363 | Overflow, clipped controls, 48u tap targets, overlapping controls, at every whole width and each font scale. |
| System values | Conditional | `fps`, `draw_us`, `hz`, `shown` are capped to their shown digits at run time. |

The width proof is compared against laying out every whole width in `tests/proof_test.axc`.

## What the native code does

- One style table of distinct looks (31 rows in the test app, from 46 style × variant × state uses).
- Rectangles are fixed at compile time. A `switch` reserves its largest case, and numbers reserve room for their largest value, so no state change moves anything.
- A pressed button eases from its pressed color back to rest with the theme's motion token and curve. Under reduced motion it uses the `reduced:` choice.
- An idle frame draws nothing. Each of the 3 frame buffers remembers which state version it holds (`native_frame`), and drawing happens only when the version changed or an animation runs.

## Drag

`direct.py` passes finger-down and move events to an optional `ui_move(x, y, gesture)`; a lifted finger is
still a tap for `ui_touch`. Moves are not queued: the render thread reads the newest position, so a fast drag
can never push taps out of the queue. The emitted `ui_move` grabs the slider under the finger on finger-down
(else the scrolling screen), drags it, and a drag of more than 6px is not also a tap. A `switch` case scrolls
only as far as its own content, and switching pages clamps the offset. Scrolling uses 6 native slots, so an
app that drags has room for 10 state values.

## Not yet

- No text input (no keyboard path in the direct Android app yet).
- Font scale is proven for 1.0 to 2.0; the native app draws at 1.0 (the bitmap font has 14t, 28t, 42t).
- No TalkBack: NativeActivity without app Java has no accessibility tree to fill (open question 2 in the design doc).
- Repaint is per frame, not per element; per-element repaint needs per-buffer damage tracking.
- `canvas` elements are not built yet; scales are.
