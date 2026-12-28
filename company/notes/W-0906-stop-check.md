# W-0906 - Stop and check: why the company stopped itself (2026-12-27)

This report is based on /work/in/diagnose.txt (at 2026-12-27T07:25Z), the item records in
/work/in/records/items and company/exco.axc at commit 4c6d39f. The contribution records were not
shipped in this worker pack (/work/in/records has no contributions/), so per-session values of
since(i), waste, fruitless and lastwaste could not be recomputed; what is stated below is what the
packed log lines and item records show.

## What was wrong

In the last 24 hours 144 of 186 cents went to sessions that ended without a result
(diagnose.txt, "cents spent without a result in the last 24 hours, by item and model family"):

  30 cents in 5 sessions: W-0805 deployds
  19 cents in 3 sessions: W-0888 deployds
  18 cents in 2 sessions: W-0523 deployds
  15 cents in 1 sessions: W-0822 gemini
   9 cents in 1 sessions: W-0805 gemini
   7 cents in 1 sessions: W-0906 deployds
   7 cents in 1 sessions: W-0822 deployds
   (the rest are 1-cent refusals on the free providers: W-0832 free1 4/7, inferaft 3/7, ...)

The cause is the company's own cooling rule in company/exco.axc, not one bad provider:

1. A DeepSeek-via-Deploy session on an ordinary item ends after about 3.5-4 minutes with exit 0 and
   a written checkpoint, spending 6-7 cents (worker-deployds-1798356005340683 on W-0906:
   07:20:56Z running, 07:24:36Z session ended exit 0, 07:24:57Z checkpointed, spent 7, reported
   tokens 1,645,846; C-2958 on W-0805: 02:59:10Z running, 03:02:34Z exit 0, spent 6). Because it
   ran under shortmin() (5 min), spent money and reported no progress, attempted() is false and it
   is counted in wasted() but not in fruitless().
2. Ordinary items are never blocked by wasted sessions: cooling() (exco.axc l.264) only requires
   waste >= 3 (l.253), fruitless < 2 (l.221) and last waste under 60 minutes (l.231). An ordinary
   item therefore gets one paid no-result probe per 60 minutes for as long as it stays open, and
   the scheduler passes every 2-3 minutes (every pass at 07:08, 07:11, 07:13, 07:16, 07:18,
   07:20, 07:23 relaunches the eligible work). With several open items (W-0805, W-0822, W-0523,
   W-0832 ...) that is 6-7 cents per item per hour, which is what burns the 100-cent hourly money
   brake and the budget.
3. Provider refusals (exit 1, rate_limit/credits, spent 0) do not cool the item at all because
   waste() needs spent > 0 (l.242), and the free providers are refusing right now (in the last two
   hours: 3 inferaft + 3 free1 rate_limit, openai + claude credits). W-0906 was relaunched six
   times in 12 minutes (07:08:32, 07:10:51, 07:13:12, 07:15:59, 07:18:10, 07:20:37) before the
   sixth try reached a paid provider (deployds) and cost 7 cents. That is the cheapest way yet
   found to convert a stream of free refusals into a paid no-result session.
4. If an item is unblocked, since() (l.196) restarts from the latest unblocked date, so the waste
   counter resets to zero. The Records check unblocked W-0805 at 2026-12-26T20:52Z with "Records
   check: 43 of its 53 sessions were refused by a provider" and W-0822 at 2026-12-25T17:46Z after
   refusals; W-0805 then had 3 paid wastes allowed at once before cooling began. That is why
   W-0805 has the largest share.
5. The stop-check did not hold the rest of the company: while C-2979 was running on W-0906
   (07:20-07:24), the scheduler started C-2980 on W-0822 with deployds at 07:22Z, spending 7
   more cents. Nothing in exco.axc excludes other eligible items when a stop-check (or any
   priority-100 item) is active; gate() only checks workers < maxworkers, and maxworkers 0 (auto)
   gives capacity to all free slots.

## What was changed or left

Made in this session (company/exco.axc and company/tests/workloop.axc): point 5, the stop-check
hold. A new stopchecking(st) returns the id of any open workable item with a scope starting
stop-check:. While one exists, cmd_next only offers that item (prints "held: stop-check W-....
is open; nothing else runs until it finishes") and cmd_start refuses any other item with
"W-0906 is a stop-check: nothing else runs until it finishes". Blocking, finishing, withdrawing
or deferring the stop-check releases the rest; an item waiting on a dependency does not hold.
stopscenario in company/tests/workloop.axc checks the hold, the refusal, a normal stop-check
start, the hold while in progress and the release after block. Rebuilding company/exco.axc and
company/tests/workloop.axc and running the work loop passes 352 of 352 checks.

Left as follow-up work (the follow-up items, which run before other work):

- Paid no-result cooling (points 1-4): make a paid no-result session cool the item at once,
  block an ordinary item after repeated paid no-result sessions, do not reset the waste count
  on an unblock that only follows provider refusals, and/or briefly cool the item on provider
  refusals so six refusals cannot hand it to a paid provider at once; add a workloop scenario.
- host-manager worker pack (not in this pack; needs source:host-manager snapshot): find why the
  DeepSeek-via-Deploy session ends cleanly after about 3m40s with a checkpoint and 1.6M tokens
  instead of finishing or continuing; this is the immediate producer of the 6-7 cent sessions.
## Which work should stay paused

Until the cooling/blocking fix lands, pause paid-provider work (deployds, gemini, and openai/claude
have no credits anyway) on the open items that keep ending without a result: W-0805, W-0822,
W-0523, W-0832 (and the other open build items that got 1-cent refusals: W-0867, W-0884, W-0878,
W-0814). Let maintenance/stop-check run, but only on free providers while they return rate_limit;
if no free provider answers, no session should start and the company should wait for credits or
the fix. W-0888 and its deployds cost are from before it was completed and verified; it is not
work to pause.

## What is still unknown

- The contribution records were not in this pack, so the per-session since/waste/fruitless values
  for W-0805, W-0822, W-0523 and W-0888 could not be recomputed; the explanation above follows
  from the code and the packed item records and log lines, not from recomputation.
- Whether Deploy ends sessions at ~4 minutes on the provider side (like the 5m00s transient in
  C-2916) or the worker prompt lets the model stop and checkpoint after a few tool calls cannot be
  told from the packed evidence; it needs the host-manager source or a live worker log.
