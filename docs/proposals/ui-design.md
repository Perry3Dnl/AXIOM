# AXIOM UI design: styles, layout and checks

Status: **proposal** (no code yet). Structure and wording base by Perry; adjustments and compiler
notes by Claude, 2026-12-03. Perry decides every open point. This comes before the UI test app,
which should exercise every element and rule listed here.

Like [modules-v2.md](modules-v2.md), this is written for AI models that read and write AXIOM UI code,
and for the people reviewing them. Syntax shown here is a proposal and does not compile yet.
Where Claude changed Perry's write-up, the change is marked **Adjusted** with the reason.

## 0. Why not CSS

CSS was built for documents written by people, styled later by other people, in a browser that must
never refuse a page. AXIOM is the opposite: the code is written mostly by AI, it is compiled, and the
compiler is allowed to refuse.

| CSS problem | Why it hurts an AI | AXIOM answer |
|---|---|---|
| Cascade and specificity | An element's look depends on rules in other files and their order. | No cascade. An element names one style; that style is its whole look. |
| Class names are strings | A typo or an invented class silently does nothing. | Styles are names in a pinned module; unknown names are compile errors. |
| Selectors at a distance | A rule can change elements it never names. | Nothing styles an element except the style it names. |
| Margins collapse and fight | Spacing depends on neighbours. | No margins. The parent sets gaps. |
| Overflow is silent | Text leaks out or is cut without warning. | Overflow must be declared. |
| `z-index` | Stacking is a global number contest. | Child order, plus one overlay layer. |
| Units mix freely | `13px` beside `1em` beside `%`. | Typed units, wrong mixes are errors. |
| Accessibility is optional | Low contrast and unlabeled buttons ship. | Checked by the compiler. |
| "Works on my screen" | Layout breaks at a width nobody tried. | Proven across a width range. |

What CSS gets right, and we keep: one shared look for a whole app (global classes), design tokens,
and themes like dark mode.

## 1. Theme architecture and token discipline

- **Pinned theme modules.** A theme is imported as a pinned module (`theme => perry.theme#…`), so
  changes are explicit, version-locked and auditable. It is an ordinary modules-v2 module.
- **Two layers.** *Tokens* hold raw values (colors, spacing, text sizes, radii, motion, width classes).
  *Styles* are built only from tokens, never raw literals.
- **Theme-only escape hatch.** Raw values (`raw(13t)`) are allowed only inside the theme module,
  so one-off magic numbers cannot spread into application code.
- **Modes inside the theme.** **Adjusted.** Perry's version switches to a dark look with
  `with theme.dark { … }` and a pin change. But dark mode is usually chosen at run time (by the user
  or the phone), and a pin cannot change at run time. So light, dark and high contrast become
  **modes**: each color token has one value per mode, in the same theme module. A pin change still
  means "the design changed"; a mode change does not.
- **Lexical mode scopes.** A dark panel inside a light screen is an explicit block:
  `with mode dark { … }`. It swaps token values only inside the block, never through inheritance
  at a distance. The mode can be a run-time value: `with mode s.user_mode { … }`.
- **Default per element kind.** **Adjusted (open, see §9).** The theme names one default style per
  element kind, so `Button("Run")` means `Button(theme.button(), "Run")`. Less noise; the compiler
  can still print exactly what was used.

```
# perry/theme.axc
theme perry.theme

modes light, dark, contrast        # first one is the default

tokens
  space   s: raw(4u)   m: raw(8u)   l: raw(16u)   xl: raw(24u)
  radius  s: raw(2u)   m: raw(6u)   full: round
  text    body: raw(16t)   small: raw(13t)   title: raw(22t)
  font    ui: builtin.sans   mono: builtin.mono
  motion  quick: raw(120ms, ease_out)   calm: raw(240ms, ease_in_out)
  width   compact: raw(0u..599u)   regular: raw(600u..1023u)   wide: raw(1024u..)
  color
    surface   light: raw(oklch(0.98 0.00 0))   dark: raw(oklch(0.18 0.01 250))  contrast: raw(#000)
    ink       light: raw(oklch(0.20 0.01 250)) dark: raw(oklch(0.94 0.00 0))    contrast: raw(#fff)
    accent    light: raw(oklch(0.55 0.18 255)) dark: raw(oklch(0.70 0.15 255))  contrast: raw(#ff0)
    on_accent light: raw(#fff)                 dark: raw(oklch(0.15 0.02 255))  contrast: raw(#000)
    danger    light: raw(oklch(0.55 0.20 25))  dark: raw(oklch(0.68 0.17 25))   contrast: raw(#f60)

styles
  button
    axes   tone: primary | ghost | danger     size: m | s | l
    fill   tone ? primary -> color.accent | ghost -> none | danger -> color.danger
    ink    tone ? primary -> color.on_accent | ghost -> color.accent | danger -> color.on_accent
    text   size ? s -> text.small | m -> text.body | l -> text.title
    inset  space.m
    corner radius.m
    states
      pressed   fill: shade(fill, -1)
      focused   ring: color.ink
      disabled  fill: fade(fill)  ink: fade(ink)
      loading   from disabled  show: spinner

  link extends button
    override fill   none
    override inset  space.s

defaults
  Button -> button(tone: primary, size: m)
  Text   -> body
```

