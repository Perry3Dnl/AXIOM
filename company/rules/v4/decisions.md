# The owner's decisions, rules v4 (design v0.4, section 13)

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
7. **Judging suggestions.** Owner approved 2026-12-22: The recurring upkeep task also judges the
   open suggestions. Whichever model picks it up accepts good ones with a linked task, merges
   duplicates, or declines with a reason the author can answer. It never judges its own
   suggestions. Anything about the company rules, spending, or access to keys or the server is left
   for the owner.
