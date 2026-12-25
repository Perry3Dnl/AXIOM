# AXIOM-C Language Manual v0.5 — consolidated

Binding update, 2026-12-08: [uniform function contracts](FUNCTION_CONTRACTS.md)
govern every backend and existing/new definitions. Local explicit failures/effects
are checked upper bounds; omitted local contracts are inferred. Duplicate
definition/lambda parameter names are rejected. Shared app state, rendering and
native clock calls carry the effects listed in that standard and the registry.
v0.5.15 change: `run_process` and `program_args` (§7, `docs/PROCESSES.md`), native only. v0.5.14 change: `>Out` and `>File[path]` also write Bytes as raw bytes (§7), used by the AXIOM-written compiler `core/native/self/axs.axc` to write executables. v0.5.13 change: `isqrt(n)`, the exact integer square root (§11b, provisional opcode 83). v0.5.12 change: `bitlen(n)`, the number of binary digits (§11b, provisional opcode 76). v0.5.11 change: `powmod(b, e, m)`, modular exponentiation (§11b, provisional opcode 75); a quotient by a constant `a // c` (c ≥ 2) is a linear fact, so `a // 2` is a decreasing recursion measure. v0.5.10 change: `amend(t0, s0, xs, f)`, a fold that owns a table (§11b, compiler-only, no opcode). v0.5.9 change: `settle(t0, q0, g, m)`, a priority-queue loop (§11b, compiler-only, no opcode). v0.5.8 change: `@File[path]` reads a whole file (§7, provisional opcode 73); `slice(xs, a, b)` (§11b, provisional opcode 74); prelude `split` is linear. v0.5.7 change: budgets `budget({steps, cells, ms}, () -> e)` with semantic failure `!Budget` (§5, §8a, §11b, §13 issue 1).
v0.5.6 change: modules — `use` / `export`, complete exported signatures, content-based module identity (§14); a definition's declared result domain `: T` is now checked (§3). v0.5.5 change: remainder bounds as facts (§11c). v0.5.4 change: match failure scope stated (§3), capability index rows for In/File/Json (§11b), counting without building (§11c). v0.5.3 change: `>File[path]` and `enc(Json, …)` (§6, §7), default D5. v0.5.2 change: blocks `( a; b )`, zero-parameter lambdas, function values passed to definitions (§3), `@In.secret` (§7). v0.5.1 change: input device `In` (§7). v0.5 change: the whole manual is executable (§11c); lambda bodies (§3); defaults D1–D4 (§11c). v0.4.4: engine execution model and measurements (§11a), issues 12–13 (§13). v0.4.3: engine IDs 5–6 and computed integers (§11a); corrections to U8 closure, fold step count, sample/shuffle failures, password entropy count; issues 10–11 (§13). v0.4.2: text escapes (§1); compiler axc for the engine subset (§11a). v0.4.1: entropy device `Rnd` (§1, §7), `sample`/`shuffle` (§11b), password example (§12), issue 9 (§13).
Status: EXECUTABLE PROTOTYPE on Linux (compiler `axc`, engine binary format 2) — not independently admitted. Windows build unverified. Engine status per §11.
Date: 2026-11-30. Supersedes manual drafts v0.1–v0.3. Companion to Specification v0.4, Constitution v0.2, CKS v0.1, Development Protocol v0.2.

Load this manual once. It defines meaning; programs state only task-specific relationships.
Behavior of any program in this manual is derivable by reading; no execution is required to establish meaning.

---

## 0. Meaning versus execution
- **Canonical order**: the order a strict left-to-right evaluator meets subexpressions (sequence elements in order). It defines outcomes only, never a schedule.
- **Data dependency** (partial order), **effect order** (total, canonical), **reported failure** (canonically first occurring semantic failure) are semantic. Any physical schedule giving the same outcome and effect sequence is legal.
- An effect occurs only if no semantic failure precedes it canonically.
- Cost note: when failures are possible, honoring canonical precedence may require speculative work, retained intermediates or synchronization. When F = {} statically, it imposes no constraint.
- Predictions are conditional: "outcome X, unless an environmental failure occurs" (§5).

## 1. Domains
- Numeric chain **U8 ⊂ N ⊂ I ⊂ Q** (0..255, naturals, integers, exact rationals; unbounded except U8). Inclusion is value-preserving: no semantic conversion. Physical re-encoding cost belongs to the realization.
- **B**, **Ch** (Unicode scalar, literal `'a'`), **Text = Seq[Ch]** (literal `"ab"`), **Bytes = Seq[U8]**, **Seq[T]**, records `{a:T, b:U}`, unions `A | B`, aliases `Name = Type`, `Rgb = {r:U8, g:U8, b:U8}`.
- Function domain `A -> B !F @E`: failures F and effects E are part of the type.
- Literals: `7 : N`, `-7 : I`, `[] : Seq[T]` for any T. No fractional literals (write `3/2`).
- Text literal escapes: `\n` newline, `\t` tab, `\"` quote, `\\` backslash; any other escape is a compile error. A raw line break inside quotes is also part of the text.
- Devices (§7): `Scr` (pixel domain Rgb, dimensions w×h), `Out` (accepts Text), `Rnd` (entropy source), `In` (user input), `File` (files, written by path with `>File[path]`, read by path with `@File[path]`).
- Join of domains: least common domain on the chain, otherwise union.

## 2. Arithmetic (exact, never wraps)
- Result domain = **mathematical closure**, then refined by facts (§4).
  - `+ *` : N if both operands ⊆ N; else I if both ⊆ I; else Q. U8 is not closed under `+`, `*` or `-` (`200 + 100 = 300 : N`). It is closed under `//` and `%` where defined (results never exceed the left operand), but those rules assign N; a fact refines them to U8.
  - binary `-` : I if both ⊆ I, else Q. unary `-` : I or Q.
  - `/` : Q, fails `!Div0`.
  - `//`, `%` : I operands only, **Euclidean**: a = b·q + r, 0 ≤ r < |b|; `!Div0`. q : I (N when a, b : N); r : N.
- Refinement example: fact `x + y ≤ 255` (x, y : U8) makes `x + y : U8`.
- Comparisons by value across numeric domains; `==` structural on Seq, records, B, Ch.

