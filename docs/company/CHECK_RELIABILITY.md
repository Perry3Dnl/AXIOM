# Check reliability in the EXONOMS company records

Evidence for the owner's research credit applications, taken only from the company records
supplied to this worker in `/work/in/records`. Every number below is a count from those record
files, with the counting rule beside it. No causal or quality claim is made beyond the recorded
fields.

## 0. Snapshot counted

The records pack copied to this worker at 2026-12-24T12:24Z contains:

- 794 item files (`items/W-*.txt`), 11 objectives (`objectives/O-*.txt`), 95 suggestions
  (`suggestions/S-*.txt`);
- no contributions records: `contributions/` is not in the pack (the repository copy
  `company/records/contributions/` holds only `README.md`);
- newest item created: 2026-12-24T12:14Z (`W-0794`);
- newest check record: 2026-12-24T12:08Z.

Records are appended as the company runs, so every count is "as of this pack". To compare with a
later pack, filter to this anchor first: item files created at or before 2026-12-24T12:14Z and
`check:` lines with timestamp at or before 2026-12-24T12:08Z. Every one of the 794 item files in
this pack is at or before that item anchor, and no check line is later than 12:08Z. (Item files
are mutable: new `check:` lines are added to existing item files, so filter check lines by their
own timestamp.)

## 1. What a check record is, and how results are counted

`exco verify` writes one `check:` line into the checked item's record file
(`company/exco.axc`, `cmd_verify`). Its shape is:

```
check: <timestamp> <verifier> pass:|fail: <evidence>
check: <timestamp> <verifier> pass:|fail: C-<verifier contribution> checking C-<checked contribution>: <evidence>
```

The result is field 4 with the colon removed (`pass`/`fail`). Evidence prose can contain the words
` fail:` or `checking C-`; count the result only from field 4. For illustration, in this pack
`grep -h '^check:' items/W-*.txt | grep -c ' fail:'` returns 24 and
`grep -l '^check:.* fail:' items/W-*.txt | wc -l` returns 15, while field-4 counting gives 23
failed checks on 14 items. The paired form is recognised by `$6 == "checking"` and `$5 ~ /^C-/`.

Counting rule for independent checks: one `check:` line = one recorded check; each paired check is
a check of contribution `C-B` by a separate verifier contribution `C-A`.

## 2. Counts of checks

| Count | Number | Method |
|---|---:|---|
| Check records | 153 | `grep -h '^check:' /work/in/records/items/W-*.txt \| wc -l` |
| Passed | 130 (85.0%) | field 4 of every `check:` line (`awk '{r=$4; sub(/:$/,"",r); print r}' \| sort \| uniq -c`) |
| Failed | 23 (15.0%) | same |
| Items with at least one check | 137 of 794 (17.3%) | `grep -l '^check:' items/W-*.txt \| wc -l` |
| Items with one check | 127 | count `check:` lines per item file |
| Items with more than one check | 10 | W-0054 (2), W-0228 (2), W-0233 (4), W-0402 (2), W-0441 (2), W-0442 (5), W-0467 (3), W-0483 (2), W-0485 (2), W-0591 (2) |
| Distinct verifier identities | 152 | `awk '{print $3}' \| sort -u \| wc -l` |
| Distinct `worker-*` verifier identities | 151 for 151 worker checks (each once) | every `worker-*` identity appears on exactly one `check:` line |
| Legacy checks by `claude` | 2 | both 2026-12-21T18:18Z, on W-0003 and W-0004, both pass, no contribution ids |
| Paired checks `C-A checking C-B` | 151 | `$6 == "checking" && $5 ~ /^C-/` |
| Distinct verifier contributions C-A | 151 | one per paired check |
| Distinct checked contributions C-B | 151 | one per paired check |
| Paired checks where C-A = any C-B | 0 | no verifier contribution id equals any checked contribution id |

Checks by day and result (UTC date of the check timestamp):

| Day | pass | fail |
|---|---:|---:|
| 2026-12-21 | 2 | 0 |
| 2026-12-22 | 16 | 2 |
| 2026-12-23 | 102 | 18 |
| 2026-12-24 | 10 | 3 |

Verifier families, using the rule in `company/exco.axc` `family()` (strip a leading `worker-`,
take the token before the first `-`, map `gpt` and `codex` to `openai`):

| Verifier family | checks | pass | fail |
|---|---:|---:|---:|
| deployds | 127 | 106 | 21 |
| deployglm | 10 | 10 | 0 |
| cursor | 10 | 9 | 1 |
| openai | 4 | 3 | 1 |
| claude | 2 | 2 | 0 |

### Verification items (`scope: verification-for:W-XXXX:C-YYYY`)

- 174 items carry a `scope: verification-for:W-XXXX:C-YYYY` link (all 174 C ids distinct).
- 151 of those links name a C id that is the checked C-B of a completed paired check. 150 of the
  174 verification items are in state `verified`; one of the 151 matched links belongs to
  `W-0720` (link `W-0601:C-2237`), which is `deferred` although C-2237 has a pass check
  `C-2261 checking C-2237`.
