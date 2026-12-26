# W-0888 - Stop and check: where the no-result money went (2026-12-26)

## What was wrong

Of 196 cents spent in the last 24 hours, 132 went to sessions that ended without a result. Paid
sessions are the bulk of it: /work/in/diagnose.txt lists 38 cents in 6 deployds sessions on W-0805,
28 in 3 on W-0523, 19 in 3 on W-0888 itself, 15 in 2 deployds plus 15 in 1 gemini on W-0822, 9 in
1 gemini on W-0805 and 7 in 1 on W-0873; the remaining ~36 cents are ~46 ~1-cent free/inferaft
refusals (W-0832 alone: 12 cents in 16 sessions). Two mechanisms kept this going:

1. **The stop-check item itself is an example.** W-0888 had 9 sessions in 18:27-18:42: 7 were
   provider refusals (inferaft x3, free1 x2, claude, openai; 4 cents) and 3 later deployds sessions
   each checkpointed after about 5 minutes for 6-7 cents. The item was relaunched within two
   minutes each time because the failures were marked `--unavailable=transient`.
2. **A paid 5-minute refusal was invisible to the waste cooling.** In `company/exco.axc`,
   `attempted(k)` was true for any session with `spent > 0` and duration >= 5 minutes, while
   `fruitless()` drops sessions carrying `--unavailable` and `wasted()` is `not attempted and
   spent > 0`. So a session such as W-0805 C-2916 (deployds, 20:39:32-20:44:32, 5m00s, exit 1,
   spent 6, `provider: transient`) was neither a no-progress attempt nor wasted: it did not block
   the item and did not reset or start its 60-minute cooling window. W-0805 was started again
   two minutes later (C-2919).
3. **The recurring Records check kept unblocking blocked items on refusal counts.**
   `/work/in/records/items/W-0805.txt` shows four automatic unblocks on "N of its M sessions were
   refused by a provider, so the work itself was not tried enough": 24 of 28 (12-25T07:14Z),
   27 of 33 (12-25T19:31Z), 36 of 44 (12-26T08:17Z) and 43 of 53 (12-26T20:52Z). Each `unblocked:`
   line resets `since(i)` in exco.axc, which wipes the fruitless/waste counters, so the item is
   probed again. Those counts include sessions that spent money (W-0805 gemini 9 cents, deployds
   transient 6 cents), so "the work itself was not tried enough" is not true for W-0805. The
   unblock logic lives in the host-manager worker pack, not in this repository snapshot.

## What changed and what is left

Changed here: `attempted(k)` in `company/exco.axc` now also requires no `--unavailable` marker, so
a paid provider-refused session of any length is not a work attempt and is counted as wasted; three
of them cool an ordinary item for 60 minutes like any other paid checkpoint. A regression scenario
was added to `company/tests/workloop.axc` (W-0003: three 6-minute checkpoints, spent=6,
`--unavailable=transient`). The work loop passes 347 of 347 checks with the fix and fails exactly
that new check (346 passed, 1 failed) with the unfixed HEAD exco.

Left as follow-up task 1: in the host-manager worker pack, the recurring Records check should
count only zero-spend refusals and must not unblock an item that has a real no-progress attempt
or paid waste since its last block. It needs the reviewed host-manager source snapshot.

## What should stay paused

W-0805, W-0523 and W-0822 are the worst: blocked items whose real attempts already ended without
measurable progress and whose recent sessions were mostly paid deployds/gemini failures or
provider refusals. They should stay blocked and get no paid deployds/gemini dispatch, and no
automatic unblock on refusal counts, until a reviewer reads them. More generally, any blocked item
whose last non-refused attempts ended without progress should stay blocked; while the free
providers are rate-limited and paid ones exhausted, only a slow probe (one an hour) should touch
such items, and during a stop-check only the stop-check item runs.

## Still unknown

Per-contribution records are not in `/work/in/records`, so the exact unavailable/spent/progress
fields of W-0805's earlier sessions could not be read directly; the host-manager worker pack that
marks a deployds session `transient` at exactly 5m00s and computes "N of M sessions were refused
by a provider" is not in this repository snapshot, so why that provider dies at 5 minutes is not
determined.
