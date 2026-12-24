# W-0773 - Why money went to sessions without a result (finding, 2026-12-24)

Of 5331 cents spent in the last 24 hours, 2700 went to sessions that ended without a result
(checkpointed or stale with no measurable progress). /work/in/diagnose.txt lists the spend by item
and model family. Three mechanisms, in order of cost:

1. **A relaunch loop on the recurring upkeep item (W-0054, deployglm: 248 cents in 203 sessions).**
   The no-progress block rule (2 worker sessions in a row without measurable progress -> the item is
   blocked) deliberately exempts recurring items since 2026-12-23, when a blocked upkeep item went
   dark for 20 hours. While the GLM provider kept failing (W-0054's priority_reason, 2026-12-24:
   "208 of 210 sessions made no progress ... outages persist"), W-0054 stayed open and eligible and
   was relaunched on every scheduler pass. Provider-refused sessions (`--unavailable`) do not count
   toward the block by design (S-0057), so nothing ever stopped the loop; each dead session still
   cost about 1.2 cents. Records: records/items/W-0054.txt (priority_reason, blocked/unblocked
   lines), company/exco.axc cmd_checkpoint (the `len(c.get(i, "recurs")) < 1` exemption).

2. **Plan-only checkpoints by the GLM flash model (deployglm).** Two sessions on W-0754 (C-2522 at
   08:15Z, C-2526 at 08:22Z, diagnose.txt) each ran 4-6 minutes, exited 0 and left byte-identical
   checkpoint notes that only restate the item's plan ("Starting W-0754 ... reading docs/AI_GUIDE.md
   ... then writing ... verifying ..."). The worker pack's mandated first command writes exactly
   such a note (result.txt, outcome: checkpoint, "a note of what you are about to do"), and
   glm-5.3-flash stops after it: the mandated first write reads to the small model as the session's
   deliverable. These sessions do count as no-progress attempts (spent > 0, >= 5 min), so two in a
   row blocks an ordinary item; the waste is about 2 sessions per block episode, repeated after each
   review-unblock (W-0526's review: "two transient HTTP 500 unavailable sessions and two 3-4 minute
   no-change checkpoints").

3. **Read-only sessions on large compiler items (deployds, about 659 cents across W-0471, W-0480,
   W-0455, W-0450, W-0443, W-0460, W-0508, W-0233, W-0584, ...).** The item records' own reviews
   repeat the same diagnosis: sessions "spent their whole budget reading/mapping and never edited
   one line" (W-0471: 12 sessions, 55 cents, 0 source lines; W-0455: three sessions each spent the
   whole budget reading the 1251-line file). A bounded 10-15-minute session cannot both survey a
   1000+-line compiler file and edit it; the block -> review -> unblock cycle then resells the same
   item several times (9-15 no-progress sessions per item in a day).

## Fix made (this change)

Block-exempt recurring items now probe at most once per hour while their recent sessions keep
ending without measurable progress. `cooling()` (company/exco.axc) counts real no-progress attempts
and provider refusals since the item's last measurable progress; `exco next` leaves a cooling item
out of the eligible list, `exco start` refuses it with the reason, and `exco context W-...` shows
it. Any measurable progress makes the item eligible again immediately, so upkeep resumes as soon as
one session succeeds - the 12-23 anti-darkness intent is preserved without the storm. Verified by
the company workloop suite on the rebuilt exco: **283 passed, 0 failed**, including the four new
coolingscenario checks (storm not offered, start refused with the reason, offered again after the
probe window, refused starts write no contribution).

Effect on the W-0054 storm: at most one probe launch per hour (about 24/day) instead of 203/day
while the provider keeps failing, and zero change to ordinary items.

## Left as follow-ups

- **Worker-pack text** (host-manager worker.sh; needs the reviewed snapshot 0f3e704): state that the
  first result.txt write is not the session's end; a checkpoint note that only restates the plan is
  no progress; for large-file items, make the first edit (or checkpoint what blocks it) before the
  session's midpoint.
- **Extend the cooling guard to provider-refusal storms on ordinary items** (S-0057 exempts
  `--unavailable` sessions from the block, so an all-outage item can still relaunch unboundedly).
- **Split the read-only-storm items** (W-0471 and friends) into first-edit-sized parts; their own
  reviews already prescribe this.

Note: W-0766 (S-0081) counts "outcome none" sessions separately in context/scoring - complementary
to this fix (counting versus pacing), no overlap.