- The other 23 links (their 23 verification items: 9 `blocked`, 6 `deferred`, 8 with no `state`
  field) have no recorded check of that C-B. In each of these links the `W-XXXX` is one of the 23
  items currently in `state: awaiting_verification`; the link C id matches the `verified_by`
  contribution of that awaiting item.

## 3. Checks that failed, and what happened next

23 failed checks fall on 14 distinct items (10.2% of the 137 checked items).

| Item | Failed checks | Pass checks | Current state | First fail | Last pass |
|---|---:|---:|---|---|---|
| W-0054 | 2 | 0 | awaiting_verification | 2026-12-23T14:47Z | |
| W-0091 | 1 | 0 | blocked | 2026-12-22T10:01Z | |
| W-0108 | 1 | 0 | awaiting_verification | 2026-12-22T18:30Z | |
| W-0228 | 1 | 1 | verified | 2026-12-23T19:22Z | 2026-12-23T20:01Z |
| W-0233 | 4 | 0 | deferred | 2026-12-23T09:40Z | |
| W-0402 | 1 | 1 | verified | 2026-12-23T17:00Z | 2026-12-23T18:12Z |
| W-0441 | 1 | 1 | verified | 2026-12-23T15:21Z | 2026-12-23T16:58Z |
| W-0442 | 5 | 0 | blocked | 2026-12-23T13:45Z | |
| W-0467 | 2 | 1 | verified | 2026-12-23T14:10Z | 2026-12-23T14:59Z |
| W-0483 | 1 | 1 | verified | 2026-12-23T14:05Z | 2026-12-23T14:25Z |
| W-0485 | 1 | 1 | verified | 2026-12-23T14:26Z | 2026-12-23T16:28Z |
| W-0591 | 1 | 1 | verified | 2026-12-23T17:16Z | 2026-12-23T19:36Z |
| W-0722 | 1 | 0 | awaiting_verification | 2026-12-24T07:28Z | |
| W-0789 | 1 | 0 | no state (PR open) | 2026-12-24T12:08Z | |

- 7 of the 14 fail-checked items (50.0%) later received a passing check on a new contribution
  (W-0228, W-0402, W-0441, W-0467, W-0483, W-0485, W-0591).
- 7 of the 14 have no passing check: 3 `awaiting_verification`, 2 `blocked`, 1 `deferred`,
  1 with no `state` field (W-0789, this item; its PR is open).
- 7 of the 130 pass checks (5.4%) came after an earlier failed check on the same item.
- 19 of the 23 failed checks name a checked contribution C-B that is no longer the `verified_by`
  of any item (a later completion replaced it); the other 4 failed checks still match a current
  `verified_by`: C-0295 (W-0091, blocked), C-1694 (W-0233, deferred), C-1899 (W-0442, blocked),
  C-2577 (W-0789, no `state` field; PR open).
- States of the 130 pass-checked items: 129 `verified`, 1 `deferred` (W-0788, pass check
  2026-12-24T12:05Z, later deferred).

## 4. How often a checked item later failed its merge checks or was carried over

The records contain no GitHub Actions output. The recorded evidence of a later merge problem is
the manager's follow-up item, which names the checked contribution in `scope: conflict-of:C-YYYY`:

- `title: Make the checks of W-XXXX pass (pull request NNN)` - intent: "The verified change of
  W-XXXX (C-YYYY) fails AXIOM's checks on GitHub." (10 items)
- `title: Carry W-XXXX over onto AXIOM main...` - intent: the verified change no longer applies
  to AXIOM main (titles add "(merge conflict)"). (28 items)

There are 38 such follow-up items (`grep -l '^scope: conflict-of:' items/W-*.txt | wc -l` = 38;
titles: `grep -h '^title:' items/W-*.txt | grep -c 'Make the checks of'` = 10 and `Carry W-` = 28)
with 38 distinct targets and 38 distinct conflict-of C ids (no item is targeted twice, and no
target gets both kinds).

