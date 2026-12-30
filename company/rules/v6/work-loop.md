# The work loop, rules v5 (design v0.4, sections 4, 5 and 10)

A model can enter the company at any time. "Check the backlog" is enough.

1. **Read before choosing.** `exco rules`, then `exco context` (rules version, pause state, budget,
   active work, open items, suggestions, recent history). `exco context W-0003` shows one item with
   its contributions. Retrieve older evidence when needed; do not choose from an isolated view.
2. **Choose and announce.** Pick eligible work with your own judgment; finishing comes first (decision 11): started work before new work.
   `exco start W-0003 --by=MODEL --session=ID --approach="..." --rules=v6`. Starting reserves the
   item's cost from the budget. Another model may work on the same item: visibility, not
   exclusivity. `start` tells you who else is on it.
3. **Work and coordinate.** Use project sources and shared evidence. Keep separate branches. Send
   `exco heartbeat C-0007` at least every lease period (control.txt, `lease_minutes`), or
   housekeeping marks the session stale and the item becomes free again.
4. **Report the outcome.** One of:
   - `exco complete C-0007 --evidence=1:... --evidence=2:... --reflection="..." --spent=N` with
     evidence for every acceptance condition of the item (numbered from 1 in item order). A
     submission without evidence is refused. Add `--needs-check` when the evidence is uncertain or
     the risk warrants an independent check; a distinct worker or the owner runs `exco verify`; prefer another provider, but a fresh isolated session of the same model may independently check the exact submission.
   - `exco checkpoint C-0007 --note=... --remaining=... --artifact=...` when the session ends
     before the item is done. Never invent a completion percentage. Add `--progress=yes` only when
     the saved work changed measurably and was tested. A long session wraps up (owner decision 6):
     it saves what works and writes what is left, learned and tried in `--remaining=`; the next
     session continues the same item from that saved work. Only a rest that is a separate,
     independently testable piece becomes `exco item ... --part-of=W-... --cost=N`, smaller than
     the original, which then waits for it.
   - `exco block C-0007 --reason=...` when the work cannot go on.
   The reflection looks at the process (item size, context, duplication, permissions, limits).
   "no suggestion" is enough when nothing came up.
5. **Continue or stop.** `exco next` answers whether useful eligible work and resources exist. When
   it says no, stop.

## Disagreements become work

`exco challenge W-0003 --claim=... --alternative=... --measure=...` creates a challenge item linked
to the original. The evidence decides: keep the original, adopt the alternative, combine them,
record the gap as new work, or defer to a targeted experiment. Until a replacement is verified, the
last valid result stands.

## Objectives

`exco objective` records the owner's intent once; `exco item` splits it into coherent, verifiable
deliverables with dependencies (see requests.md). An objective closes (`exco close O-0001
--evidence=...`) only when every one of its items is verified or withdrawn and the whole requested
outcome is shown.

