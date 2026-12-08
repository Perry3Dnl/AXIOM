# AXIOM UI compiler (axui)

Builds the design in [docs/proposals/ui-design.md](../../docs/proposals/ui-design.md): styles without CSS,
layout without margins, and checks that end Proven, Invalid or Conditional. It is a bootstrap compiler
written in Python (like `compiler/axc.py` and `core/native/android/direct.py`). Its output is ordinary
native-profile AXIOM, which `direct.py` turns into ARM64 machine code. It generates no C, Java or CSS.

```
python3 ui/axui/axui.py ui/apps/perry/ui_test.axu --report -o build/ui_test.axc
python3 core/native/android/direct.py build/ui_test.axc --frame 180x320 -o build/libaxiom_native.so
python3 ui/axui/axui.py --theme axiom.theme              # the whole theme as plain text
python3 ui/axui/axui.py APP.axu --explain 47             # final style of the element on line 47
python3 ui/axui/axui.py APP.axu --uses button            # every use of a style
python3 ui/axui/axui.py APP.axu --json                   # every result as one JSON object
```

## Files

| File | What it is |
|---|---|
| `ui/themes/axiom/theme.axt` | The theme `axiom.theme`: modes, tokens, scales, styles, defaults, transitions. |
| `ui/apps/perry/ui_test.axu` | The UI test app: five pages, a dialog, a live mode switch. |
| `theme.py` | Theme parser, `extend`/`override`, axes, states, resolution, pins. |
| `screen.py` | App files: header, state, element tree, expressions with value ranges. |
| `layout.py` | Exact layout (fractions of u) at one width and font scale, with its decisions. |
| `check.py` | All checks and the width proof. |
| `emit.py` | Style table, rectangles, touch handlers, transitions, idle skipping, as native AXIOM. |
| `tests/` | Unit tests, a brute-force comparison of the width proof, and the ARM64 code run in Unicorn. |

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
| Contrast | Proven, 426 pairs | Ink against the fill it is drawn on, every mode × variant × state (disabled exempt, as in WCAG), every value of a scale. |
| Layout | Proven, 86 intervals, 458 passes instead of 3,363 | Overflow, clipped controls, 48u tap targets, overlapping controls, at every whole width and each font scale. |
| System values | Conditional | `fps`, `draw_us`, `hz`, `shown` are capped to their shown digits at run time. |

The width proof is compared against laying out every whole width in `tests/test_axui.py`.

## What the native code does

- One style table of distinct looks (31 rows in the test app, from 56 style × variant × state uses).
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
