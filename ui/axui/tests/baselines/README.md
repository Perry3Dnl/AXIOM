# AXUI checked-tree fixtures and HTML baselines

Pinned inputs for the static HTML output target (`ui/axui/html_target.py`, port item W-0347/W-0456).
Exported from the base Python stack at AXIOM commit `3f24a11bbff65ecb875e8371aa31148f967e9533`
(base tree `f00e88d`), theme `axiom.theme#bdb702cbe140a3c8`. Export uses inline `python3` heredocs
only; no `.py` file is committed here.

## Retained five baseline files (from C-1181)

- `demo.html` — 6961 bytes, sha256 `fb0210f634e8dba0795850cb8a8e53725cd4e5981bfc7c87855faec3bf1f8091`
- `escaped_text.html` — 622 bytes, sha256 `49f9bc6c3a24aad76128bfd9f8913f527501085b5cf9bea2f59085c5fa8388e3`
- `rejections.txt` — the five pinned rejection messages, one per line
- `SHA256SUMS.txt` — sha256sum list for `demo.html`, `escaped_text.html`, `rejections.txt`
  (`cd ui/axui/tests/baselines && sha256sum -c SHA256SUMS.txt`)
- `README.md` — this grammar

The two HTML hashes above are byte-identical to the retained C-1181 baselines: re-rendering
`ui/apps/web/demo.axu` and the `escaped_text` app below through the base Python stack produces the
exact same bytes. `rejections.txt` holds the exact `UIError` file, line and message from the Python
target for five fixture apps whose stable logical path is
`ui/axui/tests/baselines/apps/<name>.axu` (the exporter writes those source files at that path,
runs the Python stack with that relative path, then removes them; the sources are listed below).

## Checked-tree fixtures

One line-oriented tree per app, plus one rejection tree per rejected app:

- `demo.tree` — app `axiom.web_demo`, source `ui/apps/web/demo.axu` (accepted)
- `escaped_text.tree` — app `t.app`, source `escaped_text.axu` (accepted)
- `reject-state-motion.tree` — `state` is non-empty; rejected at app level
- `reject-kind.tree` — `row` is not a supported HTML kind
- `reject-overflow.tree` — `column` with `overflow: wrap`
- `reject-props.tree` — `column` with `cols: 2`
- `reject-text.tree` — `Text` whose text is not literal (`F{fps}`)

Rejected fixtures contain the checked tree and a final `reject` line. Pinned messages in
`rejections.txt` are exactly `<app path>:<line>: <message>` for that `reject` line:

```
ui/axui/tests/baselines/apps/reject-state-motion.axu:1: HTML static target does not support state or motion
ui/axui/tests/baselines/apps/reject-kind.axu:6: HTML static target does not support row
ui/axui/tests/baselines/apps/reject-overflow.axu:6: HTML static target does not support this overflow rule
ui/axui/tests/baselines/apps/reject-props.axu:6: HTML static target does not support these layout properties
ui/axui/tests/baselines/apps/reject-text.axu:6: HTML static target requires literal text
```

## Fixture grammar

Every record is one line. Fields are separated by one space; the only variable-length field is
literal text and it is last and length-prefixed. Numbers are whole UI units (exact Fraction with
denominator 1); if a checked value were not whole the exact rational would be written `num/den`.

1. `axui-checked-tree 1` — format version.
2. `app <name> <path>` — `app.name` and `app.path`. Paths are repo-relative for sources in the
   repository; synthetic test apps use the logical path
   `ui/axui/tests/baselines/apps/<name>.axu`. The path is used verbatim as the file part of a
   rejection message.
3. `theme <pin>` — the app's pinned theme identity (first 16 hex digits of `app.theme.ident`,
   e.g. `axiom.theme#bdb702cbe140a3c8`).
4. `state <yes|no>`, `reduced <yes|no>` — whether `app.state` is non-empty and whether
   `app.reduced` is set. Either `yes` makes the HTML target reject at app level with
   `HTML static target does not support state or motion` at line 1.
5. `mode <name>` — one line per `app.theme.modes` entry, in order; the first is `modes[0]`.
6. `width <class> <mode> <lo> <hi>` — one line per width token class and theme mode. `lo` and `hi`
   are whole UI units; `-` means unbounded (`None`). The HTML target uses `modes[0]` and the `lo`/`hi`
   of the current fit class for its `@media (width >= lo px)` and `(width < hi+1 px)` queries.
7. `elem <id> <sname> combo=<k:v,...|-> axes=<static|dynamic>` — one line per checked element that
   has a style (`app.elems[id].sname` truthy). Nodes without an `elem` line have no style CSS
   (grid containers, `fit` cases, `with`). `combo` is `combos[0]` (sorted `axis:value`, `-` when
   empty). `axes=dynamic` means some `args` value is not a string; the target rejects such a styled
   node at its `line` with `HTML static target requires static style axes`.
