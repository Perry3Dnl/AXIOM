# Writing AXIOM: a guide for AI models

Start with [the idea behind the language](ai/IDEA.md) and [the syntax on one page](ai/SHEET.md), and look
things up with `axcheck --look WORD` (tool `axiom_look`); [ai/FEATURES.md](ai/FEATURES.md) lists everything
that is built in. This guide is the longer text for who needs more.

Read this once before writing larger AXIOM (EXONOMS) code. It is short on purpose. Every rule here was
checked against the current compiler, and every example in [ai/examples](ai/examples) is compiled
to native code and run by the tool server's own check (`tools/mcp/build/axiom-mcp ROOT --self-check`,
an AXIOM program). The full reference is the
[language manual](AXIOM_Language_Manual_v0_5.md); the design rules for authors are in
[How to Use AXIOM](How_to_Use_AXIOM_v0_1.txt) and [function contracts](FUNCTION_CONTRACTS.md).

## 1. How to work

1. Write the program (`.axc` text; every program has a `main`).
2. Check it: tool `axiom_check`, or `axcheck --explain prog.axc`. With `--explain` a refusal is followed
   by how the thing is written in EXONOMS, for who knows other languages better.
3. Read the error. It names line:column, what was needed, what was known and often a value that
   breaks it. Fix exactly that, then check again.
4. Run it: tool `axiom_run`. Programs run as native machine code only. If a feature has no native
   realization yet, the run says so: rewrite with features from section 9, do not look for an
   interpreter.
5. Unsure what is allowed at some spot? Tool `axiom_context` (or `axcheck --at=LINE:COL prog.axc`)
   lists names in scope, their domains, the facts known there and what can be called.
6. Test it with AXIOM: a test is a program that names `axiom.test` and reports checks
   (`t.report("suite", [t.eq_int("name", got, want), ...])`). Tool `axiom_test` (or
   `tools/test/build/axiom-test`) compiles and runs tests natively ([TESTING.md](TESTING.md)) and
   lists each failed check with what it got and expected. Correct the program until they pass.
   Then see how good the test is: `axiom-test --score TEST` lists the mistakes in the code it would not notice.

The tool server is [tools/mcp](../tools/mcp/README.md). Without it, the same commands work in a shell.

## 2. What AXIOM is not

- No `if`, `for`, `while`, `let`, `return`, classes, exceptions or mutation. Decisions are matches,
  repetition is `fold`/`until`/`scan`/comprehensions, failures are values in the type.
- No floating point. `/` gives an exact rational; there are no decimal literals (write `7/2`).
- No implicit conversions. `true` is not `1`; a number is not text (`enc(Dec, n)`).
- Comments start with `#` (not `//`).
- Do not translate another language line by line. State the result; let the checker prove it.

## 3. Program shape

```text
# header lines (module aliases) come first, then definitions, in any order
stats => axiom.stats#45fc4585c10e206f

Point = {x:I, y:I}                              # a type alias
dist2(a:Point, b:Point) : I = (dx = a.x - b.x; dy = a.y - b.y; dx * dx + dy * dy)
main = >Out enc(Dec, dist2({x: 0, y: 0}, {x: 3, y: 4})) ++ " " ++ enc(Dec, stats.mean_of([1, 2])) ++ "\n"
```

(This is [ai/examples/00_shape.axc](ai/examples/00_shape.axc). `: N` would be refused: `dx * dx` of an I is I.)

| Form | Meaning |
|---|---|
| `f(a:T, b:U) = body` | definition; result, failures and effects are inferred |
| `f(a:T) : R = body` | declared result, checked (the inferred result must lie within R) |
| `x = e; rest` | binding: names a value for `rest` (not an assignment) |
| `( a; b; e )` | block: steps in order, value of the last |
| `need p !F; rest` | fail with `!F` unless p; after it, p is a known fact |
| `e ? pat -> r \| pat -> r` | match, top-down, must cover every value (`->` or `→`) |
| `x -> e`, `(s, x) -> e`, `() -> e` | function values, passed to `fold`, `until`, `sort`, … |
| `main = (>Out "a"; >Out "b")` | effects happen in the written order |

