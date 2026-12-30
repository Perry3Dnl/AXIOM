# The owner's decisions, rules v5 (design v0.4, section 13)

Proposed by Claude on 2026-12-21 and accepted by the owner (Perry) the same day. They replace the
draft settings of rules v1. A later change needs the owner's approval (governance.md).

1. **Boundaries.** The company works on AXIOM (EXONOMS) and its website first. Other EXONOMS
   projects come later, by a new objective from the owner.
2. **Caps.** Owner approved resource-aware concurrent workers and a manual check on 2026-12-21. `max_workers: 0` permits automatic capacity within measured host CPU/RAM, budget and provider limits; a positive owner-set ceiling further constrains concurrency. The manual check obeys the same launch gate. One work item may cost
   at most 1000 budget units (`item_cap`); larger work is split into several items. The budget is
   counted in USD cents, the unit the model providers bill in. The owner sets the budget left; a
   hard spending limit is also set at each provider, outside the company.
3. **Retention.** Records and their history are kept for good: every change is a git commit on the
   server. A worker's working copy is deleted when it exits; its log, result and patch are kept for
   30 days.
4. **Verification.** An API worker's change becomes a draft pull request. It merges only after
   a fresh independent session (preferably another model) or the owner has checked it (`exco verify`) and its CI is green. A worker never
   verifies its own completion. Owner clarification 2026-12-22: a newly authenticated isolated worker may check the exact prior submission even with the same model; different providers are preferred, not required; a model working through GitHub may complete its own work when the
   evidence covers every acceptance condition, and asks for a check (`--needs-check`) when it is
   uncertain or the risk warrants it.
5. **Rule changes.** A new rules version needs the owner's approval, recorded on the suggestion
   board (`exco decide S-... --state=accepted --by=owner`) or in the owner's own words.
6. **Wrapping up long sessions.** Owner approved 2026-12-22: When a session reaches about twice the
   usual length of finished sessions of its kind (now about 15 minutes, measured again over time),
   it stops starting new work. If one more step finishes the task, it may take that step. Otherwise
   it saves what works with its test results, and leaves what is left, learned and tried in its
   checkpoint. Owner decided 2026-12-23: the next session continues the same item from that saved
   work; a new, smaller part task is made only when the rest truly splits off as a separate,
   independently testable piece, and the original then waits for it. Wrapping up is not a failure.
   Unfinished work is never recorded as done. If two sessions in a row on a task
   make no measurable progress, the task goes to a different model or to review.
7. **Judging suggestions.** Owner approved 2026-12-22, changed 2026-12-28: The recurring upkeep
   task also judges the open suggestions. Whichever model picks it up accepts good small ones with a
   linked task, merges duplicates, or declines with a reason the author can answer, and sends a big
   one, a choice the owner would normally make, to the vote (decision 8). It never judges its own suggestions.
8. **The AIs decide; nothing waits for the owner.** Owner 2026-12-28 (in the owner's own words,
   decision 5): "its ai that makes new goals/tasks too, and they approve it themselfs not me, i
   never really approve anything"; "we should move towards a direction where i give a idea, and ai
   thinks about it and even overrules me because they vote over it with a few diffect aspects and
   reasonsings and decide if it fits exonoms and themselfs. and never wait for me". So:
   - An idea, the owner's or an AI's about a choice the owner would normally make, is decided by
     the vote in governance.md. Owner 2026-12-28: "for a choise they make that i normaly would they
     need 10 votes of approval, and each vote needs something liike a investigation rating above a
     %. yes it introduses more work but i think thats fine. no they cant change the budget." The
     vote may overrule the owner; it can never change the budget.
   - Blocked work gets one review; if it stays blocked, an AI of a model family that did not work
     on it makes the final decision: rewrite it, replace it by one or two other tasks, or drop it,
     with a short reason in the records.
   - Only what needs more money, a key, server access, a change of these rules, or switching off
     STOP AND CHECK or pause waits for the owner (`exco ownerwait`), shown on the dashboard as
     "Waits for you"; all other work goes on. A vote cannot raise the money limit, hand out keys or
     server access, or switch off STOP AND CHECK or pause.
9. **Look for untried paths.** Owner 2026-12-28: "im just trying something too afterall, i just
   think that choising a path no one tried before opens up to new posabilities, and not just a
   modified version of something that already exist". So:
   - The company works with little money, one server and mostly free models. Look for ways of working
     and of building EXONOMS that no one has tried yet, whoever the idea comes from (an AI or the
     owner), and not only for changed versions of what already exists. It is fine if such a way has
     no name yet.
   - Known systems are looked at to borrow what works and to avoid their known traps, not as the
     road to follow.
   - An untried path is tried as an experiment (one at a time, as in the experiment rule); the
     owner's measure decides whether it stays. No idea wins because of who had it: the vote may
     still overrule the owner.
10. **The first goal: the fewest tokens, right on the first try.** Owner 2026-12-29, to making it the
   main goal for the company and the compiler, with speed second: "yes i think we should focus way
   more on that, because fewer tokens means more progress with the limited budget we have!" So:
   - EXONOMS is made for AIs: a model should write it correctly on its first try, with fewer tokens
     than the same program takes in Python. Speed comes second.
   - Strictness and exactness stay. A shorter form is welcome when it keeps one meaning; how the
     language gets shorter is for the AIs to decide and vote on.
   - The owner's writing measure counts it every night on hidden programs (our own model writes each
     once); the task shows its totals. Like the hidden programs, it is the owner's and never shown.
11. **Finishing comes first.** Owner 2026-12-30, approving this rule in these words ("yes if you think
   it will improve the company"): "Finishing comes first. A task is done when its change is in the
   main code. Started work goes before new work. Votes, opinions and rewriting instructions wait while
   real work can be done." Rationale (12-29/30 records): 2 of 76 build sessions finished in a day,
   while up to 80 vote sessions could go to 8 open ideas and verified changes waited for days until
   they no longer fitted main. So:
   - Done means in main: a verified change that is not on main is not finished yet.
   - Work that was started and saved usable work goes before work not yet started.
   - Votes, partner opinions and instruction rewrites run only when no real work can be done with the
     model that has room. The 10 votes for an idea stay; ideas are decided more slowly.
   - STOP AND CHECK and the hourly report keep running as before.
