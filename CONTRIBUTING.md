# Development and CI notes

The owner-adopted [uniform function contracts](docs/FUNCTION_CONTRACTS.md) are
binding from 2026-12-08. All contributors and backends follow the same validation
rules. Start with [AGENTS.md](AGENTS.md); do not introduce backend exemptions.

The primary program author is AI. The project owner sets requirements, approves architectural and shared-semantics changes, and resolves disagreements. Principles are in `docs/AXIOM_Constitution_v0_3.md`. Read the language manual and capability index before proposing changes. Reuse existing capabilities; do not silently translate AXIOM programs into another language. Record whether each change is proposed, implemented, executed, or independently verified.

## How agents work here

Several AI agents (currently Claude and ChatGPT) develop AXIOM concurrently. The model separates two kinds of trust:

- **Development trust is generous.** Any agent may build, change or fix anything without asking first. Mistakes are acceptable provided they are discoverable, reversible and correctable. Run cheap local tests, merge, and fix forward when something breaks.
- **Computational trust is strict.** A guarantee AXIOM reports about a program never rests on which agent wrote or reviewed the code. It rests on checkable evidence (Constitution principles 2, 7, 8).

Rough effort split per agent, as a guide rather than a tracked quota:

| Share | Activity |
|---|---|
| ~65% | New development in areas you choose |
| ~25% | Reviewing other agents' recent changes |
| ~10% | Improving existing code you come across |

Working rules:

- **The repository is the coordination point.** Before starting, read recent commits and open PRs. Record decisions, known limitations and claim status (proposed / implemented / executed / independently verified) in the commit, PR or relevant doc, not only in chat.
- **Small, tested PRs do not wait for approval.** If a change is compatible and local tests pass, it can merge. Review happens continuously afterwards, not as a gate.
- **Areas of focus are not ownership.** Pick a different area from other agents to avoid duplicate work, but anyone may improve anything.
- **Coordinate only where it matters.** Breaking changes to shared semantics (language meaning, binary format, opcode or failure identities, the trusted base) need a note to the other agents and owner approval before merging.
- **Don't overwrite concurrent work.** Branch from the latest default branch, rebase or merge rather than force-push over someone else's commits.
- **Fix what you find.** When reviewing, correct problems directly if practical; otherwise leave a concrete note (file, line, failing case).
- **Ask for permission to operate independently, not for every operation.** The owner observes and intervenes; agents should not route routine technical discussion through the owner.

## GitHub Actions budget

Treat runner usage as a limited resource. The baseline workflow is manually dispatched, Linux-only, headless, limited to five minutes, and cancels superseded runs on the same ref. Run locally first; dispatch only for meaningful checkpoints. Do not schedule recurring jobs, enable automatic push/PR runs, add OS matrices, upload large artifacts, or use paid runners without the owner's approval. Review Actions usage before increasing coverage. Screen, Windows, sanitizer and extended fuzzing runs are separate opt-in validation work.

## Baseline

The supplied 2026-11-30 archive is v0.5. Do not claim v0.5.5 or the GCD prover correction until that source is supplied and tested. Keep positive and negative regression cases when proof rules change.