## 3. Expressions
| Form | Meaning |
|---|---|
| `name(a:T, ...) = body` | definition; outcome domain, F and E inferred; may declare `: T` (checked: the inferred result must lie within T) and, for exports, `!F` and `@E` (§14) |
| `x = e; body` | binding (scope, not sequencing); F(e) counts even if x unused |
| `need p !F; body` | p false → `!F`; in body p is a fact |
| `p and q` / `p or q` | q evaluated only if p true / false (its failures and effects only then); in q, p / not p is a fact. `not` total |
| `e ? arm \| arm ...` | match, arms top-down. `pat ::= literal \| v \| _ \| !F \| !_`. `v`,`_` match values only; values must be covered (B: true+false); unreachable arm = compile error; unmatched failures propagate; arm results join | Failure arms handle failures of the subject `e` only; a failure inside an arm propagates (handle it where it happens).
| `[e1, e2, ...]` | sequence literal |
| `xs[i]` | i : N, zero-based, `!Oob` if i ≥ len(xs); i : I is a compile error unless a fact refines it |
| `a..b` | Seq[I], a to b inclusive; empty if a > b |
| `a..b by k` | k : N, k > 0; a, a+k, a+2k, … ≤ b; empty if a > b; k = 0 is a compile error unless a fact proves k > 0 |
| `[e \| x<-xs, p, y<-ys, q]` | generators and predicates left to right; per combination in order, a predicate is evaluated when reached; if false, the rest of that combination (including e) is not evaluated; a passed predicate is a fact afterwards |
| `x -> e`, `(a,b) -> e` | function values; captures immutable. The body is one expression, or a full body with `;` when it starts with `need` or a binding. Function values may be passed to `fold`, `until`, `sort` and to definitions; a definition receiving one is specialized per function value, and must call it with one set of argument domains. `() -> e` takes no arguments |
| `( item; item; e )` | block: bindings, guards and effects in order; its value is the last expression (e.g. two steps inside one match arm) |

Binding strength (strongest first): `.f [i]` · unary `-` · `* / // %` · `+ - ++` · `..`/`by` · comparisons · `not` · `and` · `or` · `?` · `->` · `;`

## 4. Facts
- Sources: `need`; `and`/`or`; comprehension predicates; match arms (after a `0` arm, bound v ≠ 0); literal and known extents; generator `x <- a..b` gives a ≤ x ≤ b; generator `x <- a..b by k` additionally gives (x − a) % k = 0. The element parameter of a lambda passed to `fold`, `scan` or `scatter` (both of its function values) gets a ≤ x ≤ b when the sequence argument is written as the range `a..b` (with or without `by`), and is N when a ≥ 0 is proven; a named definition passed there is specialised by domain only.
- Uses: discharge partial operations; refine domains.
- Decided for linear integer arithmetic over variables, constants and len (Presburger). Otherwise the failure stays in F: sound, conservative, never guessed.

## 5. Failures
- **Semantic** (inferred, part of the type): `!Div0 !Oob !Parse !Range !Empty !Bound !Deny !Io !Budget` and user-named `!F`. `!Budget` is raised only by a `budget` expression (§8a).
- **Environmental**: `!Res` (resources), `!Host` (host fault). Never in F; may occur at any point; not ordered canonically; effects already performed remain; they end evaluation of `main` and can be matched only by main's top-level match.

## 6. Conversion (three distinct operations)
- `e : T` — static assertion only; compile error if not provable; no runtime work.
- `e as T` — narrowing to a smaller domain (I→N, N→U8, Q→I); `!Range` if the value does not fit.
  For Q→I the value must be integral: `(6 / 3) as I` is `2`, while `(1 / 2) as I` fails `!Range`; `as N` also rejects negative values and `as U8` rejects values outside 0..255. Conversion never rounds.
- `enc(R, v)` total / `dec(R, c)` fails `!Parse`. Built-in representations:
  - `Dec` I ↔ Text: dec accepts `-?[0-9]+` (leading zeros allowed, no `+`, no spaces); enc canonical. dec(enc(v)) = v; not conversely.
  - `Hex2` U8 ↔ Text: enc 2 uppercase digits; dec exactly 2 hex digits, either case.
  - `Utf8` Text ↔ Bytes: dec rejects overlong forms, surrogates, values > U+10FFFF.
  - `BoolText` B ↔ Text: `"true"` / `"false"`.
  - `Json`: any record, list, Text, character, number or Boolean → indented JSON text. Record fields appear in alphabetical order; integers as numbers; non-integral Q as the exact string `"n/d"` (default D5); empty lists `[]`, empty Text `""` (the compiler passes the static shape). `dec(Json[T], t)` reads JSON back into the domain T (fields T does not name are skipped; inside T, `Json` keeps any value as its own text); F {!Parse} (docs/INTERNET.md).
- Extents: `len(t)` = scalar count; `len(enc(Utf8, t))` = byte count. Grapheme clusters are not modelled.