- 33 of the 38 follow-up items name a contribution whose check passed before the follow-up item
  was created (check timestamp earlier than the follow-up's `created:`): 9/10 "Make the checks"
  and 24/28 "Carry". Counting rule: join the follow-up's `scope: conflict-of:C-YYYY` to the
  paired `check:` line whose checked C-B is C-YYYY, require result `pass` and check timestamp `<`
  the follow-up's `created:`.
- 5 follow-up targets have no check record at all: W-0553, W-0582, W-0589, W-0606, W-0635.
  W-0582 is a "Make the checks" target; the other four are "Carry" targets. All 5 target items are
  currently `verified`.
- 12 of the 38 follow-up targets are themselves follow-up items (W-0529, W-0542, W-0596, W-0604,
  W-0621, W-0652, W-0675, W-0676, W-0689, W-0691, W-0694, W-0702), so 12 of the 38 follow-up
  items (31.6%) later needed a follow-up of their own.

Rates (numerator = the 33 targets that had a pass check before the follow-up was created):

| Denominator | Count | Rate |
|---|---:|---:|
| Items with at least one check record | 137 | 33/137 = 24.1% |
| Items with at least one pass check | 130 | 33/130 = 25.4% |
| Items currently `state: verified` | 498 | 33/498 = 6.6% |
| Verified items, including the 5 unchecked targets | 498 | 38/498 = 7.6% |

PR state in the records (`pr_state`):

- All 794 items: 126 `merged`, 25 `closed`, 20 `open`, 623 with no `pr_state`.
- 498 `state: verified` items: 126 `merged`, 25 `closed`, 0 `open` (151 with a `pr_state`;
  347 verified items have no `pr_state`).
- All 25 verified items with `pr_state: closed` are among the 38 follow-up targets (25/25). The 38
  follow-up targets have `pr_state`: 25 `closed`, 13 `merged`.

## 5. Same-family versus cross-family checks

This cannot be computed from this records pack. The reason is a missing join key, not a choice.

- The verifier side is recorded: the `check:` line gives the verifier identity (field 3, for
  example `worker-deployds-1798113871317815`), the verifier contribution C-A and the checked
  contribution C-B.
- The author side is not in the pack. `company/exco.axc` `cmd_verify` reads the author from the
  contribution record of the item's `verified_by` contribution (`c.get(load(cfg, k), "by")`) to
  compare `family(author)` with `family(cfg.who)`. Those records live in
  `company/records/contributions/C-B.txt`, which is absent both from `/work/in/records` (only
  `items/`, `objectives/`, `suggestions/`) and from the repository copy
  (`company/records/contributions/README.md` only). An item's own `by:` field is the item's
  creator (461 manager, 154 worker-deployds, 104 claude, 26 worker-openai, 18 worker-cursor,
  15 owner, 14 worker-deployglm, 2 local), not the author of the completing contribution, so it
  cannot be substituted.
- The rule the comparison would test is in `company/exco.axc`: a same-family check is refused
  unless `freshcheck` accepts a distinct active verification session; another family is preferred
  but not required (rules v4, owner decision 4). `family()` strips `worker-`, takes the token
  before the first `-`, and maps `gpt`/`codex` to `openai`.
- Independence that the records do show: all 151 paired checks were run by 151 distinct
  `worker-*` identities (one check each, 151 distinct verifier contributions), no verifier
  contribution equals any checked contribution, and each of the 151 paired checks has a
  verification item whose `scope: verification-for:W-XXXX:C-YYYY` names its checked C-B.

Verifier-side families (the half that is computable) are in the table in section 2: deployds 127
(21 fail), deployglm 10 (0), cursor 10 (1), openai 4 (1), claude 2 (0).

Join to run when contribution records are available: for each paired `check:` line parse C-B (the
token after `checking`) and the verifier identity (field 3); read the contribution record for C-B
and take its `by:` (and `model:` if present); compute `family()` of both author and verifier;
tabulate same-family versus cross-family by `pass`/`fail`. Join C-B through the contribution
record's own `item:` field, not through the item's current `verified_by`: 19 of the 151 checked
C-B values no longer match any item's current `verified_by` (section 3).

## 6. Limitations

- The pack is a moving target; all numbers are anchored to the snapshot in section 0.
- No contribution records, so no author-side family and no same-family/cross-family comparison
  (section 5).
- No GitHub Actions or PR check logs; "failed its merge checks" rests on the intent text and title
  of the 10 "Make the checks of W-XXXX pass" items, and `pr_state` has only `merged`, `closed`,
  `open` values. `closed` is not in itself proof that checks failed or that a merge conflicted.
- A `check:` field is stored on one line and long ones are cut at 2065 characters (several,
  including W-0789's failed check, end mid-sentence); the timestamp, verifier, result and C ids
  come first and are intact. Check evidence is the verifier's own report; the task patch and diff
  are not part of `/work/in/records`.
- The 2 legacy `claude` checks from 2026-12-21 have no contribution ids, so they cannot be paired
  to a contribution.
- States can change after a check (W-0788 passed its check at 12:05Z and is `deferred` now), and a
  failed check leaves the item open, so current states are not a record of the verdict alone.

## 7. What these numbers do and do not show

They show, for this snapshot: 153 recorded checks on 137 items, 130 pass and 23 fail; 14 items
ever failed a check, 7 of those later passed a new check and 7 have no passing check yet; 33 of
the 130 pass-checked items (25.4%) later got a manager follow-up saying the verified change failed
GitHub checks or no longer applied to main, and all 25 verified closed-PR items are in that
follow-up set; 151 paired checks ran in 151 distinct verifier sessions with no contribution
checking itself.

They do not show causal prevention of defects, a before/after comparison, the reason for each
failure beyond the verifier's own text, the model or family that authored the checked work (the
contributions are absent), or whether later records keep the same rates.
