# Turning a request into an objective, rules v4 (design v0.4, section 3)

The owner describes the outcome once, even when it is too large for one session. Do not reduce it
to the first small change you can implement.

1. **Capture the objective.** `exco objective --title=... --outcome="the owner's words"` with
   `--constraint=`, `--accept=` (what shows the whole outcome) and `--question=` for unanswered
   questions. Ask the owner only when an ambiguity changes the goal or is outside delegated
   authority.
2. **Decompose.** Inspect the project and current activity first. Create coherent, verifiable
   deliverables, not arbitrary tiny tasks or a fixed human planning sequence:
   `exco item --objective=O-0001 --title=... --intent=... --accept=... --depends=W-... --cost=N`.
   Items without dependencies can proceed in parallel.
3. **Publish.** Every item names its objective. Incomplete and blocked work stays visible. A model
   may add missing items when evidence shows them, keeping the objective.
4. **Execute and verify** through the work loop (work-loop.md).
5. **Integrate and close.** The objective stays open until the complete requested outcome,
   integration included, has been demonstrated.