Colors are written in OKLCH (a color space where equal steps look equal), so `shade`, `fade` and
contrast can be computed exactly at compile time. They compile to sRGB pixels.

## 2. Style composition and referencing

- **Typed style values, zero strings.** Styles are compiler-resolved names, not string class names.
  A typo or missing reference is a compile error that lists the closest real names.
- **Direct single-hop binding.** An element names its style directly:
  `Button(theme.button(tone: primary), "Run")`. No selector matching: one readable hop from
  element to style.
- **Declared variants as axes.** **Adjusted.** Perry's version has one flat list
  (`variants: primary, ghost`). Real buttons vary on more than one thing (tone *and* size), and a flat
  list makes you write `primary_small`, `primary_large`, … So a style declares **axes**, each a closed
  list: `tone: primary | ghost | danger`, `size: s | m | l`. An element picks at most one value per
  axis (named, `tone: primary`); missing axes take the first value. The compiler therefore knows the
  full, finite set of combinations and checks every one.
- **Explicit merge conflicts (`override`).** **Adjusted.** Perry's version merges styles with `+`,
  wherever styles are used. Merging at the use site brings back the "where did this look come from"
  problem. So merging happens only **inside the theme**: a style may `extend` one other style
  (one base, no diamonds), and every field it changes must say `override`. Without `override`, a clash
  is a compile error. The same rule applies between axes: if both `tone` and `size` set the same field,
  that is a compile error unless the style says which one wins.
- **Layout-only element overrides.** At the use site an element may set layout fields only
  (`width`, `height`, `grow`, `align`), and **only with tokens** (**Adjusted**: Perry's version did
  not say tokens; raw numbers here would bring magic numbers back). Color, font, border, corner and
  inset are never overridden; a different look needs a named variant in the theme.

```
theme => perry.theme#9c1e…

screen(s:State) =
  column(gap: space.m, inset: space.l, overflow: scroll)
    Text(theme.title, "AXIOM UI test")
    row(gap: space.s, overflow: wrap)
      Button(theme.button(tone: primary), "Run", on: run)
      Button(theme.button(tone: ghost, size: s), "Reset", on: reset)
      Button("Default look", on: noop)            # uses defaults.Button
    Button(theme.button(tone: s.dangerous ? true -> danger | false -> primary), "Delete", on: delete)
```

An axis value can come from state at run time, but it is always one of the declared values, so the
compiler still knows every look that can appear. `theme.button(tone: red)` fails with
`red is not a tone of button; tones are primary, ghost, danger`.
`Button(theme.button(), "Run", ink: color.danger)` fails: `ink is not a layout field`.

## 3. Layout, units and responsive guarantees

- **Primitives.** `row`, `column` (a line of children with `gap`, children may `grow`), `grid`
  (columns as shares or token widths), `stack` (children on top of each other), `scroll` (one child,
  larger than its viewport), and `fit` (**Adjusted**, added: picks a layout by width class,
  `fit compact -> column … | _ -> row …`. This replaces media queries).
