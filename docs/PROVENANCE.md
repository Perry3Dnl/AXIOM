# Value provenance: where can an observation go?

`tools/flow.py program.axiom` answers, for a compiled program, Lineage's question ("why does this value have this value?") for a whole program at once: for each way out of the program (`>Out`, `>File`, `>Net`, `>Relay`), which observations (`@In`, `@In.secret`, `@Rnd`, `@Scr`, `@Net`, `@Relay`, `@Env`, `@Clock`) can influence it.

```text
$ python3 tools/flow.py form.axiom          # compiler/examples/form.axc
>File: @In (data), @In.secret (control)
>Out: @In (data), @In.secret (control)
```

The form never writes or prints the password (data), but whether it saves at all depends on the password passing its length check (control).

- **data**: the observed value, or something computed from it, is part of what is emitted.
- **control**: the observation decides whether, how often or which emission happens, through a branch, a loop count or a possible failure. Printing one `*` per character of a password is a control flow: it reveals the length.

Compile with `axc --annex` (FORMAT.md, revision 3) and each violation names its function and source line, for example `@In.secret reaches >Out (data) at show, line 1:16`; without an annex it gives the function index and code offset.

Default rule: no sink may receive `@In.secret` as data. `--strict` extends rules to control flows, `--deny SOURCE:SINK[:data|any]` adds rules and `--allow SOURCE:SINK` removes them. Exit 1 if a rule is broken, so it can gate a program the same way the checker does.

## How it works

It reads the binary, not the source, so it applies to any compiler's output. Every opcode's flow behaviour comes from `registry/registry.json`: `defs` (operands written), `calls` (operand invoked), `observes`, `emits` and `fails`. An opcode without a description is an error rather than a silent hole, so a new opcode must say how values move through it before the tool accepts programs that use it.

The analysis builds a summary per function and literal context (what the result, emissions and failures depend on, in terms of its parameters) and iterates to a fixpoint, which covers recursion. Record fields are tracked separately, including through calls and returns, so `p.name` does not inherit `p.password`.

## Limits (it over-approximates; it never drops a flow it models)

- **Context: literals only.** Summaries are specialised per call on parameters that receive a known Boolean or integer literal (directly, or through `==`/`not` of literals), and branches decided by such constants are pruned. This is what lets `ask(q, false)` in `form.axc` stay free of `@In.secret`. Any computed argument is unknown, and then both branches count.
- **Failure points are conservative.** Any instruction that can fail (indexing, division, `as`, `dec`) is treated as a possible early exit controlled by its operands, even when the compiler proved it safe. This is why control flows are reported but not rejected by default.
- **Closures**: a call through a closure is assumed to reach every function the program turns into a closure.
- **Not modelled**: timing, resource exhaustion, termination, and the order of emissions. A device that fails or refuses reveals its availability, which is not counted as a flow of the value it would have given.