Match patterns: a literal (`0`, `true`, `"yes"`), a variable (`m`, binds the value), `_`, a failure
`!F`, any failure `!_`. Nested matches need parentheses: `a ? 0 -> "z" | _ -> (b ? true -> "x" | false -> "y")`.

Binding strength, strongest first: `.f [i]` · unary `-` · `* / // %` · `+ - ++` · `..` `by` ·
comparisons · `not` · `and` · `or` · `?` · `->` · `;`.

## 4. Values

| Domain | Meaning | Examples |
|---|---|---|
| `U8 ⊂ N ⊂ I ⊂ Q` | bytes, naturals, integers, exact rationals; unbounded by meaning | `7`, `-7`, `3/2` |
| `B` | Boolean | `true`, `false`, `a < b and not c` |
| `Ch`, `Text` | a character `'a'`, text `"ab"` (escapes `\n \t \" \\`) | `"x" ++ "y"` |
| `Seq[T]` | list | `[1, 2]`, `1..10`, `0..20 by 5`, `[] : Seq[I]` |
| `{a:T, b:U}` | record | `{x: 1, y: 2}`, `p.x` |

- Arithmetic never wraps. `N + N : N`, `N - N : I`, `I * I : I`, `/ : Q` (fails `!Div0`).
- `//` and `%` are Euclidean: `-7 // 2 = -4`, `-7 % 2 = 1` (the remainder is never negative).
- Domains are proven, not guessed: `n - 1` is `I` even if n is N, unless a fact (`need n >= 1`,
  a match arm after `0`) proves it is N. Products of I stay I (no non-linear facts).
- `e as N` narrows at run time (fails `!Range`); `e : N` is a compile-time assertion only.
- Indexes and counts must be N: `xs[i]` needs `i : N` and fails `!Oob` when `i >= len(xs)`.
- Text: `++` joins, `len(t)` counts characters, `t == u` compares, `enc(Dec, n)` writes a number,
  `dec(Dec, t)` reads one (fails `!Parse`), `enc(BoolText, b)` writes a Boolean.
- Bytes: `enc(Utf8, t)` turns Text into Bytes (`Seq[U8]`); `dec(Utf8, bs)` turns Bytes into Text
  (fails `!Parse` on invalid UTF-8). A literal list is `Seq[N]`, so narrow it first:
  `dec(Utf8, [(v as U8) | v <- bs])`. `tb`, `u8s` and `txt` are local helpers of
  `tools/mcp/axiom_mcp.axc` (`tb(t) = enc(Utf8, t)`, `txt(bs) = dec(Utf8, u8s(bs))`), not checker
  capabilities; calling `txt`, `tb` or `chcode` gives `unknown capability`, and `chcode` is not
  defined anywhere in the repository.

## 5. Lists and loops

| Capability | Use |
|---|---|
| `[e \| x <- xs, cond, y <- ys]` | comprehension: generators and conditions left to right |
| `sum(xs)`, `len(xs)`, `even(n)` | built in; do not rebuild them (the checker warns) |
| `fold(s0, xs, (s, x) -> s')` | one pass over a list |
| `until(stop, step, s0, max)` | repeat `step` until `stop(s)`; `!Bound` after `max` steps |
| `scan(s0, xs, f)` | every state of a fold (prefix sums, tables), linear |
| `grow(stop, f, xs0, max)` | build a list where entry i reads earlier entries (dynamic programming) |
| `scatter`, `amend`, `settle` | in-place tables, union-find, priority queues (manual §11b) |
| `sort(key, xs)` | stable sort by key |
| `powmod(b, e, m)`, `isqrt(n)` | exact modular power and integer square root (any size); `a..b by k` steps a range |
| `split(t, c)`, `join(ts, sep)` | text pieces |