8. `look <id> <mode> fill=<color> ink=<color> text=<u> corner=<round|u>` — the resolved look
   `theme.resolve(sname, combos[0], "rest", mode)` for element `<id>` in theme mode `<mode>`,
   emitted for every mode so `with mode X` subtrees resolve in their mode. `fill`/`ink` are `none`
   or `#rrggbb` (CSS `transparent` for `none`); `text` is the whole-UI-unit font size; `corner` is
   `round` (emitted as `9999px`) or whole UI units. The target consumes exactly these four fields
   (`background`, `color`, `font-size`, `border-radius`).
9. `node <id> <depth> <kind> line=<n> parent=<id|-> case=<cls|-> mode=<default|static:M|var:N> props=<...|-> text=<none|nonliteral|literal <len> <text>>`
   - Nodes are in pre-order (`id` increases in pre-order). `depth` is 0 at the root; `parent` is
     the parent node id (`-` for the root). For a `fit` case child, `parent` is the `fit` node id
     and `case` is that case's class (`regular`, `wide`, `_`), in `cases` order; otherwise `case=-`.
   - `kind` is the checked node kind (`with`, `column`, `grid`, `fit`, `Text`, `row`, `Button`, ...).
     The target supports only `column`, `grid`, `Text` (plus `with`/`fit` handling); any other kind
     rejects at `line` with `HTML static target does not support <kind>`.
   - `line` is the source line number used for node-level rejections.
   - `mode` is `default` (no mode), `static:M` (`with mode M`), or `var:N` (state-driven mode).
   - `props` lists only the layout properties the HTML target reads, in fixed order
     `cols,gap,inset,overflow`, comma separated, or `-`. `gap`/`inset` are whole UI units, `cols`
     an integer, `overflow` `scroll` or `wrap`. Allowed per kind: `column` {gap,inset,overflow},
     `grid` {gap,inset,cols}, `Text` {overflow}; other props reject at `line` with
     `HTML static target does not support these layout properties`. Allowed overflow values:
     `column` {none,scroll}, `grid` {none}, `Text` {none,wrap}; others reject at `line` with
     `HTML static target does not support this overflow rule`.
   - `text` is `none` for nodes without text; `nonliteral` if any checked fragment is not a string
     (the target rejects at `line` with `HTML static target requires literal text`); otherwise
     `literal <byte-length> <text>`, where `<text>` is the concatenation of the literal fragments
     as exact UTF-8 bytes on one source line, the rest of the line after one separating space, and
     `<byte-length>` is its exact byte count (authoritative, so trailing spaces are preserved). The
     target HTML-escapes this text (`&`, `<`, `>`) when it emits element content.
10. `reject line=<n> msg=<message>` — present only in rejection trees: the exact Python
    `UIError.line` and `UIError.msg` raised by `html_target.render`. Together with the `app` path it
    gives the pinned line `<path>:<n>: <message>` in `rejections.txt`. The `msg` field is the
    remainder of the line.

## Exact sources of the synthetic apps

All use the pinned theme line. `state` with no lines under it is written as the bare `state`
section (as `test_axui.app_src(..., state='')` does).

`escaped_text.axu`:

```
app t.app
theme => axiom.theme#bdb702cbe140a3c8
state
screen
  column theme.screen
    Text "A < B" overflow: wrap
```

`reject-state-motion.axu` (default state `n 0..9 = 0`):

```
app t.app
theme => axiom.theme#bdb702cbe140a3c8
state
  n 0..9 = 0
screen
  column theme.screen
    Button "UP" on: n = 0
```

`reject-kind.axu`, with the bare `state` section:

```
app t.app
theme => axiom.theme#bdb702cbe140a3c8
state
screen
  column theme.screen
    row theme.screen
      Text "A"
```

`reject-overflow.axu` (bare `state`): same shape with
`column theme.screen overflow: wrap` holding `Text "A"`.

`reject-props.axu` (bare `state`): same shape with `column theme.screen cols: 2` holding `Text "A"`.

`reject-text.axu` (bare `state`): `column theme.screen` holding `Text "F{fps}"`.

## Regeneration

Run from the repository root with an inline `python3` heredoc (never commit the script): prepend
`ui/axui` and `ui/axui/tests` to `sys.path`, import `screen`, `check`, `layout`, `html_target` and
`test_axui`, compile the app, call `layout.number(app)` for the checked nodes/elements, and emit the
records above from `app.name`, `app.path`, `app.theme.ident[:16]`, `bool(app.state)`,
`bool(app.reduced)`, `app.theme.modes`, `app.theme.tokens["width"]`, `app.elems`,
`app.theme.resolve(...)`, the pre-order walk (`n.kind`, `n.line.no`, `n.id`, `n.mode`, `n.props`,
`n.text`, `n.children`, `n.cases`) and `html_target.render(app)` (bytes for the `.html` files,
caught `UIError` for the `reject` line and `rejections.txt`). Write `SHA256SUMS.txt` last from the
three retained files, then delete the temporary `ui/axui/tests/baselines/apps` directory.
