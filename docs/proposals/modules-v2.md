# Modules v2: full names, pinned headers

Status: **implemented** (compiler only; engine format unchanged). Proposed by Perry, shaped with Claude, 2026-12-02.
Open for comment on PR #15. Supersedes the `use "path"` form of manual §14, which keeps working.

This document is written for AI models that read and write AXIOM, and for people reviewing them.
Each rule is stated once, exactly. Examples with `axiom.text`/`axiom.stats` are real and compile with `compiler/axc.py`; `acme.*` is a made-up namespace used for illustration (the tests build one).

## 1. The idea in five lines

1. Every module has one **full name**, such as `axiom.stats`, that is the same everywhere.
2. A file names the modules it uses in a **header** at the top: `stats => axiom.stats#45fc4585c10e206f`.
3. The `#…` **pin** is required. It is the start of the module's identity hash, so if the module changes, the file stops compiling until someone looks and re-pins.
4. The **body** reaches outside code only as `alias.member` (`stats.mean_of(xs)`). The header is therefore the file's complete list of dependencies.
5. The **compiler supplies the pins and the effects**: a missing or wrong pin is an error that prints the exact line to copy. Nobody has to compute a hash by hand.

Why it is built this way:

- **Reading.** An AI or a reviewer reads the first lines of a file and knows everything outside it that the file touches, and which effects (`@Net`, `>Out`, …) come in through each line.
- **Safety.** A module cannot be swapped for another one with the same name: the pin no longer matches. Visibility is not the safety mechanism. Every module is reachable, and the effect rules still decide what code may do: a function without `@Net` in its signature cannot call one that has it.
- **No guessing.** A name that does not exist is a hard error that lists the closest real names, so a plausible-sounding invented name is caught immediately.
- **Plain text only.** Nothing depends on an editor or IDE. The code, the header and the module index (`--interface`) are plain text that can be printed, written on paper, scanned and compiled.
- **Only what is used.** Naming a module loads that one file (and the modules it names). Only the definitions actually called end up in the program.

## 2. Full names and files

A full name is two or more **parts** joined by dots. Each part is lowercase letters, digits and `_`, starting with a letter (`[a-z][a-z0-9_]*`). Lowercase only, so names mean the same file on every file system.

`a.b.c` is the file `a/b/c.axc` under a **module root**. The compiler searches these roots, in order:

1. each `--path=DIR` given to `axc.py` (in the order given),
2. each directory in the environment variable `AXIOM_PATH` (separated by `:` on Linux/macOS, `;` on Windows),
3. the bundled root `compiler/modules/`.

A full name must be found in **exactly one** root. If two roots both have `acme/math.axc`, that is an error naming both files, never a silent choice.

The first part is the **namespace** (`axiom`, `perry`, `acme`). Bundled today:

| Full name | File | What it is |
|---|---|---|
| `axiom.text` | `compiler/modules/axiom/text.axc` | `words`, `repeat`, `pad_left`, `lines` |
| `axiom.stats` | `compiler/modules/axiom/stats.axc` | `parse_numbers`, `summarize`, `mean_of`, type `Summary` |
| `perry.ginor` | `compiler/modules/perry/ginor.axc` | Ginor syllable numerals |

A module file is an ordinary AXIOM file: `export` marks what other files may use, and every export has a complete signature (manual §14 rules unchanged). A module may have its own header.

## 3. The header

```text
# report.axc
stats => axiom.stats#45fc4585c10e206f
text  => axiom.text#947c1553f9400ebd
net   => acme.net#0d9e5c11a7b2f430 @Net

main = …
```

One **header line** is:

```text
alias => full.name#pin effects
```

| Part | Rule |
|---|---|
| `alias` | lowercase name (`[a-z][a-z0-9_]*`). The short name the body uses. Not a built-in (`sum`, `len`, …), not a definition of this file, not used twice. |
| `=>` | written exactly so, `=` directly followed by `>`. |
| `full.name` | the module's full name (§2). Each module at most once per header. |
| `#pin` | **required.** `#` directly after the name, no space, then 12 to 64 lowercase hex digits. Must be the start of the module's identity. The compiler prints 16. |
| `effects` | exactly the effects declared by the exports **this file uses** from that module, e.g. `@Net`, `@In`, `>Out`. Nothing when they have none. Any order; the compiler prints `@…` before `>…`, alphabetically. |