Growing a list inside a `fold` state copies it each step; use `scan`/`grow`/`scatter` instead.

Rebuilding a per-coin row with `fold` over the coins does the same quadratic work: as a challenge oracle for n=2000 in Euler 78 it timed out and was SIGKILLed under `axiom-test`, while building each row with `grow` (`challenges/euler-78/verify_test.axc`) completes in about 4 s under `axiom-test --timeout=60`.
Loop state with several values is a record: `{n: …, k: …}`.

## 6. Failures and effects

- Built-in failures: `!Div0 !Oob !Parse !Range !Empty !Bound !Deny !Io !Budget`. Name your own:
  `need amount <= balance !Overdraft`.
- A failure travels up through every caller until a match handles it:
  `withdraw(10, 30) ? !Overdraft -> 0 | v -> v`. Failure arms only catch failures of the subject.
- Unhandled in `main`, a failure ends the program (exit code 1). Output written before stays.
- Effects are part of a function's type and propagate to callers:
  `>Out t` (write, `!Io`), `@In.line` (`!Empty !Parse`), `@File[path]` (`!Io !Deny !Parse`),
  `>File[path] t` (atomic replace), `@Dir[path]`, `@Rnd[n]` (random bytes), network via
  `dhmp_request` (`@Net`, only to allowed hosts). Never hide an effect.
- Other programs: `run_process(path, args, input)` gives `{exit, out, err}` (`@Proc`), and
  `program_args()` gives the command-line arguments (`@Env`). Both are native only ([PROCESSES.md](PROCESSES.md)).

## 7. Recursion

Every recursive call must make the same N parameter smaller, and the checker must see it:

```text
fact(n:N) : N = n ? 0 -> 1 | m -> m * fact(m - 1)      # after the 0 arm, m >= 1
gcd(a:N, b:N) : N = b ? 0 -> a | m -> gcd(m, a % m)     # a % m < m is a fact
```

In mutual recursion the measure is the same parameter position in every function of the cycle.
When there is no such measure, use `until` with a step limit.

## 8. Modules, pins and contracts

- A module has a full name (`axiom.stats` is `compiler/modules/axiom/stats.axc`). List them with
  `axc.py --modules` (tool `axiom_modules`).
- Use one with a header line at the top of the file, pinned by its hash:
  `stats => axiom.stats#45fc4585c10e206f`, then call `stats.mean_of(xs)`. Get the exact line with
  `axcheck --interface axiom.stats` (tool `axiom_interface`); when a pin or effect is wrong, the
  compiler prints the correct header. Never invent a hash.
- `export` makes a definition public. Exports declare every parameter, the result, all failures and
  all effects (none listed means none allowed):
  `export greet(n:Text) : Unit !Io >Out = >Out "hi " ++ n ++ "\n"`.
- Leading `need`s on parameters are preconditions: a caller that proves them does not get the failure.

## 9. What runs natively today

Native code is the only way programs run. Two native compilers are tried, in this order:
`bytecode_native` (Python bootstrap, ARM64) and `axs` (written in AXIOM). They cover different
subsets of the language, and the shared checker `axcheck` accepts programs that neither compiler
lowers. The rows below say which compiler runs what; `unverified` means the combination has not
been measured. Measured by W-0232 with `axcheck`, `axs1` and `bytecode_native` on this commit.

