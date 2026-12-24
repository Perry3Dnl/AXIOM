# How often independent checks caught bad work

Measured from the company record pack `/work/in/records` (item, objective and suggestion records as of
2026-12-24T11:50Z; AXIOM base commit `1714ddeeb087bf94b65664d6853b6082ae5751e4`). Every number below says
how it was counted. Nothing here is an estimate; where the records cannot answer a question, the file says
so instead of guessing.

The pack holds 790 item records (created 2026-12-21T11:49Z to 2026-12-24T11:49Z), 10 objective records and
95 suggestion records. It holds **no contribution records**: `company/records/contributions` contains only
`README.md` in the repository at this commit, and the pack has no `contributions/` directory. That gap has
one concrete effect (section 4) and is stated wherever it matters.

## 1. How many independent checks ran

A check is the `check:` field that `exco verify` appends to an item: `check: <time> <by> <pass|fail>: <evidence>`.

| count | value | how it was counted |
|---|---|---|
| check records | 151 | `grep -h '^check:' items/*.txt \| wc -l` |
| distinct items checked | 135 | `grep -l '^check:' items/*.txt \| wc -l` |
| checks naming a verification contribution and its candidate (`C-A checking C-B`) | 149 | `grep -h '^check:' items/*.txt \| grep -c 'checking C-'` |
| checks with no contribution pair (by `claude`, 2026-12-21, W-0003 and W-0004) | 2 | the two remaining records |
| distinct verifier identities (`--by`) | 150 | third field of every check record, `sort -u` (only `claude` appears twice) |
| checks run through a dedicated verification item | 149 of 149 | every pair `C-A checking C-B` on item `W` matches an item carrying `scope: verification-for:W:C-B`; 172 such scope links exist in the records |

Coverage of the work: 496 items are `state: verified`, of which 129 carry a passing check record, so 367
verified items were completed without an independent check (the owner's 2026-12-22 clarification allows a
model working through GitHub to complete its own work when the evidence covers every acceptance condition).
23 items were `state: awaiting_verification` at the snapshot: submitted with `--needs-check`, not yet checked.

## 2. How many passed or failed

| verdict | records | share | how it was counted |
|---|---|---|---|
| pass | 129 | 85.4% | `grep -h '^check:' items/*.txt \| awk '{print $4}' \| sort \| uniq -c` |
| fail | 22 | 14.6% | same |

By item: 13 items carry at least one fail record (6 fail-only, 7 that also have a later pass), 122 items carry
pass records only. Of the 13 fail-checked items, 7 were later reworked and passed (each has a pass record with
a later timestamp than its last fail; e.g. W-0467 fail 14:10Z, fail 14:42Z, pass 14:59Z, all on 2026-12-23).
The other 6 were still failing at the snapshot: W-0108, W-0722 and W-0054 `awaiting_verification`, W-0091 and
W-0442 `blocked`, W-0233 `deferred`. Counting method: `grep -l '^check:.* fail:' items/*.txt`, then compare the
timestamps of every check record on each of those files.

So one independent check in seven ended in a demonstrated discrepancy, and every one of those failed
submissions was either reworked to a pass (7) or stopped (6) rather than merged.

## 3. Checks by verifier family

Family = `family(by)` as `company/exco.axc` defines it: `worker-<family>-<epoch>` gives the token before the
next dash, `gpt` counts as `openai`, and `claude` / `worker-claude-*` count as `claude`.

| verifier family | checks | pass | fail | fail rate | how it was counted |
|---|---|---|---|---|---|
| deployds | 125 | 105 | 20 | 16.0% | `grep -h '^check:' items/*.txt \| awk '{print $3, $4}' \| sort \| uniq -c` |
| deployglm | 10 | 10 | 0 | 0% | same |
| cursor | 10 | 9 | 1 | 10.0% | same |
| openai | 4 | 3 | 1 | 25.0% | same |
| claude | 2 | 2 | 0 | 0% | same |

The `claude` checks are the two 2026-12-21 records written before verification ran as separate items. The
rest are worker sessions. The non-`deployds` counts are small (4 to 10 checks), so their fail rates carry
little weight on their own.

## 4. Same-family versus cross-family checks: why this pack cannot compare them

It cannot be computed from `/work/in/records`, and the reason is a missing record, not a missing effort.

