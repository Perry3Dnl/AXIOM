# Value provenance: where can an observation go?

`tools/flow.py program.axiom` answers, for a compiled program, Lineage's question ("why does this value have this value?") for a whole program at once: for each way out of the program (`>Out`, `>File`, `>Net`, `>Relay`), which observations (`@In`, `@In.secret`, `@Rnd`, `@Scr`, `@Net`, `@Relay`, `@Env`, `@Clock`) can influence it.

```text
$ python3 tools/flow.py form.axiom
>File: @In (data), @In.secret (data)
>Out: @In (data), @In.secret (data)
violation: @In.secret reaches >File (data)
```

- **data**: the observed value, or something computed from it, is part of what is emitted.
- **control**: the observation decides whether, how often or which emission happens, through a branch, a loop count or a possible failure. Printing one `*` per character of a password is a control flow: it reveals the length.

Default rule: no sink may receive `@In.secret` as data. `--strict` extends rules to control flows, `--deny SOURCE:SINK[:data|any]` adds rules and `--allow SOURCE:SINK` removes them. Exit 1 if a rule is broken, so it can gate a program the same way the checker does.

## How it works

It reads the binary, not the source, so it applies to any compiler's output. Every opcode's flow behaviour comes from `registry/registry.json`: `defs` (operands written), `calls` (operand invoked), `observes`, `emits` and `fails`. An opcode without a description is an error rather than a silent hole, so a new opcode must say how values move through it before the tool accepts programs that use it.

The analysis builds a summary per function (what the result, emissions and failures depend on, in terms of its parameters) and iterates to a fixpoint, which covers recursion. Record fields are tracked separately, including through calls and returns, so `p.name` does not inherit `p.password`.

## Limits (it over-approximates; it never drops a flow it models)

- **Context-insensitive.** A function's summary covers all its calls. In `compiler/examples/form.axc`, `ask(q, hidden)` returns `@In.secret` or `@In.line` depending on `hidden`, so every answer counts as possibly secret, and the report above is a false alarm: the file excludes the password. Per-call specialisation on constant arguments would fix this example.
- **Failure points are conservative.** Any instruction that can fail (indexing, division, `as`, `dec`) is treated as a possible early exit controlled by its operands, even when the compiler proved it safe. This is why control flows are reported but not rejected by default.
- **Closures**: a call through a closure is assumed to reach every function the program turns into a closure.
- **Not modelled**: timing, resource exhaustion, termination, and the order of emissions. A device that fails or refuses reveals its availability, which is not counted as a flow of the value it would have given.