| Capability | `axs` | legacy `bytecode_native` |
|---|---|---|
| integers that fit 64 bits, `len`, `++`, `==` of Text, `enc`/`dec(Dec)`, `enc(BoolText)` | works | works |
| values beyond 64 bits | works on Linux ARM64 (exact big integers): [big_integers_test.axc](../compiler/tests/native/big_integers_test.axc); WebAssembly stops with exit 3 | stops with exit 3 and a message |
| rationals that fit 64 bits | refused: `not compiled yet` | works |
| functions, recursion, match, `need`, modules (`@In.line`, `>Out`, imports) | works: [structured_test.axc](../compiler/tests/axiom/structured_test.axc) | module imports and calls refused: `calls interpreted function`; `@In.line` and `>Out` alone work |
| failure arms (`x ? !Neg -> ...`) | works on Linux ARM64: [failure_arms_test.axc](../compiler/tests/native/failure_arms_test.axc); refused for WebAssembly | works |
| lists of numbers, records, comprehensions, `fold`, `until`, `scan`, `grow` | works: [native_axs_test.axc](../compiler/tests/axiom/native_axs_test.axc) | works (W-0232 probe; no committed test linked) |
| Text indexing, `slice`, `fold` over Text, UTF-8 `len` | works: [native_axs_test.axc](../compiler/tests/axiom/native_axs_test.axc) | refused: `uses SLICE`, `indexing Text` |
| Ch literals in source (`','`, `'b'`) | works: [char_test.axc](../compiler/tests/axiom/char_test.axc) | accepted (W-0232 probe) |
| `split`, `join` | works: [split_test.axc](../compiler/tests/axiom/split_test.axc), [join_test.axc](../compiler/tests/axiom/join_test.axc) | refused: not native (`calls interpreted function` / Text index) |
| `sort` | works (stable, key function inline) | refused: `uses SORT` |
| `@File`, `>File` | works (W-0232 probe) | refused: `uses FWRITE` |
| function values passed to your own definitions (`twice(y -> y + k, 1)`, `twice(inc, 1)`) | works on Linux ARM64: [function_values_test.axc](../compiler/tests/native/function_values_test.axc); refused for WebAssembly | unverified |
| `budget`, `enc(Json, …)`, lists of text | unverified | unverified |

### Network, relay and environment built-ins (not native in `axs`)

`axs` does not lower these built-ins yet. `axcheck` accepts checked programs that call them, so a
program can pass the checker and still fail its `axs1` build (measured on this commit: each bare
name is refused as `unknown definition`, and the common failure-arm form
`mbox_send(...) ? s -> … | !Pending -> …` is refused earlier by the parser as
`expected a pattern`, like every failure arm in the table above):

| Built-in | Effect | `axs1` | How tests run it today |
|---|---|---|---|
| `dhmp_open`, `dhmp_close`, `dhmp_answer`, `dhmp_connect`, `dhmp_recv`, `dhmp_request`, `dhmp_send`, `dhmp_serve` | `@Net` | not native: `unknown definition` | legacy `.axiom` under `axiom_adapter/axiom-host` (`test_dhmp_programs.py`, `test_dhmp_request.py`, `test_dhmp_protect.py`, `test_internet.py`, `test_dhmp_native.py`) |
| `http` | `@Net` | not native: `unknown definition` | `axiom_adapter/axiom-host` (`test_internet.py`, `test_dhmp_request.py`, `test_dhmp_protect.py`) |
| `net_send`, `net_recv` | `@Net` | not native: `unknown definition` | `axiom_adapter/axiom-host` with `AXIOM_LOOPBACK=1` (`test_network.py`) |
| `offers` | `@Env` | not native: `unknown definition` | `axiom_adapter/axiom-host` (`test_offers.py`, `test_internet.py`, `test_file_read.py`) |
| `mbox_open`, `mbox_send`, `mbox_recv` | `@Relay` | not native: `unknown definition` | `axiom_adapter/axiom-host` (`test_remote_compute.py`, `test_relay_programs.py`) |

The test files named above are in `compiler/tests/`. Until one of these calls gets a native
realization, an `axs`-compiled AXIOM test drives the host through `run_process` (which `axs` does
lower) on a `.axiom` program built by the legacy compiler `compiler/axc.py`:

```text
make -C axiom_adapter axiom-host
python3 compiler/axc.py prog.axc -o prog.axiom
```

```text
main =
  r = run_process("axiom_adapter/axiom-host", ["prog.axiom"], "");
  >Out "exit=" ++ enc(Dec, r.exit) ++ " out=" ++ r.out ++ " err=[" ++ r.err ++ "]\n"
```

