# Context queries: what can be written here

`axcheck --at=LINE:COL FILE` checks the program and prints, as JSON on stdout, what a writer (a person or a model) can use at that position: the names in scope with their types, the linear facts the checker knows there, the functions and builtins that can be called and their signatures, and the checks there that the checker could not prove. LINE and COL count from 1.

It answers from the checker itself, not from a separate index, so the answer is what the compiler will accept. Positions are in the root file; definitions from modules and the prelude appear as callables.

```
tools/test/build/axcheck --at=12:3 prog.axc
```

`--path=DIR` and `--modules=DIR` give module roots as for a check; `--registry=FILE` names the registry tables (default `compiler/axc_registry.json`, written by `tools/gen_registry.axc`).

| Exit | Meaning |
|---:|---|
| 0 | the program compiles; full answer |
| 1 | the program does not compile; the answer has `"error"` (the compiler's message, unchanged) and whatever the checker learned before it stopped. Usually that includes the scope at the position, when the error is later in the program. |
| 1, no JSON | the position is not inside the file (a one-line message instead of JSON) |

## The answer (`"format": "axiom-context/1"`)

| Field | Content |
|---|---|
| `at` | `{line, col}` asked for |
| `function` | the definition containing the position: `params` (name, declared type or `null`), declared `result`, `requires` (its leading `need`s, which callers must establish), and `declared` failure/effect bounds when provided |
| `instances` | one entry per compiled instance of that definition (a definition without declared domains is compiled once per argument domains it is called with): `args`, `result`, `fails`, `effects`, and: |
| `instances[].scope_at` | the expression or statement boundary whose scope is reported: the nearest one at or before the position |
| `instances[].names` | `{name, type, kind}`, kind `parameter` or `local`. Inside a function value, names of the defining scope are listed too, because using one captures it. A function-valued name has type `function value` or `function parameter`. |
| `instances[].facts` | linear facts known there, in source names: `k >= 3`, `len(xs) == k`, `n != 0`. Facts about values without a name are left out. `need k > 2` shows as `k >= 3` (integer strengthening). |
| `instances[].open` | open obligations in that instance: `{kind: "need", fail, text, line, col}` for a `need` the checker could not prove (it becomes a runtime check that can fail), `{kind: "precondition", callee, fail, text, line, col}` for a call whose callee's leading `need` was not proven at the call (the caller then has that failure). `{kind: "check", fail, text, line, col}` for a builtin check that was not proven: a divisor not shown `!= 0` (`!Div0`), an index not shown within bounds (`!Oob`), an `as` narrowing not shown to fit (`!Range`). A leading `need` of the function itself is not open: it is in `requires`. |
| `note` | when the definition was not compiled (not reached from `main` and parameters not all annotated) |
| `callables` | every definition of this file and the prelude (`sum`, `mean`, `split`, `join`). Each with `params`, `result`, `requires`, the `instances` compiled in this program, and `declared` failure/effect bounds when provided |
| `builtins` | signature, failures and effects of each builtin, from `registry/registry.json` |
| `app_calls` | every registered app/device capability: `name`, stable `code`, ABI `arity`, `sig`, `fails`, `effects`, `domain`, `ownership`, `precision`, `contract` reference and `note`, from the generated registry tables |
| `forms` | the observation and write forms (`@In.line`, `@Rnd[n]`, `>Out`, `>File[path]`, …) and `enc`/`dec` |
| `failures` | `builtin` failure names in code order, and the `user` failure names this program uses |
| `error` | only with exit 1 |

Types are written as the compiler prints them in messages (`N`, `Seq[Text]`, `{name:Text, pw:Text}`).

For a local definition, `declared` appears when a failure or effect bound is
explicit. Within it, `null` means that category was omitted and remains inferred;
`[]` means no failures or effects are allowed. Exported definitions always have
both lists, and their checked signature is what callers see. Local declarations
are upper bounds; `instances` retain their more precise inferred contract.

`app_calls` describes the shared language contract, including operations unused
by this program. It does not grant device authority or promise a particular
target can realize every operation. Domain notes describe argument checks that
may produce the listed failures; an integer ABI signature alone does not prove
those checks. A local definition with the same name takes precedence over an app
capability, as it does during compilation.

## How it works

With `--at`, the checker keeps a probe (`Pb` in `core/native/self/axcheck.axc`, after axc.py's `ContextProbe`). It is off otherwise and changes no verdict.
- Before each expression is generated, and after each `;`-terminated statement, the probe records the scope when the position is at or after that point and it lies in the target definition. The last record at the greatest such position wins.
- A definition can be generated several times while its result domain reaches a fixed point. Each generation resets the probe for that instance, so the answer comes from the final one.
- An unproven `need` or call precondition is recorded where the compiler emits its runtime check.

Builtin signatures in the registry are checked against the compiler: `compiler/tests/test_context.py` compiles a call to each builtin with concrete parameter types and compares the inferred failures and effects with the registry.
The same suite checks every app capability with integer parameters, compares its
inferred result/failures/effects with the registry, and verifies rejection of
wrong arity and Boolean arguments where the ABI requires integers.

## Limits

- Functions imported with `use "path"` are not listed in `callables` yet (modules named in header lines are reached as `alias.name`).
- `compiler/tests/native/axcheck_context_test.axc` checks the answer (scope, facts, open checks, callables, errors, positions).
- "Nearest preceding point" is positional. At the very start of a match arm, the scope reported can be that of the previous arm.
- Facts are those of the linear checker (Fourier–Motzkin over integers). Non-linear facts are not represented, so they cannot be listed.
- A builtin check is located at the operation (the `[` of an index, the start of a division or `as`), not at its operand.
- Error messages are not structured here. They are passed through unchanged, so that structured diagnostics can define their own format.