- **Margin-free, parent-owned spacing.** No margins. A container sets `gap` between children and
  `inset` between its edge and its children (**Adjusted**: gap alone cannot space content from the
  container's border). Alignment is a field of the parent.
- **Explicit overflow.** Any container whose content can be larger than its space must declare
  `overflow: clip | scroll | wrap | ellipsis`. The compiler knows which containers can overflow;
  a missing declaration there is an error.
- **Child-order layering, plus one overlay layer.** **Adjusted.** Later children draw over earlier
  ones; there is no z-index. But menus, tooltips, dialogs and toasts must escape a clipped parent, so
  they go to one **overlay layer** above the screen, opened and closed with effects
  (`>Overlay menu(…)`). Last opened is on top.
- **Compile-time typed units.** **Adjusted.** Perry's list (`px`, `em`, `rem`, `%`, `vh`) is the CSS
  set, and it brings CSS problems along: `em` depends on the parent, `%` means different things on
  different properties. AXIOM gets fewer units, each with one meaning:

  | Unit | Meaning |
  |---|---|
  | `u` | Layout unit, same physical size on every screen (Android dp). |
  | `t` | Text unit; grows with the user's font-size setting. |
  | `fr` | Share of leftover space in a row or grid. |
  | `ms` | Time, for motion. |
  | `px` | Device pixel; only inside `raw(…)` in a theme, for hairlines. |

  Adding `u` to `t` is an error. Multiplying a size by a plain number is fine. Instead of `%` and `vh`,
  use `fr`, `grow` or `fit`.
- **Images** declare their size or aspect ratio, so layout is known before the pixels arrive.
- **Continuous width-range verification.** The compiler proves the layout for every width in the
  declared range (default 320u to 1440u), failing if elements overlap or clip anywhere in it.
  **Adjusted**, added: the same check is repeated at font scales 1.0, 1.5 and 2.0, because large
  user text breaks layouts as often as narrow screens do. How it is solved is in §5.

## 4. States, accessibility and rendering

- **Exhaustive interaction states.** Each element kind has a fixed list of required states
  (Button: rest, pressed, focused, disabled, loading; Input: rest, focused, disabled, invalid).
  A style must define each, or take it from another named state (`loading from disabled`).
  A missing state is a compile error. How states combine with variants is in §5.
- **Compile-time accessibility checks.** Contrast (4.5:1 for body text, 3:1 for large text and icons,
  the WCAG levels), minimum tap target 48u × 48u, and a label on every control (an `a11y:` label for
  icon-only controls). **Adjusted**: contrast is checked for **every mode × every axis combination ×
  every state**, and colors must be opaque so the background is always known from child order.
- **Motion.** **Adjusted**, added: transitions use motion tokens and happen only between declared
  states. When the system asks for reduced motion, every transition is instant.
- **Effect-tracked surgical redraws.** A state change is an effect. The compiler maps each state field
  to the elements that read it and redraws only those. Details in §5. Lists use a key
  (`each s.items key item.id`) so elements keep their identity and state when items move.

## 5. Compiler notes

These are the places where a strict static UI compiler usually hits edge cases.

### 5.1 Variant combinations and merge precedence

- **Composable, one per axis.** Variants on different axes compose (`tone: primary, size: s`);
  values on the same axis are mutually exclusive. If two axes set the same field, compilation fails
  unless the style declares which wins (`override text by size`).
- **States are applied after variants.** Resolution order is fixed: base style → `extend` overrides →
  axis values → state. States are written as functions of the already-resolved fields
  (`disabled fill: fade(fill)`), so when `primary` changes `fill`, its `disabled` adapts automatically.
  A state may also name a token directly; then it applies to every variant unchanged.
- **Every combination is checked.** Because axes, states and modes are all closed lists, the compiler
  enumerates every combination and runs the contrast and tap-size checks on each. A failure names the
  exact combination (see 5.4). If the product gets large, combinations whose relevant fields resolve
  to the same values are checked once.

### 5.2 Width-range solving at inflection widths

- Between two layout decisions every position is a linear function of the width. A decision changes
  where `wrap` moves a child to the next line, a `min`/`max` clamps, a `grow` stops, a `fit` switches
  width class, or a size crosses the tap-target minimum.
- The solver finds those **inflection widths**, checks each one and each interval between them.
  Inside an interval, overlap and clipping are linear inequalities, so checking the interval's two ends
  proves the whole interval. That is exact, and costs a few layout passes per inflection instead of
  1,120 full passes for 320..1440.
- The same is done for each checked font scale.

### 5.3 Run-time text and lists

- Text bound to run-time state must declare an overflow policy (`clip`, `wrap`, `ellipsis`, `scroll`)
  **and** a worst-case bound: `max 40 chars`, or `max 3 lines` with `wrap`.
- The solver lays out the worst case: the bound's character count in the widest glyph of the font.
- Lists of run-time length must be inside `scroll`, or declare `max N items`.
- Static literals need neither; their size is known.

### 5.4 Two kinds of dirty: paint and layout

- **Paint-only** changes: a mode switch, a state transition (pressed, focused), a color or icon swap.
  Sizes do not change, so only the bound elements' rectangles are repainted.
- **Layout** changes: text content, list length, a layout field (`width`, `gap`), an axis whose values
  change size. These trigger a relayout bounded by the **nearest fixed-size ancestor**, then a repaint
  of that area.
- The compiler marks each state field with which kind it can cause, from the styles and layout that
  read it, so the renderer keeps two separate dirty flags. This fits the current Android renderer,
  which already locks and redraws only a dirty area.

### 5.5 Diagnostics built for AI

Every check failure is printed in plain text **and** as one machine-readable line (JSON) with
everything needed to fix it in one step. Examples:

```
app.axc:22: overlap: Button "Run" (22:7) and Button "Reset" (23:7) overlap by 6u at width 412u, font scale 1.5
  fix: give row at 21:5 overflow: wrap, or reduce gap
app.axc:30: contrast 2.9:1 < 4.5:1: button(tone: ghost, size: m) state disabled mode dark
  ink color.accent (faded) on fill color.surface
```

## 6. Tools for keeping track

Perry's concern: AI loses track of global classes. The answer is that nothing is hidden and
everything can be printed as plain text, with no editor or IDE.

- `axc --theme perry.theme` prints the full index: every token with its value per mode, every style
  with its axes, states and defaults. Like `--interface` for modules, it fits on paper.
- `axc --explain-style app.axc:14` prints the final, flattened style of the element on line 14,
  for every mode and state, with where each field came from.
- `axc --uses perry.theme.button` lists every use of a style, with file, line and axis values.
- `axc --theme-report` lists unused tokens and styles.

## 7. How it fits what exists

- **Renderer.** Today AXIOM draws a 160×128 frame on its own thread with a built-in bitmap font
  (`ui/platforms/android-native/lab.axc`). The style system is compile-time: it turns elements and
  styles into rectangles, glyph runs and colors, which the existing draw code already handles.
  At first `font` has only the built-in bitmap font, and `text` tokens are limited to its sizes.
- **Hit testing.** `lab_hit` today hard-codes rectangles. The layout pass produces the same
  rectangles, so hit testing comes from layout instead of being written by hand.
- **Snapshot contract.** `ui/SPEC.md` (ids, text/button/input/row/column/scroll) maps onto the
  element kinds here. Ids become the list `key`.
- **Web target.** On a future Wasm target the same layout pass draws to a canvas, or emits DOM with
  inline final values and no stylesheet. Styles never become CSS classes.
- **Modules v2.** A theme is a normal module: pinned header line, effect rules unchanged.

## 8. Test app plan

One screen per group:

1. Text in every text token, with wrap and ellipsis.
2. Buttons: every tone × size × state, in every mode.
3. Inputs: text field, checkbox, switch, slider, with focus and invalid state.
4. Layout: row, column, grid, stack, scroll, `fit` switching at width classes.
5. Overlay: menu, dialog, toast, stacked.
6. A live mode switch (light, dark, contrast) and a font scale switch.
7. A frame-time readout, as the lab has today, showing paint-only changes redraw only what changed.

Each compiler check gets one failing example in the tests, with its exact message.

## 9. Open questions for Perry

1. **Defaults.** Keep a default style per element kind (`Button("Run")`), or require a style on
   every element?
2. **Accessibility on Android.** TalkBack reads Android's own view tree. With NativeActivity and no
   app Java, AXIOM has no direct way to give TalkBack its elements. Accept this for now, allow a tiny
   separate accessibility bridge, or look for an AXIOM-only route? The compile-time checks apply anyway.
3. **Text shaping.** Real fonts (kerning, non-Latin scripts, emoji) are a big job. Bitmap font for the
   test app, or start a font rasteriser in AXIOM now?
4. **Ranges.** Default width 320u to 1440u, font scale up to 2.0. Different numbers?
5. **Syntax.** The indented theme syntax is new. It could instead be ordinary AXIOM records and
   functions: no parser work, but it reads less clearly.
