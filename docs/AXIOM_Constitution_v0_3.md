# AXIOM Constitution v0.3 (draft)

Status: **draft for owner approval**. Date: 2026-12-01.
Supersedes: Constitution v0.2 (see "Source of v0.2" below).
Authors: drafted by Claude from the Claude / ChatGPT discussion of 2026-12-01, reconciled against the principles recorded in this repository. Approval of architectural principles rests with the project owner.

## Identity

AXIOM is an AI-native computational language designed to make the correctness of a computation independent of the intelligence, identity and trustworthiness of its author.

Its primary objective is not necessarily to make AI better at programming, but to make AI-generated programs require less implicit trust. The earlier motivation (avoiding repeated implementation work, and a representation efficient for AI generation and machine execution) remains a goal, but is now secondary to that objective. See conflict C1.

Defining principle: **there is no way to tell the checker "trust me".**

## Source of v0.2

The text of Constitution v0.2 is referenced by `docs/AXIOM_Language_Manual_v0_5.md` but is **not present** in this repository or in the project's uploaded bundle. This draft therefore reconciles against the principles v0.2-era documents actually record:

- `README.md` → "Design principles" (cited as **R**)
- `docs/AXIOM_Development_Document_v0_1.txt` → "Design commitments" and adopted rules (cited as **D**)
- `docs/AXIOM_Language_Manual_v0_5.md` → preamble and §0 (cited as **M**)
- `CONTRIBUTING.md` (cited as **C**)

If the v0.2 text is supplied, it must be diffed against this document before v0.3 is adopted. Any v0.2 principle missing here should be treated as an omission, not a deliberate removal.

---

## Part I. Trust and verification (new in v0.3)

1. **Intelligence does not confer trustworthiness.**
2. **Computational guarantees must be independently checkable.**
3. **Assumptions must be explicit, distinguishable and propagated.**
   Any future assumption budget constrains the *actual assumptions*, not merely their count: one broad assumption can introduce more trust than ten narrow ones.
4. **Every operation must have defined semantics and modeled failure conditions.**
   Subsumes D "numeric operation identities have precise semantics", D "unsupported capabilities must be detected rather than silently misinterpreted", and M "arithmetic is exact and never wraps".
5. **Effects, nondeterminism and authority must not be hidden.**
   Subsumes M "failures F and effects E are part of the type" and the explicit `Rnd` / `In` devices.
6. **Established guarantees must never be silently weakened.**
   Subsumes D "a permanent ID's existing meaning remains stable".
7. **Computational correctness must be independent of the generating agent.**
8. **Tests, proofs, assumptions and authorization are distinct forms of evidence.**
   This is a separate axis from claim status (Principle 18): a claim can be *executed* on the evidence of a test without being *proved*.
9. **Extensions must not silently enlarge the trusted foundation.** See conflict C2.
10. **Readability and efficiency must not compromise unambiguous semantics.**
11. **Complexity must justify itself through demonstrated usefulness.**
    Subsumes D "do not introduce schedules, wrappers, loops or functions unless the requested behavior requires them" and D "no redundant wrappers, aliases or forwarding chains".
12. **There is no unchecked escape hatch.** See conflict C2.
13. **The canonical form defines the computational meaning; all other representations are views of it.**
    Content addressing (if adopted) eliminates identical canonical definitions, not independently developed implementations that happen to perform the same computation. See conflict C3.

## Part II. Carried forward from v0.2-era documents

These hold under v0.3 and are not covered by Part I.

14. **Express behavior directly in AXIOM; do not silently substitute another language.** (R, D, C)
    Native C in adapters and runtime infrastructure is maintenance of the platform, not an authoring path for AXIOM programs.
15. **Eliminate unnecessary computation, reuse existing capabilities, compose them, and only then propose new general-purpose capabilities.** (R, D) A capability is referenced directly where it is defined. (D)
16. **Separate semantic meaning from execution scheduling and physical cost.** (R, M §0) Canonical order defines outcomes only, never a schedule; any physical schedule with the same outcome and effect sequence is legal.
17. **Keep platform-specific implementation inside native adapters.** (R, D) Platform implementations preserve AXIOM semantics.
18. **Distinguish proposed, implemented, executed and independently verified claims.** (R, C)
19. **Meaning is derivable by reading; no execution is required to establish it.** (M) Consistent with Principles 2 and 13.
20. **Efficiency claims require measurement.** (D) Program size, model tokens, generation latency, repair rate, execution time and memory overhead are separate measurements; none is established until measured against a meaningful baseline.
21. **The design retains the freedom to change when evidence disagrees with a proposal.** (D)

## Part III. Conflicts and open tensions

None of these are silently resolved. Each needs an owner decision or a recorded engineering resolution.

**C1. Primary purpose has shifted.** R and D state AXIOM's purpose as an efficient representation for AI authors, originally an AI trained specifically on AXIOM. v0.3 makes trust reduction the primary objective. The two are compatible, but where they trade off (e.g. a compact encoding that is harder to check), v0.3 ranks checkability first. *Owner decision:* confirm this ordering.

**C2. Native adapters versus "no unchecked escape hatch".** Today the C engine, host calls and adapters are trusted, unchecked code, and D explicitly says failure containment "is not a guarantee against arbitrary native runtime bugs". Principle 12 read literally forbids this. *Proposed resolution:* native adapters and host services form the **declared trusted base**. They must be enumerated, versioned and each tied to the contract it claims to implement (Principle 9); a program's guarantees are stated *relative to* that declared base. An undeclared native path is an escape hatch and is forbidden. Shrinking the trusted base is a long-term goal, not a precondition.

**C3. Which representation is canonical?** D says human-readable source is not required in the execution path; the manual treats AXIOM-C text as the working notation; binary format 2 is what the engine runs. Principle 13 requires exactly one canonical form. *Open:* which one, and whether the current binary format is complete enough to carry exported semantic signatures (development stage 2). Until decided, the AXIOM-C compiler output is treated as a view whose fidelity is a checkable claim, not an assumption.

**C4. The manual currently defines meaning in prose.** M: "It defines meaning." Principle 2 requires guarantees to be checkable by something other than the author's reading. Prose semantics are acceptable as a specification, but each guarantee the checker reports must eventually be backed by a certificate or a check independent of the prose (development stages 1 and 3).

**C5. Human review role.** C says human reviewers define requirements, review contracts and verify evidence. The agreed agent development model (see `CONTRIBUTING.md`) lets agents merge small tested changes without prior human or agent approval. *Resolution:* this concerns **development trust**, not computational trust. The owner still approves architectural and shared-semantics changes and resolves disagreements; computational guarantees never rest on who reviewed the code.

## Part IV. Research directions (not commitments)

Content-addressed capabilities, structural program construction, assumption budgets and autonomous language extension remain research directions, not implementation commitments.

## Proposed development sequence

| Stage | Objective |
|---|---|
| 0 | Independently audit the existing checker's claims and implementation |
| 1 | Introduce independently checkable certificates for existing linear facts |
| 2 | Establish complete exported semantic signatures |
| 3 | Introduce structured proof obligations and independent verification tests |
| 4 | Cross-model collaborative modification benchmark |
| 5 | Cross-model code generation benchmark |
| 6 | Evaluate evidence and reconsider the architectural direction |

Stages run alongside ordinary development under the model in `CONTRIBUTING.md`; they are not gates that stop other work.
