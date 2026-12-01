# Budgets: limits a program chooses

Status: implemented and executed on Linux (2026-12-01), compiler `axc.py` + engine format 2. Windows: the clock is written for it (`GetTickCount64`) but not built or run.

```text
budget({steps: 10000}, () -> solve(x)) ? !Budget → fallback | v → v
budget({steps: 10^6, cells: 50000, ms: 200}, () -> search(q))
```

`budget(limits, () -> e)` evaluates `e` under the limits it names. If a limit runs out, the result is the **semantic failure `!Budget`**, raised by this `budget` expression. The program can match it like any other failure. It is not the environmental `!Res`, and it is not a crash.

## Meaning

| Limit | Counts | Deterministic? | Type |
|---|---|---|---|
| `steps: n` | evaluation steps (rule below), at most n | yes: the same program gives the same result on every host and every run | F ∪ {!Budget} |
| `cells: n` | memory cells alive at once that were created inside, at most n | yes, for a given compiled program | F ∪ {!Budget} |
| `ms: n` | wall-clock milliseconds since the budget started, a **sampled** limit (checked every 1024 steps, so not a strict real-time deadline) | **no**: depends on the machine and its load | F ∪ {!Budget, !Deny}, E ∪ {@Clock} |

- `limits` is a record whose fields are a non-empty subset of `steps`, `cells`, `ms`, each of domain N. Values may be computed. A value above 2^64 is no limit.
- The result domain, failures and effects are those of `e`, plus `!Budget`. A time limit adds `!Deny` (no clock is available) and the effect `@Clock`, because the outcome then depends on an observation of the world. A reader can see from the type that two runs may differ.
- Effects that `e` performed before the budget ran out remain (as for every failure, §7 of the manual).

### Steps (the abstract cost rule)

One step is counted for each:

1. **application** of a definition or a function value, including the budgeted `() -> e` itself and the applications made by `fold`, `until` and `sort`;
2. **loop iteration**: each element a comprehension generator visits, each `fold` element, and each `until` iteration that takes a step;
3. match on failures (`e ? !F → …`): one application, since the subject is evaluated as a unit.