`run_process` takes the host path, its argument list and the standard input text, and answers
`{err:[Ch], exit:I, out:[Ch]}`. Compile the driver with
`printf 'drive.axc\nOUT\n' | tools/test/build/axs1`, `chmod +x OUT`, then `qemu-aarch64 OUT`.
Measured on this commit: a probe program printing `offers("Out")` and `offers("Net")` ran under the
host as `Out=true Net=false`, and the `axs1` driver printed `host exit=0 out=Out=true Net=false`.

To check an `axs` row, run its test:
`tools/test/build/axiom-test compiler/tests/axiom/native_axs_test.axc`.

## 10. Common errors and their fixes

| Checker says | Fix |
|---|---|
| `recursion through f has no strictly decreasing N measure` | shrink one N parameter on every call (match `n ? 0 -> … \| m -> f(m - 1)`), or use `until` |
| `>Out expects Text or Bytes, got N` | `>Out enc(Dec, n) ++ "\n"` |
| `'+' expects numbers, got Text and Text` | join text with `++` |
| `'++' joins sequences, got Text and N` | convert the number: `enc(Dec, n)` |
| `index is I and not proven >= 0` | make the index N: declare it N, `need i >= 0 !Range`, or `i as N` |
| `match does not cover all values of B` | add the missing arm or a final `\| _ -> …` |
| `f: result is I, which is not within the declared N` | `n * n` of an I is I: declare the parameter N, or widen the result |
| `expected '=', found 'in'` (or `then`) | no `for`/`if`/`let`: use a match, comprehension, `fold` or `until` |
| `unknown name 'comment'` | comments start with `#` |
| `'sum' defined twice` | do not redefine a built-in or prelude name (`sum`, `mean`, `split`, `join`) |
| `'f' names a capability` | a local name may not equal a definition name: rename the local |
| `enc(Dec, …) does not accept B` | `enc(BoolText, b)` |
| `unknown capability 'txt'` (or `'tb'`, `'chcode'`) | bytes to text: `dec(Utf8, [(v as U8) \| v <- bs])` (section 4); `txt`/`tb` are local helpers of `axiom_mcp.axc`, `chcode` is not defined |
| `unexpected character "'"` | text uses double quotes; `'a'` is one character |
| `expected ')', found '.'` | no decimals: `7/2` |
| warning `rebuilds the indexed capability even(n)` | write `even(n)` / `not even(n)` |
| `the header does not match the modules it names` | replace the header with the lines the compiler prints |
| `unknown effect @Out` | output is the effect `>Out`; reads are `@In`, `@File`, `@Rnd` |
| `no 'main' definition` | every program needs `main = …` |
| run: `main: not native (uses SORT)` | the feature has no native realization yet (section 9) |
| run exit 3 | a value went beyond 64 bits or the stack/memory filled up |

## 11. Examples

Each file in [ai/examples](ai/examples) ends with its expected output (`#> line`), input
(`#< line`) and exit code (`#exit N`, default 0).

| File | Shows |
|---|---|
| 00_shape | header, alias, definitions, main |
| 01_hello | output |
| 02_exact_numbers | rationals, Euclidean `//` and `%` |
| 03_functions | definitions, declared results, bindings |
| 04_match | matches, nested matches |
| 05_failures | `need`, named failures, failure arms |
| 06_unhandled_failure | exit 1 when a failure reaches main |
| 07_recursion | measured recursion (factorial, gcd) |
| 08_lists | ranges, comprehensions, `sum`, `even` |
| 09_fold_until | `fold`, `until` with a record state |
| 10_records | record types and fields |
| 11_input | `@In.line`, `dec`, one answer per failure |
| 12_module | a pinned module header |
| 13_export | an exported contract |
| 14_files | `>File` and `@File` |
| 15_bytes_text | `enc`/`dec(Utf8, …)`, narrowing to U8, MCP local helpers |
