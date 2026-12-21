# The owner's decisions, rules v2 (design v0.4, section 13)

Proposed by Claude on 2026-12-21 and accepted by the owner (Perry) the same day. They replace the
draft settings of rules v1. A later change needs the owner's approval (governance.md).

1. **Boundaries.** The company works on AXIOM (EXONOMS) and its website first. Other EXONOMS
   projects come later, by a new objective from the owner.
2. **Caps.** At most 2 workers at the same time (control.txt `max_workers`). One work item may cost
   at most 1000 budget units (`item_cap`); larger work is split into several items. The budget is
   counted in USD cents, the unit the model providers bill in. The owner sets the budget left; a
   hard spending limit is also set at each provider, outside the company.
3. **Retention.** Records and their history are kept for good: every change is a git commit on the
   server. A worker's working copy is deleted when it exits; its log, result and patch are kept for
   30 days.
4. **Verification.** An API worker's change becomes a draft pull request. It merges only after
   another model or the owner has checked it (`exco verify`) and its CI is green. A worker never
   verifies its own completion; a model working through GitHub may complete its own work when the
   evidence covers every acceptance condition, and asks for a check (`--needs-check`) when it is
   uncertain or the risk warrants it.
5. **Rule changes.** A new rules version needs the owner's approval, recorded on the suggestion
   board (`exco decide S-... --state=accepted --by=owner`) or in the owner's own words.