A check record names the **verifier** (`--by`, e.g. `worker-deployds-1798032388053824`) and the **checked
contribution** (`C-B` in `C-A checking C-B`; the item also stores it as `verified_by: C-B`). The verifier's
family is therefore known. The **author** of `C-B` is not: the model and identity that produced a contribution
live in its own contribution record (`company/records/contributions/C-B.txt`, fields `by:` and `model:`).
Those records are kept on the company server and are not in this pack, and item records never restate the
author of the checked contribution. Without the author, `family(author) == family(verifier)` cannot be
decided for any of the 151 checks.

What these records do establish about the mechanism:

- All 149 paired checks went through a dedicated verification item (`scope: verification-for:W-XXXX:C-YYYY`,
  one per check). `company/exco.axc` (`cmd_verify`) refuses a check from the author's own family unless the
  checker is a distinct worker actively holding exactly that `verification-for` link, so the same-family cases
  are contained in this same 149 and cannot be separated by scope alone.
- 2 checks were run by `claude` rather than a worker session (2026-12-21); `claude` is not the author's family
  for work submitted by a worker, but of the two items involved (W-0003, W-0004) neither shows an author in
  this pack either.

Exact procedure to produce the comparison once contribution records are available (no run has been made, so
no number is claimed): for each check record take the verifier from field 3 and `B` from `checking C-B`, read
`by:` of `contributions/C-B.txt`, compare `family(by of C-B)` with `family(verifier)`, and tabulate pass/fail
and the section 5 follow-ups in the same-family and cross-family groups. Every input of that join except the
contribution files is present and counted above.

## 5. How often a checked item later failed its merge checks or was carried over

Two kinds of follow-up item name an earlier item in their title: `Make the checks of W-XXXX pass (pull
request N)` (the pull request's CI checks failed) and `Carry W-XXXX over onto AXIOM main (merge conflict)`.

| count | value | how it was counted |
|---|---|---|
| "Make the checks of W-XXXX pass" items (distinct pull requests 316, 325, 358, 371, 375, 384, 404, 405, 411, 414) | 10 | titles matching `^title: Make the checks of`, pull request numbers `sort -u` |
| "Carry W-XXXX over onto AXIOM main (merge conflict)" items | 27 | titles matching `^title: Carry W-[0-9]+ over onto AXIOM main` |
| distinct items those 37 follow-ups point at | 37 | `W-XXXX` in the title, `sort -u` |
| targets with a passing check **before** the follow-up was created | 32 of 37 | compare the target's check timestamps with the follow-up's `created:` time |
| targets whose completion had no check record (`Review blocked work W-XXXX` items: W-0553, W-0582, W-0589, W-0606, W-0635) | 5 of 37 | those five records contain no `check:` line |

Split of the 32 checked-then-reworked targets: 9 of the 10 CI-failure targets and 23 of the 27 carry-over
targets.

Rates for the checked work (denominators stated):

- Of the 129 items whose check passed, **32 (24.8%)** later needed a follow-up: **9 (7.0%)** because the pull
  request's CI checks failed, **23 (17.8%)** because the pull request could not be merged and the work was
  carried over.
- Of the 151 verified items that have a `pr_state` (126 merged, 24 closed, 1 open), **32 (21.2%)** needed such
  a follow-up.
- 12 of the 37 targets are themselves follow-up items: the rework chains run more than one deep, e.g.
  W-0478 → W-0621 → W-0663 and W-0514 → W-0676 → W-0695 (each title names the previous item).
- One carry-over submission was caught by its own independent check: W-0722 `Carry W-0280 over onto AXIOM main
  (merge conflict)` received `fail` from a worker check on 2026-12-23 and is `awaiting_verification` at the
  snapshot.

So a passing independent check did not make a submission merge-clean: about a quarter of checked work came
back once more, most often for a merge conflict rather than for failed CI.

## 6. What these numbers do not show

- They do not measure bad work that escaped. The 367 verified items with no check record were never
  independently checked, and the records hold no later evidence that would reveal wrong work inside them.
- A `fail` is a verifier's judgement recorded with evidence; it is not an error rate per model, because the
  work each family was given is not comparable and the family counts are uneven (125 vs 4).
- The snapshot is three days of history (2026-12-21 to 2026-12-24) and the population is small: 151 checks,
  13 items fail-checked.
- Cost and duration per check cannot be given: contributions (`spent`, `reported_tokens`, session times) are
  the records that hold them and they are not in this pack.