## 7. Effects and structured observation
- `@d[sel]` — **one atomic observation** of device d. sel is a region `a..b, c..d` (x range, y range; result row-major Seq) or a flat Seq of row-major indices (e.g. a stepped range), or a single position `i,j` / index.
- **Snapshot consistency**: inside `sel`, `d.w` and `d.h` denote the dimensions of the *same* device state that supplies the pixels. Outside an observation, dimensions are themselves observed: `@d.w`, `@d.h` (each a separate observation with F {!Deny}).
- **Authorization**: every observation, including an empty selection, requires authorization and is an observable effect (an access attempt). Failure precedence: `!Deny`, then `!Oob` (all-or-nothing: any selected position outside the snapshot fails the whole observation). An authorized empty selection yields `[]` and reads no pixels.
- `(@d)[sel]` — observe the whole device, then select (full-device logical intermediate, by design).
- `>d e` — write; `!Io`. `>Out` and `>File[path]` take Text (written as UTF-8) or Bytes (Seq[U8], written as the bytes themselves), so a program can write binary files such as executables.
- **Entropy**: `@Rnd[n]` (n : N) returns n fresh bytes, Seq[U8], each uniform and independent, unpredictable (cryptographic grade). F {!Deny}. Every observation consumes fresh entropy: two observations are never assumed equal, and no snapshot is shared between them. `@Rnd[0]` = `[]` (authorization still required, as for every observation).
- Any capability that observes `Rnd` carries the effect `@Rnd` in its type; callers inherit it. A model reading code must be able to see that a call can return a different result each time.
- **Files**: `>File[path] text` replaces the whole file with the text (UTF-8), atomically: a temporary file is written and flushed, then renamed over the target, so the file is never half-written. F {!Io, !Deny}: !Io when it cannot be written (e.g. the folder does not exist, the path is empty or has a NUL inside), !Deny when access is refused. A failed write removes the temporary file and leaves the old file as it was. Full contract and per-target evidence: `docs/FILES.md`. E {>File}.
- **Binary files**: `@Bytes[path]` is one read of the whole file as its bytes (Bytes = Seq[U8]), never decoded. F {!Deny, !Io}. E {@File}. Provisional opcode 88.
- **Managing files**: `make_dir(path)`, `remove_file(path)`, `remove_dir(path)` (empty folders only) and `rename(from, to)` (atomic, replaces a file at `to`). Each answers (), F {!Io, !Deny}, E {>File}. Provisional opcode 87. Contract: `docs/FILES.md`.
- **Folders**: `@Dir[path]` lists the folder: every name except `.` and `..`, sorted by its UTF-8 bytes, a folder's name ending in `/`. Seq[Text]. F {!Deny, !Io, !Parse}: !Io when the path is missing or not a folder, !Parse when a name is not UTF-8. E {@File}. Contract: `docs/FILES.md`. Provisional opcode 86.
- **Reading files**: `@File[path]` is one atomic observation of the whole file, decoded as UTF-8 Text. F {!Deny, !Io, !Parse}: !Deny when access is refused or the host offers no file reading, !Io when it cannot be read (missing, a directory, an empty path, over the host's size limit: 256 MiB on the console host, or a NUL inside the path), !Parse when the bytes are not valid UTF-8 (same rule as `dec(Utf8, …)`). E {@File}. Like every observation it is an access attempt, and two reads of the same path are never assumed equal (the file may change in between). Record/replay stores the path and the bytes read (trace event `fread`), so a replay answers from the recording and never touches the disk. Provisional opcode 73.
- **Network (through DHMP)**: `dhmp_request(method, url, headers, body[, timeoutMs])`, also written `http(...)`, is one request and its answer, any status a result; the host carries it over DHMP when the other side speaks it (message profile DHMP-M1) and over HTTPS/HTTP otherwise. `dhmp_connect("host:port", ms)` opens a stream used with `dhmp_send/dhmp_recv/dhmp_close`. `dhmp_serve(ms)` and `dhmp_answer(id, status, headers, body)` answer requests sent to this host over DHMP. E {@Net}; F {!Deny, !Io, !Range, !Parse}, plus !Empty for silence on streams and serving. Only destinations the person allows (`AXIOM_NET`) are reachable; certificates are always verified. Details: docs/INTERNET.md, docs/DHMP_MESSAGES.md.
- **Processes and arguments**: `run_process(path, args, input)` starts the operating-system program at `path` with `args` and `input` as its whole stdin, waits, and gives `{exit: I, out: Text, err: Text}` (exit: its exit code, or minus the signal that ended it). F {!Deny, !Io, !Parse}, E {@Proc}. `program_args()` : Seq[Text], the command-line arguments without the program's name, F {!Parse}, E {@Env}. Native only (Linux ARM64 executables from axs); the engine and WebAssembly answer !Deny or refuse at compile time. Contract: `docs/PROCESSES.md`. Provisional opcodes 89, 90.
- **Input**: `@In.line` reads one line of user input (without its line ending) as Text. F {!Deny, !Empty, !Parse}: !Empty when input has ended, !Parse for invalid UTF-8. E {@In}. Output written before it is visible before the program waits. `@In.secret` is the same, but typing is not shown (terminal echo off for that line, always restored).
- Effects occur exactly once, in canonical order, only after their prerequisites succeed; never rolled back.

## 8. Recursion and recurrence — three separate guarantees
1. **Finite recurrence**: `fold` runs at most len(xs) steps (exactly len(xs) when it succeeds; it stops at the first failing step); `until` at most m steps and m+1 evaluations of p.
2. **Terminating steps**: each step must itself terminate (non-recursive, or measured recursion).
3. **Terminating inference**: state/result domains are found by joining at most once per numeric-chain level; if a domain still grows structurally (e.g. Seq inside Seq), compile error: annotate `s0 : T`.
- `fold(s0, xs, f)` — ordered; first failing step ends it.
- `until(p, step, s0, m)` — s_0 = s0; if p(s_i) → s_i; if i = m → `!Bound`; else s_{i+1} = step(s_i).
- Recursion, including mutual: every call cycle must strictly decrease one common measure (an N value or a len) established by facts; otherwise compile error (use `until`). Result domain and F are least fixed points over the cycle, subject to guarantee 3.

## 8a. Budgets: limits the program chooses
`budget(limits, () -> e)` evaluates `e` under explicit limits. `limits` is a record with a non-empty subset of the fields `steps`, `cells`, `ms`, each N (values may be computed).
- Running out is the **semantic** failure `!Budget` of the `budget` expression: matchable, part of its type. It is distinct from the environmental `!Res`.
- Type: result and F, E of `e`, plus `!Budget`. With `ms`, also `!Deny` (no clock) and effect `@Clock`, because wall-clock time is an observation of the world: two runs may differ.
- **steps** (deterministic): one per application of a definition or function value (including the budgeted `() -> e`, and those made by `fold`, `until`, `sort`), one per loop iteration (comprehension element, `fold` element, `until` step taken), and one per failure match `e ? !F → …`. Derived: `until` stopping after k steps costs 3k + 1; `fold` 2·len(xs); `sum(xs)` 1 + 2·len(xs); `[e | x <- xs]` len(xs) plus the steps of `e`. Built-in operations cost no steps (their size is bounded by `cells`).
- **cells** (deterministic for a compiled program): net growth of live memory cells created inside (one per object, sequence slot, record field, closure capture, 32-bit limb of a stored number). Freed memory is available again.
- **ms** (not deterministic): monotonic wall-clock milliseconds, checked every 1024 steps. Recording a run stores the clock readings, and replay reproduces the same outcome at the same step (`axiom_adapter/TRACE.md`).
- Nesting: every step and cell counts for all active budgets; an inner budget cannot extend an outer one. Exhaustion unwinds to the owning `budget` expression. No handler inside, not even `!_`, can intercept it. When several run out at once, the innermost fails first. Effects performed before remain.
- Engine limits (recursion depth, sequence size limit, real memory) stay environmental; a budget never disables them.
- `cost(() -> e)` : `{value: T, steps: N, cells: N}`, with F and E of `e`. It is the value of `e` with the steps and peak cells it used, counted as above, so `budget({steps: n}, f)` succeeds iff `cost(f).steps ≤ n` (likewise cells). It is deterministic, so it adds no effect.
- Example: `budget({steps: 32}, () -> until(s -> s == 10, s -> s + 1, 0, 10))` = 10 (the call 1, plus 3·10 + 1 for `until`), and with `steps: 31` it is `!Budget`. Details and limits: `axiom_adapter/BUDGETS.md`.

## 9. Computational resolution priorities (normative order)
Before writing an expression:
1. **Eliminate**: can known structure (extents, strides, invariants, facts) remove a computation or an intermediate entirely? (CKS-SDC-01/02, CKS-ODC-03)
2. **Reuse**: does a capability in §11 already do it? Rebuilding an indexed capability is a defect.
3. **Compose** existing capabilities and core constructs.
4. **Propose** a new general-purpose capability only when 1–3 fail; never an example-specific operator.

Cost claims follow CKS-COST: state mathematical structure (eliminated intermediates, exact cardinality, removed tests) separately from physical effects (allocation, device traffic, time), which are unknown until measured. Exact cardinality enables allocation planning; it does not establish allocation behavior.

## 10. Output modes
- **COMPACT** (default): definitions only.
- **REVIEW** (development, debugging, review, admission): definitions plus a resolution record per definition:
  `uses:` capabilities · `structure:` facts/strides/extents exploited · `eliminated:` computations or intermediates removed · `F:` · `E:` · `facts relied on:` · `open:`
  The record is a set of claims to be checked by reading against the definition, not proof. It is never part of program syntax.
- **CONTEXT** (writing): `axc FILE --at=LINE:COL` answers from the checker what can be written at a position, as JSON: names in scope with domains, linear facts known there, callable definitions and builtins with F and E, and the open obligations (unproven `need`s and call preconditions). Details: `docs/CONTEXT.md`.

## 11. Capability index
Check this index before writing any expression (§9 step 2). Signatures marked "derived" follow from the definition; do not restate them by hand.

### 11a. Existing engine capabilities (C engine, binary format 1, prototype registry revision 1)
| Language form | Engine | Realization coverage | Evidence |
|---|---|---|---|
| `even(n)` : I -> B, meaning `n % 2 == 0` | ID 1 core.even | literal or computed integer (slot) | tested: engine suite with sanitizers; independent run 2026-11-30 incl. −1, −2, 0, 63, 64, −64, −65, 3^200, −2^300 |
| `enc(BoolText, b)` : B -> Text | ID 2 text.boolean | literal or slot Boolean | tested (engine suite) |
| `>Out t` : Text -> () !Io | ID 3 host.write_text | constant or slot text; no implicit newline | tested on Linux host; Windows unverified |
| end of `main` | ID 4 core.finish | must be final record | tested |
| `a + b` : closure per §2 (N + N : N, otherwise I) | ID 5 core.add | literal or slot operands, arbitrary precision | tested: 600 random differential programs vs exact integers (to ±2^300, chained through slots), sanitizers; 20,000 slot overwrites without pool exhaustion |
| `enc(Dec, n)` : I -> Text | ID 6 text.decimal | literal or slot; canonical decimal | tested (same differential suite) |

Engine execution model (2026-11-30): validate once, then execute the validated bytes with unchecked decoding; integers use native int64 when they fit, arbitrary precision otherwise (same meaning); runtime-written values are read through established block copies. Measured on one Linux machine, best of 5 wall-clock runs (tools/mkbench.py, tools/run.sh): 400,000 small additions 0.10–0.12 s → 0.032 s; 100,000 writes of a 2 KB text 1.51 s → 0.23 s; 50,000 evenness tests on a 2^256-size value unchanged (~7 ms). A materialized instruction list was tried and rejected: 184 bytes per instruction (74 MB for a 2.8 MB program). Safety evidence for unchecked execution: original suites, 1000 differential programs, 6000 mutated valid programs with sanitizers and established-access verification, 0 findings.
Engine failure mapping: `F_HOST_OUTPUT` ↔ `!Io`; `F_MEMORY_UNAVAILABLE` ↔ `!Res`; `F_PROGRAM_FORMAT`, `F_CAPABILITY_UNAVAILABLE`, `F_VALUE_TYPE`, `F_RESOURCE_LIMIT` are load/validation failures outside language semantics.
Known engine defects (reasoned, then confirmed): program limit 4 MB vs fixed 256 KB memory pool (a 300 KB text constant fails `F_MEMORY_UNAVAILABLE`); load failures before any instruction report "instruction 0"; text is copied twice (pool, then output buffer).
**Compiler `axc`** (host tooling, Python 3) translates AXIOM-C to binary format 1 for exactly this subset: `main` only, immutable bindings (literal bindings are substituted, which is exact under referential transparency), integer/Boolean/text literals, `even`, `+`, `enc(BoolText, _)`, `enc(Dec, _)`, `>Out`. Identical pure computations are emitted once and reused (compiled slots are never overwritten). It never evaluates programs at compile time. Everything else in this manual is rejected with a stated reason ("AXIOM-C but no engine realization yet"). Evidence: compiled sources are byte-identical to the project fixtures hello, hello_text and even_42; compiled programs ran on the Linux host (2026-11-30).

### 11b. Language capabilities (meaning; every row is realized, see §11c)
| Name | Signature | Meaning |
|---|---|---|
| `sum(xs)` | derived: Seq[U8\|N] → N, Seq[I] → I, Seq[Q] → Q | `fold(0, xs, (s,x) -> s + x)` |
| `mean(xs)` | Seq[numeric] → Q !Empty | `need len(xs) > 0 !Empty; sum(xs) / len(xs)` |
| `split(t, c)` | Text, Ch → Seq[Text], len ≥ 1 | the parts between separators c (Python's `t.split(c)`); defined with `slice` (below), linear |
| `join(xs, s)` | Seq[Text], Text → Text | fold-defined |
| `sort(key, xs)` | → Seq[T] | by property: the unique stable permutation of xs ordered by key |
| `len` | Seq[T] → N | core |
| `scan(s0, xs, f)` | S, Seq[T], (S, T) -> S → Seq[S] | every state `fold` passes through: `[s0, f(s0,x0), f(f(s0,x0),x1), …]`, len(xs)+1 elements; F, E and steps as `fold` (2·len(xs)). Linear: the loop owns its output list. Use it for prefix sums and tables; growing a list inside a `fold` state copies it on every step (quadratic: 200,000 prefix sums took 107 s, `scan` 0.04 s) |
| `grow(p, f, xs0, m)` | Seq[T] -> B, Seq[T] -> T, Seq[T], N → Seq[T] | `until` for lists: starting from `xs0`, while `p(xs)` is false append `f(xs)`; at most `m` appends, else `!Bound`. `f` sees the whole list built so far, so a new entry can read any earlier one by index: the dynamic-programming table (entry i from entries < i). Failures of `p` or `f` propagate; F and E are those of `p`, `f`, `xs0`, `m` plus `!Bound`. Steps as `until`: each call of `p` and of `f` is charged like any call, plus one per iteration. The prefix is an immutable value to `p` and `f`. Linear: the loop owns its list and `p`, `f` only borrow it, so each append is O(1) and the total is that plus the callbacks' own work. `p` returns B and `f` an entry, so neither can keep the prefix (an entry type containing the list type itself would not close); `until` with `xs ++ [v]` copies the list every step (100,000 entries: 29 s, `grow` 0.05 s). Fixed length: `grow(xs -> len(xs) == n, f, [] : Seq[T], n)` |
| `scatter(t0, xs, g, f)` | Seq[S], Seq[X], (Seq[S], X) -> Seq[I], (S, X) -> S → Seq[S] | a table that later steps write into: starting from `t0`, for each `x` in `xs` in order, every index `i` listed by `g(t, x)` (in that order) gets `t[i] = f(t[i], x)`. `g` sees the table as written so far (a sieve tests `t[p] == p`); its list is a value, so writes during the step don't change it. Index outside the table: `!Oob`. F: `!Oob` and those of `g`, `f`; E: theirs; steps: one per call of `g` or `f` and one per loop iteration. Linear: the loop owns its table and each write is in place (opcode SETX); `g` and `f` only borrow it, and if `g` returns the table itself the next write copies once (correct, slower). A table built in the call (a list or comprehension written as `t0`) is handed to the loop, so no write copies it; a table named by a binding stays shared with that binding, so the first write copies it once (the same holds for `grow`, `amend` and `settle`). Totient sieve: `scatter(0..n, 2..n, (t, p) -> t[p] == p ? true -> p..n by p \| false -> [], (v, p) -> v - v // p)`; rebuilding the table in a `fold` instead took 8.1 s for n = 20,000, `scatter` 0.03 s |
| `amend(t0, s0, xs, f)` | Seq[T], S, Seq[X], (Seq[T], S, X) -> {s:S, w:Seq[{i:N, v:T}]} → {s:S, t:Seq[T]} | a fold that owns a table (union-find, in-place dynamic programming, simulations). For each `x` in `xs` in order: `r = f(t, s, x)`, then `s = r.s` and each **write** `{i, v}` of `r.w`, in order, sets `t[i] = v` (a later write to the same index wins). Returns `{s, t}`. **Meaning:** exactly `fold({t: t0, s: s0}, xs, (st, x) -> (r = f(st.t, st.s, x); {t: st.t with r.w applied, s: r.s}))`; `f` only borrows the table and hands its changes back as a value, so nothing about aliasing is observable (a state that holds `t` is a snapshot). Index outside the table: `!Oob`. F: `!Oob` and those of `f`; E: those of `f`; steps: one per call of `f`, one per element of `xs` and one per write. Linear in len(t0) + len(xs) + all writes: the loop owns the table and each write is in place (SETX); compiler-only, no new opcode. Union-find (path compression, union by size) with 300,000 unions on 200,000 elements: 2.2 s including compilation; the same union-find as a plain `fold` that rebuilds the table took 4.3 s for 3,000 unions, `amend` 0.12 s. Kruskal for Euler 107: `amend([-1 \| v <- 0..n-1], {w: 0, k: 0}, sort(e -> e.w, es), join)` |
| `settle(t0, q0, g, m)` | Seq[I], Seq[{k:I, i:N}], (Seq[I], I, N) -> Seq[{k:I, i:N}], N → Seq[I] | a priority-queue loop (Dijkstra, BFS, A* with a consistent heuristic). `t0` is a table of best keys. An **offer** `{k, i}` is taken only if `k < t[i]`: then `t[i] = k` and `(k, i)` is queued. The seeds `q0` are offered in order; then, while the queue is not empty, the entry with the smallest key is popped (equal keys first in, first out, so the order is fully determined), an entry whose key is no longer `t[i]` is skipped (stale), and otherwise every candidate of `g(t, k, i)` is offered in order. Returns the final table. At most `m` calls of `g`, else `!Bound`; an index outside the table (seed or candidate) is `!Oob`; failures of `g` propagate. With non-negative steps each index is expanded once, so `m = len(t0)` suffices; negative steps still terminate under `m` (label-correcting, a negative cycle is `!Bound`). `g` borrows the table, as in `scatter`. Linear-logarithmic: the loop owns the table and a binary heap (three parallel lists: keys, push order, indices) in its own registers, so each write is in place and each queue operation O(log n); compiler-only, built from IDX, SETX, PUSH, LT, EQ and IDIV (no new opcode). A heap kept in an `until` state record would be copied on every update. 300 × 300 grid Dijkstra (90,000 cells): 0.6 s including compilation; Euler 83's 80 × 80: 0.14 s with reading the file |
| `band(a, b)`, `bor(a, b)`, `xor(a, b)` | I, I → I | bitwise and / or / exclusive or in **infinite two's complement** (exactly Python's `&`, `\|`, `^`): a negative value has infinitely many leading 1 bits, so −1 is all ones, `band(-1, x) = x`, `xor(x, -1) = -x - 1`; results are finite integers. N when both arguments are N (`band`: when either is). Facts: `0 ≤ band(a, b) ≤ a` for a ≥ 0 (and ≤ b for b ≥ 0), so `xs[band(i, 7)]` on a table of 8 has no `!Oob`. No failures. Opcodes 68–70 (provisional); int64 fast path, big values exact |
| `shl(a, k)`, `shr(a, k)` | I, N → I | `a · 2^k` and `floor(a / 2^k)` (so `shr(-1, k) = -1`, `shr(-9, 1) = -5`); k must be N (checked). N when a is N; `0 ≤ shr(a, k) ≤ a` for a ≥ 0. No failures; `shl` to 2^32 bits or more (or past a cells budget) is host resource exhaustion, like a huge `*`; `shr` by any count is exact. Opcodes 71–72 (provisional). Euler 301: `band(n, shl(n, 1)) == 0` ⇔ `xor(xor(n, 2n), 3n) == 0` |
| `powmod(b, e, m)` | I, N, I → N | `b^e mod m` with the Euclidean `%` (`0 ≤ r < \|m\|`), without building `b^e`: square-and-multiply, every intermediate below `m²`. `e` must be N (checked); `0^0 = 1`, so `powmod(b, 0, m) = 1 % m`. `m = 0` is `!Div0` (in F unless m is proven ≠ 0). Facts: `r ≥ 0`, and `r ≤ m - 1` when m ≥ 1 is proven, so the result indexes a table of m entries. Engine: int64 fast path with 128-bit products (shift-and-add where the C compiler has no 128-bit type), exact big path otherwise; the native backend translates it. Opcode 75 (provisional). Euler 60: deterministic Miller–Rabin, `x = powmod(a, d, n)` |
| `bitlen(n)` | N → N | the number of binary digits of n (Python's `int.bit_length`), `bitlen(0) = 0`; for n ≥ 1, `2^(r-1) ≤ n < 2^r`. The argument must be N (checked); no failures. Facts: `0 ≤ r ≤ n`, and `r ≥ 1` when n ≥ 1 is proven. Engine: int64 fast path, exact big path; the native backend translates it. Opcode 76 (provisional). Euler 99: the integer part of a fixed-point log2, `n = bitlen(b)` gives `2^(n-1) ≤ b < 2^n` |
| `isqrt(n)` | N → N | the exact integer square root: the largest r with `r * r ≤ n` (Python's `math.isqrt`), so `r^2 ≤ n < (r+1)^2`. The argument must be N (checked); no failures. Facts: `0 ≤ r ≤ n`, and `r ≥ 1` when n ≥ 1 is proven. Engine: int64 fast path (the processor's square root instruction as a guess, then corrected to the exact answer; integer Newton where there is none), exact big path (Newton from above); the native backend translates it. Opcode 83 (provisional). Used for distances and magnitudes in integer physics, and sieve bounds |
| `enc`/`dec` Dec, Hex2, Utf8 | §6 | core representations |
| `@`, `>` on Scr, Out, Rnd, In, File | §7 | core effects |
| `cost(f)` | () -> T !F @E → {value: T, steps: N, cells: N} !F @E | f() with its measured steps and peak cells (§8a) |
| `budget(limits, f)` | {steps?, cells?, ms? : N}, () -> T !F @E → T !F !Budget @E (with ms: also !Deny @Clock) | f() under the named limits; running out is `!Budget` (§8a) |
| `@In.line` | → Text !Deny !Empty !Parse @In | one line of user input, without its line ending; output so far is shown first |
| `@In.secret` | → Text !Deny !Empty !Parse @In | as `@In.line`, typing not shown (echo restored afterwards) |
| `>File[path] text` | Text, Text \| Bytes → () !Io !Deny >File | replaces the whole file atomically (temporary file, then rename); Bytes are written as they are |
| `@File[path]` | Text → Text !Deny !Io !Parse @File | the whole file as Text, one atomic read (§7); provisional opcode 73. Euler 59 reads its cipher file with it |
| `@Bytes[path]` | Text → Bytes !Deny !Io @File | the whole file's bytes, not decoded (§7); provisional opcode 88 |
| `make_dir(p)`, `remove_file(p)`, `remove_dir(p)`, `rename(a, b)` | Text → () !Io !Deny >File | manage files and folders, one system call each (§7, `docs/FILES.md`); provisional opcode 87 |
| `@Dir[path]` | Text → Seq[Text] !Deny !Io !Parse @File | the names in a folder, sorted, folders ending in `/` (§7, `docs/FILES.md`); provisional opcode 86 |
| `slice(xs, a, b)` | Seq[T], I, I → Seq[T] | the elements at positions a .. b−1 that exist: bounds are clamped to 0 .. len(xs), so it is total (no !Oob), `slice(xs, 3, 1) = []`, and Text gives Text. Python's `xs[max(a,0):max(b,0)]`. O(b − a) copies; the whole sequence is shared, not copied. Provisional opcode 74. The prelude `split` is built on it: separator positions by one comprehension, then one slice per part, so it is linear. The earlier fold version copied the parts list at every separator (58,200 fields: 17.6 s, now 0.04 s) |
| `offers("S")` | → B @Env | can service S (`"Out"`, `"Rnd"`, `"Scr"`, `"In"`, `"In.secret"`, `"File"`, `"Clock"`, `"Relay"`) be used now? Name must be a literal; no failures; answer is a snapshot (provisional opcode 57) |
| `mbox_open/send/recv` | see docs/DHMP_RELAY.md · @Relay | DHMP relay mailbox; never waits: `!Pending` (code 9) when not established or nothing new (provisional opcodes 62–64) |
| `enc(Json, v)` | record, Seq, Text, Ch, number, B → Text | indented JSON; fields alphabetical; non-integral Q as `"n/d"` (D5) |
| `dec(Json[T], t)` | Text → T, !Parse | JSON into the domain T; extra object fields skipped; `Json` inside T keeps a value as its text |
| `sample(xs, n)` | Seq[T], N → Seq[T] !Empty !Deny @Rnd | by property: n elements, each independently and exactly uniformly chosen over the *positions* of xs (duplicates in xs weigh more); `!Empty` if xs = [] and n > 0 |
| `shuffle(xs)` | Seq[T] → Seq[T] !Deny @Rnd | by property: a permutation of xs, exactly uniform over the len(xs)! position orderings. Ensures: same len, same multiplicity of every element (facts usable downstream) |

Realization note for `sample`/`shuffle`: exact uniformity from bytes generally needs rejection (e.g. 256 is not a multiple of 76). The number of draws has a finite expected value but no fixed worst-case bound; exceeding resources is environmental `!Res`, never a biased result. See §13 issue 9.

Library rule: define by expression when the definition is the natural meaning; specify by property when any definition would fix an algorithm.

### 11c. Format-2 realization (2026-11-30)
Every construct in §§1–10 and every capability in §11b is realized by `compiler/axc.py` + engine format 2 (`axiom_vm2.c`, `axiom_num.c`); the format-1 rows of §11a remain valid. Evidence (Linux, this date): the reference examples in §12 compile and produce the values derived in this manual (`compiler/tests/run_tests.py`: step1, step2 exact output; screen values against an independently computed X11 test pattern; 100 passwords satisfy the rules, digit distribution chi-square within bounds); exact-number library 4,000 differential cases; 3,000 mutated format-2 programs under AddressSanitizer/UBSan/LeakSanitizer with 0 findings; all format-1 suites unchanged.
Checker behaviour now enforced: domain closure and fact refinement (I→N), failure and effect inference, preconditions of leading `need`s discharged at call sites, linear facts by Fourier–Motzkin (sound; integer-incomplete), recursion measures (N parameter only; `len` measures not yet), exhaustive and reachable match arms, `even` rebuild and stride warnings (§9). Every `a % b` contributes the facts 0 ≤ a % b and, where b ≥ 1 (or b ≤ −1) is proven, a % b ≤ |b| − 1 (so Euclid-style recursion such as `gcd(m, a % m)` is accepted). `len([e | …])` counts without building the sequence; `e` is still evaluated when it can fail or has an effect, so the meaning is unchanged.
Defaults chosen by the implementer, changeable by the owner:
- **D1** sampling is exactly uniform by rejection with no fixed retry bound (§13 issue 9).
- **D2** `enc(Dec, q)` for non-integral Q is exact `n/d`, reduced, sign on the numerator (§13 issue 2).
- **D3** lists, records and closures use reference counting on host heap memory, not the block pool.
- **D4** facts beyond linear arithmetic are not proven; the failure stays visible.
- **D5** JSON writes non-integral rationals as exact strings `"n/d"`, never as rounded decimals.
Known limits: recursion depth is bounded by a measured stack budget (environmental `F_RESOURCE_LIMIT`); `(@d)[sel]` whole-device form not implemented; `e : T` assertions only where unambiguous.

## 12. Reference examples (derived by reading)
```text
scale(n:I) = n % 50 == 0 ? true→n*3 | false→n*2
```
F {} · result I · scale(−100) = −300 (Euclidean: −100 % 50 = 0). Truncating `%` would make `n % 2 == 1` false for −7.

```text
balance(start:N, tx:Seq[I]) = fold(start, tx, (b,t) -> need b + t >= 0 !Overdraft; b + t)
```
State: N; b + t : I refined by fact to N → fixed point N · F {!Overdraft} · balance(10, [−5, 3, −9]) → !Overdraft at element 3.

```text
hex(t:Text) =
  p = split(t, ',');
  need len(p) == 3 !Shape;
  c = [dec(Dec, s) as U8 | s<-p];
  "#" ++ join([enc(Hex2, v) | v<-c], "")
```
F {!Shape, !Parse, !Range} · "255,0,16" → "#FF0010" · "10,x,300" → !Parse (canonically before !Range) · "1 ,2,3" → !Parse.

```text
ev(n:N) = n ? 0→true  | m→od(m - 1)
od(n:N) = n ? 0→false | m→ev(m - 1)
```
Measure n decreases across the cycle · B · ev(3) = false.

```text
evenpx(s:Scr) = @s[0..s.w*s.h-1 by 2]
```
REVIEW record — uses: `@` flat selection, stepped range · structure: stride 2 known statically; dims from the same snapshot · eliminated: per-index evenness tests and the full-screen logical intermediate (relative to `[ps[i] | i <- 0..len(ps)-1, even(i)]`, which has the same meaning and the same output cardinality ⌈w·h/2⌉) · F {!Deny} (`!Oob` discharged: max index ≤ w·h−1 in the same snapshot) · E one observation · open: device read traffic unknown (capture APIs are typically rectangular; stride-1-pixel access likely touches the same cache lines).
Counterexample: `w = @s.w; h = @s.h; @s[0..w*h-1 by 2]` uses three observations; dimensions may change between them, so F = {!Deny, !Oob}.
Empty screen: authorization still required; if authorized, result [].

```text
password() =
  U = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";  L = "abcdefghijklmnopqrstuvwxyz";
  D = "0123456789";                  S = "!@#$%^&*()-_=+";
  shuffle(sample(U, 2) ++ sample(L, 2) ++ sample(D, 2) ++ sample(S, 2) ++ sample(U ++ L ++ D ++ S, 24))
```
REVIEW record — uses: sample, shuffle, `++` · structure: composition guaranteed by construction · eliminated: post-generation validation and regeneration · F {!Deny} (`!Empty` discharged: all sources are nonempty literals) · E @Rnd: 6 entropy-consuming calls (5 sample, 1 shuffle) in canonical order; the number of underlying @Rnd observations depends on the realization (rejection sampling) · facts relied on: U, L, D, S pairwise disjoint (literal fact) · open: none semantic.
Derivation without checking: len = 2+2+2+2+24 = 32, preserved by shuffle (permutation). For each category C, the count of C in the input is ≥ 2, because sample(C, 2) contributes 2 and the sets are disjoint; shuffle preserves multiplicity, so the output also has ≥ 2. Result: Text of length 32 with ≥ 2 of each category, for every successful run.
Distribution note: the result is not uniform over all valid passwords (positions of the 8 guaranteed characters and the pool weighting skew it). The composition guarantee still holds.

## 13. Unresolved semantic issues
1. Abstract cost semantics. Partly addressed by §8a: a step rule and cell count make `!Budget` predictable for `steps`/`cells`; the cost of built-in operations and of `!Res` remain open.
2. Text representation and approximation for Q (decimal output, rounding policy).
3. Device catalogue beyond Scr and Out; pixel domains for HDR/10-bit screens; logical vs physical pixels under display scaling.
4. Concurrency (deferred).
5. Facts beyond linear arithmetic (currently conservative).
6. Formal grammar (EBNF) and a static checker; checker rules such as "indexed capability rebuilt" and "filter over a contiguous range equivalent to a stride".
7. Text-to-engine compilation path; engine support for integer slots, multi-input operations and composite definitions.
8. Grapheme-level text operations.
9. Entropy: whether unbounded-retry rejection sampling is acceptable (expected-finite, environmental `!Res` only) or a hard worst-case bound with `!Bound` is required; replayable/seeded entropy for deterministic testing is not defined (deliberately absent for security uses).
10. The capability registry is hard-coded in both the engine (C table) and the compiler; it should become one machine-readable registry that drives both. *Partly resolved (2026-12-01):* format-2 numbering (opcodes and operand specs, failure codes, representations, devices, `offers` services, builtin names) now comes from one file, `registry/registry.json`, which generates the engine table (`axiom_adapter/axiom_registry.h`) and the compiler table (`compiler/axc_registry.py`); `compiler/tests/test_registry.py` checks for drift. Still open: capability *contracts* (signature, F, E, evidence level) are not yet in the registry, and the format-1 C table is unchanged.
11. The compiler allocates a new slot for every computed value and never reuses one; lifetime analysis over immutable values would allow reuse (engine limit: 1024 slots).
12. Constant folding belongs in the engine's validation stage, using the engine's own realizations (never a second implementation in the compiler). It only pays off once computation repeats; deferred until loops exist, together with a prepared instruction form.
13. Device buffers (camera frames, screens) need direct established access to external memory with declared layout, stride and lifetime; the pool's established read covers only runtime-owned values.
14. Module identity is syntactic (§14 M2). A semantic identity (normalized definitions: alpha-renaming, definition order, or a hash of the checked signature plus the body's engine code) is needed before modules are exchanged between AXIOM instances by identity. Whether the identity should also name the language/compiler version is open.

## 14. Modules
**Modules v2 (2026-12-02, `docs/proposals/modules-v2.md`)** is the current form: a module has a global full name (`axiom.stats` = `axiom/stats.axc` under a module root: `--path=DIR`, `AXIOM_PATH`, bundled `compiler/modules/`); a file names what it uses in header lines at the top, `stats => axiom.stats#45fc4585c10e206f @E…`, with the pin required and the effects exactly those of the exports used; the body writes `stats.mean_of(xs)` and `p:stats.Summary`. The compiler prints the correct header when a pin or effect is missing or wrong, and unknown names are errors listing the closest real names. `axcheck --interface std` prints a whole namespace; `axc.py --modules` lists every module. The `use "path"` form below still works and may be mixed in while migrating. Signatures, `export`, identity and the rules below apply to both forms.

A module is one source file. Capabilities written in AXIOM are defined once and used from other files; linking is static and happens in the compiler, so engine format 2 is unchanged.

```text
# lib/stats.axc
use "text.axc" (words)
export Summary = {count:N, total:I, low:I, high:I}
lo(a:I, b:I) = a < b ? true → a | false → b                      # private
export parse_numbers(t:Text) : Seq[I] !Parse = [dec(Dec, w) | w <- words(t)]
export mean_of(xs:Seq[I]) : Q !Empty = need len(xs) > 0 !Empty; sum(xs) / len(xs)

# report.axc
use "lib/stats.axc" (parse_numbers, mean_of, Summary)
use "lib/text.axc" (pad_left, repeat as rep)
main = …
```

| Form | Meaning |
|---|---|
| `use "path" (a, b as c, T)` | makes the listed exports of the module at `path` (relative to this file) visible under the listed names. Every imported name is listed: a reader of a file sees where each name comes from. Type aliases are imported the same way |
| `use "path" "hex" (…)` | the same, pinned: compile error unless the module's identity starts with `hex` (12–64 lowercase hex digits) |
| `export name(p:T, …) : R !F… @E… = body` | visible to other modules. The signature must be complete: every parameter and the result have a declared domain; declared failures and effects are listed (none listed = none) |
| `export Name = Type` | exported type alias (aliases are structural: two modules' `{x:I, y:I}` are the same type) |
| unmarked definitions and aliases | private to their module. Two modules may both have a private `helper` |

**Signatures are the interface (locality).** Inference stays inside a definition. For an exported definition the compiler checks the body against the signature: inferred result within `R`; every failure the body can produce (including its preconditions) listed in `!F`; every effect listed in `@E` (written as the effect is named elsewhere: `@Rnd`, `@In`, `@Scr`, `>Out`, `>File`). A wider signature is allowed (with a warning), so a module can keep its interface while its body becomes more precise. A caller sees only the signature: the declared result domain, failures and effects, never the inferred ones.
**Preconditions** are the leading `need`s over parameters, as in §8/§11c: a caller that proves them (e.g. `need len(xs) > 0 !Empty` before `mean_of(xs)`) does not carry the failure. `axcheck --interface m.axc` lists them as `requires`.

**Module identity** = SHA-256 over the module's tokens (comments and layout removed, text literals by value), with each `use` path replaced by the identity of the module it names. So identity depends on the definitions and, through identities, on everything they use, but not on where the files are stored or how they are formatted. Two paths with the same identity are one module (loaded and emitted once). `axcheck --interface m.axc` checks every export of `m` and prints its identity, its dependencies' identities and its exported signatures; this is the description a future protocol can exchange instead of source.

Rules: `use` and `export` are words only at the start of a top-level item (not reserved elsewhere). An imported name may not equal a built-in or prelude capability (`sum`, `len`, …: use `as`), a local definition, or another import. A local name (parameter, binding, lambda parameter, generator, match variable) may not hide an imported definition, nor, inside a module, one of that module's definitions. Modules may not use each other in a cycle. A module may contain `main`; it is ignored when the module is used. Failure names are global: `!Shape` raised in a module is the same failure as `!Shape` matched in a program.

Evidence (Linux, 2026-12-01): `compiler/tests/run_module_tests.py` (28 cases: the example program `tests/modules/report.axc` over `lib/text.axc` and `lib/stats.axc` runs on the engine with the expected output; signature, naming, cycle, pinning and identity rules); all earlier programs compile to byte-identical engine programs.

Known limits (implementer's choices, changeable):
- **M1** Exported definitions cannot take function values: there is no syntax for a function domain yet. Private definitions still can.
- **M2** Identity is token-level, not semantic: renaming a local variable or reordering definitions changes it. The compiler version is not part of identity, so a change in the compiler's meaning of a construct does not change it either.
- **M3** No re-export, no wildcard import. Qualified names and a search path (module roots) exist in modules v2; there is still no fetching by identity.
- **M4** Compiling a program checks the exports it uses; unused exports are checked by `--interface`.
- **M5** Linking is static source inclusion: there are no separately compiled module binaries, and an engine program carries no record of which modules it was built from.