Placement: all header lines come **at the top of the file, before the first definition**. Comments and blank lines may be mixed in. A `#` that touches a name (`x#cafe00`) reads as a pin; anywhere outside a header line that is an error, so a comment needs a space before `#`.

Every header line must be used. An unused line is an error, so the header never lists something the file does not touch.

## 4. The body

Outside code is written `alias.member`, always with exactly one dot:

```text
row(label:Text, v:I) = >Out text.pad_left(label, 8, ' ') ++ ": " ++ enc(Dec, v) ++ "\n"
report(s:stats.Summary) = row("count", s.count); row("total", s.total)
main = xs = stats.parse_numbers("3 1 4"); >Out enc(Dec, stats.mean_of(xs))
```

- `alias.f(…)` calls an exported definition; `alias.f` alone is the function as a value.
- `alias.T` is an exported type alias, usable wherever a type is (`p:stats.Summary`, `e : stats.Summary`).
- Full names never appear in a body. `axiom.stats.mean_of(xs)` is an error that says which header line to add.
- An exported name is never used bare. `mean_of(xs)` with a header for `axiom.stats` is an error: write `stats.mean_of(xs)`.
- No local name may equal an alias (parameter, binding, lambda parameter, generator or match variable). `f(stats:N) = …` is an error when `stats` is an alias, so `stats.x` always means one thing.
- Record fields still use a dot (`s.count`). There is no conflict: a dot after an alias is a qualified name; a dot after anything else is a field.

## 5. Identity and pins

A module's **identity** is SHA-256 over its tokens (comments and layout removed), as in manual §14, with one change for headers: in each header line, the full name and pin are replaced by the **identity of the named module**. So:

- Reformatting a module or editing its comments does not change its identity.
- Changing any token of a module changes its identity, and therefore breaks every pin on it.
- A module's identity includes the identities of the modules it names, so a pin covers **everything below it**. If `axiom.text` changes, `axiom.stats` (which names it) has a new identity too, and a file pinned to `axiom.stats` stops compiling. That is deliberate: nothing under a pinned module can change unseen.
- Where a module is stored does not matter. The same file in two roots has the same identity, but the same full name in two roots is still an error (§2).

Pin length: 12 to 64 hex digits, matched as a prefix. The compiler prints 16 (64 bits), which is plenty against accidental change. Write all 64 when you need full SHA-256 strength against a deliberate forgery.

**Re-pinning is a review step, not a formality.** When a pin breaks, the error says the module is "not the module that was pinned". Look at what changed in that module, then copy the new line.

## 6. Error messages (exact texts)

All errors stop compilation (exit 1). They are written so that an AI can act on them without guessing: each says what is wrong and, where one exists, the exact text to write instead.

**Missing or wrong pin, wrong effects, unused line.** All problems in the header are reported together, followed by the complete corrected header:

```text
report.axc: line 4:1: the header does not match the modules it names:
  line 4: axiom.stats has no pin (a pin is required)
  line 5: axiom.text is not the module that was pinned: the pin is #000000000000, its identity is now #947c1553f9400ebd… (check what changed in axiom.text before updating the pin)
  line 6: the effects of acme.net must be exactly those of the exports this file uses: the exports used have @Net
  line 7: 'm => acme.math' is not used; remove the line
Replace the header with:
stats => axiom.stats#45fc4585c10e206f
text => axiom.text#947c1553f9400ebd
net => acme.net#0d9e5c11a7b2f430 @Net
```

(A pin that is still correct is kept as written.)

**Unknown module** (closest names, else the modules of that namespace, else the namespaces):

```text
p.axc: line 1:1: no module named axiom.stat (looked for axiom/stat.axc in: /…/compiler/modules). Did you mean: axiom.stats, axiom.text?
p.axc: line 1:1: no module named zzz.math (…). There is no namespace zzz; namespaces: acme, axiom, perry.
```

**Unknown or private export:**

```text
p.axc: line 2:22: axiom.stats has no export 'mena_of'. Did you mean: mean_of? Its exports: Summary, mean_of, parse_numbers, summarize
p.axc: line 2:12: 'lo' is private to axiom.stats; only exported names can be used from another module
```

**Wrong kind:** `acme.math.Pair is a type` / `acme.math.twice is a definition, not a type`.

**Missing alias** (an export used bare):

```text
p.axc: line 2:22: 'mean_of' is not defined in this file; it is exported by a header module, so write stats.mean_of
```

**Full name in a body:**