Derived costs, readable without running: `until(p, step, s0, m)` that stops after k steps costs 3k + 1. `fold(s0, xs, f)` costs 2·len(xs). `[e | x <- xs]` costs len(xs) plus the steps of `e`. `sum(xs)` costs 1 + 2·len(xs). Built-in operations (arithmetic, `++`, `a..b`, `sort`'s own comparisons, `enc`/`dec`, `sample`, `shuffle`) cost no steps. They are bounded by their sizes, which `cells` limits. `compiler/tests/test_budget.py` checks these derived counts at both edges (n steps suffice, n − 1 run out).

The engine counts steps at every function entry and every backward jump, which is exactly this rule for the code that `axc` emits. Another compiler must keep that correspondence (or the rule changes).

### Cells

A cell is the abstract memory unit: one per object, plus one per sequence slot (allocated capacity), record field, closure capture and 32-bit limb of a stored big number or rational. The budget limits the **net growth of live cells** since it started. Memory freed inside is available again, and a value returned out of the budget then belongs to the caller. Cells are counted by reference counting in one thread, so the count is identical on every run of the same compiled program. It is not derivable from the source alone: a compiler that keeps values alive longer or shorter changes it. Temporary buffers inside a built-in (output text, number arithmetic scratch) are not cells.

### Nesting and scope

- Budgets nest. Every step and cell counts for **all** active budgets, so an inner budget can never reset or extend an outer one.
- When a budget runs out, evaluation unwinds to **that** `budget` expression. No handler inside can catch it, not even `? !_ → …`: an inner function whose type says F {} can still be stopped by its caller's budget. Only the owning `budget` expression has `!Budget` in its type.
- If several budgets run out at the same point, the innermost fails first.

### What budgets do not change

Global engine limits stay environmental: recursion depth / stack budget, the 2^28 sequence limit, and real allocation failure (`F_RESOURCE_LIMIT`, `F_MEMORY_UNAVAILABLE`, i.e. `!Res`). A budget adds checks and never disables one. One refinement: a size over an engine limit that is *also* over an active cells budget reports `!Budget`, since the program's own limit was exceeded anyway.

## Measuring: `cost(() -> e)`

```text
r = cost(() -> solve(x));     # r : {value: T, steps: N, cells: N}
budget({steps: r.steps * 2}, () -> solve(y))
```

`cost` evaluates `e` and returns its value together with the steps it took and its **peak** growth of live cells, counted exactly as budgets count them. So for any `f`, `budget({steps: n}, f)` succeeds iff `cost(f).steps ≤ n`, and `budget({cells: n}, f)` iff `cost(f).cells ≤ n`. `compiler/tests/test_budget.py` checks this at both edges for 12 different computations: recursion, folds, nested comprehensions, sort, text, records and big numbers. The counts are deterministic, so `cost` adds no effect and no failure: F and E are those of `e`. If `e` fails, `cost` fails the same way. Inside an outer budget, `e` still counts against it. Time is deliberately not measured, because it would make `cost` an observation (`@Clock`).

Engine: opcode **66 COST** `value steps cells fn`. The compiler builds the record.

## Time, effects and replay

`ms` budgets read the host's monotonic clock (`AxHost.clock_ms`: `CLOCK_MONOTONIC` on Linux, `GetTickCount64` on Windows). The engine reads it once when the budget starts, and afterwards only when a time budget is active **and** the global step count is a multiple of 1024. So *when* the clock is read is deterministic. Only *what* it says is not.

Each reading is a trace event (`clk <ok> <ms>`, see TRACE.md). `--record` stores the readings. `--replay` serves them back, so the deadline fires at exactly the same step and the run reproduces exactly. If the replayed program asks for the clock at another point, or the recording's readings are edited, the replay reports `F_REPLAY_DIVERGED`. It never silently gives another result.

A clock that answers at budget entry and then fails is an environmental host fault (`F_HOST_FAULT`, new status `AX_RUN_HOST`). No clock at entry is `!Deny`.

## Engine realization

Opcode **65 BUDGET** `d fn steps cells ms mask` (format 2; allocated in AGENT_COORDINATION.md). `fn` is a closure of no arguments. `mask` bits 1/2/4 say which of the three registers hold a limit. Failure code **10 = `!Budget`** (9 is `!Pending`, reserved by the relay branch). The step check is one increment and one comparison per call and backward jump. With no budget active the comparison never succeeds, so unbudgeted programs pay that and nothing else.

## Limits and open questions

- Steps are tied to `axc`'s code shapes (one backward jump per loop iteration). They are documented as a language rule above, but only `axc` realizes them.
- Cells depend on the compiled program's value lifetimes, not only on the source.
- Time is a sampled limit, not a real-time deadline: the clock is checked every 1024 steps, so a computation that spends long in one built-in (a huge `sort` with a cheap key, a large `enc(Json, …)`) can overrun its `ms` before the next check. Long loops are always checked.
- A time budget with a recorded trace adds one event per 1024 steps (about 12 bytes). A run of 10^9 steps under a time budget adds about 12 MB of trace.
- Peak host memory is not limited by `cells` (built-in scratch buffers are outside it). `cells` limits the values the program builds.
- Module system (PR #5): tested on a local merge of all open PRs. An exported definition that uses a budget lists `!Budget` (and `!Deny @Clock` for time) in its signature like any other failure or effect. No special rule is needed.

## Tests

```sh
make -C axiom_adapter
python3 compiler/tests/test_budget.py "$PWD/axiom_adapter/axiom-host"
```

54 checks (51 without the module system): derived step counts at both edges for `until` (also the manual's §8a example), `fold` and comprehensions; computed and over-64-bit limits; unhandled `!Budget`; nesting (outer exhaustion passes inner `!_`, inner exhaustion handled inside, inner steps charged to the outer budget); inner failures unchanged; cells (fits / does not fit, freed memory reusable, engine limit vs `!Budget`); inferred types (`!Budget`, and `!Deny`/`@Clock` only for `ms`); five compile errors; time (runs out, records `clk`, exact replay, edited clock is divergence, no clock is `!Deny`); same result every run and no clock read for steps; `cost` equals the tightest steps and cells budget for 12 computations; a cells limit one short of a single allocation is `!Budget` (fixed 2026-12-01: it was reported as host memory).