```text
p.axc: line 1:25: 'axiom.stats.mean_of(…)': only a header alias can be called with a dot, and 'axiom' is not one. Outside code is reached through a header line at the top of the file, e.g. 'stats => axiom.stats#…', then written as 'stats.mean_of(…)' (the compiler prints the exact line with its pin)
```

**Structure:** `header lines (alias => full.name#pin) go at the top of the file, before the first definition`; `alias 'm' is declared twice in the header`; `module acme.math is named twice in the header`; `in 'f': local name 'stats' hides the header alias 'stats' (for axiom.stats); choose another name`; `'#cafe00' touches the name before it, so it reads as a module pin; …`; `modules use each other in a cycle (a.axc -> b.axc -> a.axc)`; `module acme.math is found in more than one module root (…)`.

## 7. Reading what exists: `--interface` and `--modules`

Everything a writer needs is printable as plain text:

```text
$ python3 compiler/axc.py --modules                 # every module in the roots
perry.ginor  /…/compiler/modules/perry/ginor.axc
axiom.stats  /…/compiler/modules/axiom/stats.axc
axiom.text  /…/compiler/modules/axiom/text.axc

$ tools/test/build/axcheck --interface axiom         # a whole namespace (or one module: axiom.stats)
module identity 45fc4585c10e206fca7027427e85d6e9c8802d8628c4abe547a476bcc17a253d
  name axiom.stats
  header stats => axiom.stats#45fc4585c10e206f
  uses axiom.text  947c1553f9400ebd819b438abb95da01a3f5de8a2808562b790f7fa246e3c2c7
export parse_numbers(t:Text) : Seq[I] !Parse
export summarize(xs:Seq[I]) : {count:N, high:I, low:I, total:I} !Empty
    requires  need len(xs) > 0 !Empty
export mean_of(xs:Seq[I]) : Q !Empty
    requires  need len(xs) > 0 !Empty
export type Summary = {count:N, high:I, low:I, total:I}

module identity 947c…
  name axiom.text
  header text => axiom.text#947c1553f9400ebd
export words(t:Text) : Seq[Text]
…
```

The `header` line is ready to copy. When a module's exports have effects, it adds `(add the effects of the exports you use: @Net >Out)`. Each export line shows its own `!failures` and `@effects`, and `requires` lists the preconditions a caller can prove to avoid a failure. `--interface` and `--modules` take `--path=DIR` like a compile. `--interface file.axc` still works for a single file.

The workflow for an AI writing a program: list what exists (`--modules` or `--interface axiom`), write the header lines it needs, write the body with `alias.member`, compile, and copy the corrected header if the compiler prints one.

## 8. Migrating from `use "path"`

`use "path" (a, b as c)` keeps working unchanged (manual §14), including for a file that is also a v2 module. A file may mix both forms while it migrates. New code uses headers.

To migrate one `use` line:

1. Put the module under a module root at the path that matches its full name (e.g. `compiler/lib/stats.axc` became `compiler/modules/axiom/stats.axc`, full name `axiom.stats`).
2. Replace `use "lib/stats.axc" (parse_numbers, mean_of, Summary)` with a header line `stats => axiom.stats` (no pin yet).
3. In the body, write each imported name with the alias: `parse_numbers(…)` becomes `stats.parse_numbers(…)`, `Summary` becomes `stats.Summary`. Names imported with `as` go back to their exported name (`rep(…)` becomes `text.repeat(…)`).
4. Compile. Copy the header the compiler prints.

Done in this change: `compiler/lib/{text,stats,ginor}.axc` moved to `compiler/modules/{std/text,std/stats,perry/ginor}.axc` (renamed to `axiom.text` and `axiom.stats` on 2026-12-15, AGENTS.md built-in namespace rule); `axiom.stats`, `compiler/tests/modules/report.axc` and `compiler/examples/remote/protocol.axc` use headers. The remote example still reaches its project-local `pratt.axc` with `use`, which is the intended use of the old form until projects have their own roots.

## 9. Decisions and the reasons for them

| Decision | Reason |
|---|---|
| Pin required, not optional with a warning | A warning gets ignored, and an unpinned name is exactly the "switched-out module" risk. The compiler prints the pin, so requiring it costs one copy. |
| Pin per module, not per namespace (`perry => perry#hash`) | A namespace pin breaks every file whenever anything in the namespace changes, so files would be re-pinned for changes they never use. A module pin already covers everything that module uses (§5). |
| Header once per file, at the top; bodies only `alias.member` | The first lines of a file are its complete dependency list, for people and AIs alike. |
| Effects in the header, exactly | A reader sees `@Net` without reading the body. Exactness (no missing, no extra) keeps the header true as the body changes; the compiler prints the right set. |
| Unknown names are errors with closest matches | AIs invent plausible names; the fix should be in the error text. |
| Lowercase full names | Same file on case-sensitive and case-insensitive file systems. |
| Same full name in two roots is an error | A full name means one module; precedence rules would be a silent source of confusion. |
| `=>` is `=` immediately followed by `>` plus a dotted name | `main =>Out "x"` (a definition writing to Out) still parses as before; only `alias => a.b` is a header. |

## 10. Known limits (changeable)

- **V1** Roots are directories only. There is no fetching of a module by identity from elsewhere yet; the identity makes that possible later without changing source files.
- **V2** No re-export: a module's exports are only what it defines.
- **V3** No project root file. A project with its own modules passes `--path=DIR` or sets `AXIOM_PATH`.
- **V4** `--interface` on a whole namespace compiles each module to check it; for very large namespaces this is the slow path. A cached index can come later.
- **V5** Identity is still token-level (manual §14, M2): renaming a local variable changes it.

## 11. Evidence

`compiler/tests/test_modules_v2.py`: 53 checks (pins required and supplied, a changed module or a changed module below it breaks the pin, layout keeps identity, exact effects in both directions, every error above with its closest-name text, alias rules, two-roots and cycle errors, types in parameter and assertion positions, unused exports compile to the same bytes, `AXIOM_PATH`, `--interface` on a namespace, `--modules`, legacy `use` of a v2 module, and the bundled modules). `run_module_tests.py` 28/28 with the migrated example running on the engine. All other suites pass; every other program in the repository compiles to byte-identical engine programs.

## External artifact identity (initial build-time foundation)

Before definitions, a module may declare `artifact "native.bin" "<64 lowercase SHA-256 digits>"`. The path is relative to that module's directory, with portable slash-separated components. Absolute paths, traversal, symlinks, duplicate declarations and nonregular files are rejected. The loader verifies the file bytes before admitting the module. The declaration's tokens participate in the ordinary module identity, including transitive pins. Existing modules without artifacts retain their identities. `--interface` lists declared artifacts and full digests.

This is identity checking only, not a foreign call interface, publisher authentication, target selection or a sandbox. The build directory must be trusted and stable; a future linker must consume verified bytes or reverify its input and explicitly resolve native transitive dependencies. No runtime loading or execution is implied.

The shared loader provides a build-time `artifact_bytes(module, relative)` handoff. It rejects unresolved modules and undeclared names, rechecks the digest at consumption time, and returns the exact immutable bytes verified. Future native linkers must consume that snapshot rather than reopen the source path. This does not yet implement symbol resolution or foreign calling conventions. The source directory remains a trusted build input; this is not protection against a hostile concurrent filesystem.

## Native object inspection

The shared loader's build-time `native_symbol(module, relative, target, name)` resolves a defined global function from the verified bytes. The initial format profile is little-endian ELF64 relocatable objects for ARM64 and x86-64. It rejects wrong targets, malformed ranges, undefined or ambiguous symbols, non-function exports and non-executable or writable code sections. It reports whether the containing section has relocations. This is inspection, not linking: copying symbol bytes alone does not establish position independence, ABI compliance, external authority or mathematical correctness. No external function is callable through the language yet. COFF, Mach-O, shared objects and relocation application remain unsupported.

The restricted `native_text` build-time realization preserves the complete executable section, including assembler-resolved internal references, and applies same-section ELF RELA PC-relative relocations (x86-64 PC32/PLT32 and ARM64 CALL26/JUMP26). It rejects cross-section/external references, unsupported relocation forms, overlapping patches, invalid opcodes, alignment and displacement overflow. This produces a position-independent relocation result for the supported references, not proof that arbitrary foreign instructions are position independent or safe. No call lowering, executable mapping, ABI assurance, dependency graph linking or foreign authority is implied. Whole-section retention is deliberate for correctness; finer dead-code elimination requires a verified reference graph.

The regression suite also executes the relocated trusted x86-64 assembler fixture in a separate native test process with write-then-execute page protection. This tests the actual relocation result, not a production foreign-call interface. ARM64 relocation encoding is independently tested; native ARM64 foreign-function execution remains outstanding.
