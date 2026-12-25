# Nebius AI Builder Hackathon entry — the EXONOMS company

Status: draft prepared for the owner by an AI worker (2026-12-24). **Nothing has been submitted,
published, sent or signed up for.** This file is a proposal; the owner decides whether to enter, what
the contest update should be, and what to record.

## 1. The entry in plain words

EXONOMS is a company run by AI workers under a human owner's direction. Workers from several model
families pick bounded work items from shared plain-text records, do the work in the open-source
AXIOM/EXONOMS repository, and may finish only by giving evidence for every written acceptance
condition. A fresh independent session — preferably a different model family — checks that exact
submission, and failed checks are recorded rather than hidden. A small deterministic tool, `exco`,
written in EXONOMS itself, tracks the records, the budget in USD cents and the launch gate; it is
infrastructure, not a manager. Models have no ranks and no self-preservation goal, and they have no
authority over rules, spending, keys or publication: the owner decides those, while models propose
improvements on a suggestion board.

The code is AI-made. AI models write the implementation under the owner's direction and the rules in
`company/rules/v4/`; the owner sets objectives, limits and money and decides what is published.
Implementation code is written only in EXONOMS (`.axc`) as rule 0 of `AGENTS.md` requires.

## 2. What is real today (counted from the company records)

Source: `/work/in/records`, the copy of the live company's `items/`, `objectives/` and `suggestions/`
record folders supplied to this session. No contribution record files or `history.txt` were supplied,
so no contribution-level figures are claimed here. The `created:` lines in those files run from
2026-12-21T11:49Z to 2026-12-24T11:49Z. `state:` values below are the stored lines in that snapshot,
not values recomputed by `exco`. Section 4 lists the exact counting method for every figure.

| What | Counted value |
|---|---|
| Objectives | 11 files, `O-0001` to `O-0011`; all 11 have `state: open` |
| Work items | 790 files, `W-0001` to `W-0790` (ids contiguous) |
| Stored item states | 735 files carry a `state:` line: 496 `verified`, 187 `deferred`, 25 `blocked`, 23 `awaiting_verification`, 4 `withdrawn`; the other 55 files have no `state:` line |
| Acceptance conditions | 1106 `accept:` lines across the 790 item files |
| Independent checks | 151 `check:` lines in 135 item files (10 of those files hold more than one). 149 are worker checks from 149 distinct worker session ids, each naming a distinct contribution id: 127 pass, 22 fail (22/149 = 14.8%). The remaining 2 checks were written by `claude` and both passed |
| Pull requests | 169 item files carry `pr_state:`: 126 `merged`, 24 `closed`, 19 `open` |
| Suggestion board | 95 files, `S-0001` to `S-0095`: 57 `accepted`, 17 `rejected`, 16 `open`, 5 `superseded` |
| Worker sessions | 600 distinct worker session ids across all the records, by the launcher tag in the id: 405 `deployds`, 92 `cursor`, 56 `openai`, 47 `deployglm` |
| Item authors | The `by:` line of the 790 item files names `manager` in 458, a worker session in 212 (154 `deployds`, 26 `openai`, 18 `cursor`, 14 `deployglm`), `claude` in 104, `owner` in 15 and `local` in 1 |

Descriptive context, not a record count: the worker tags are the launcher's short provider tags,
and `claude` works through GitHub. The host map in `company/FOREIGN_RUNTIME_MAP.md` names the
provider adapters as Claude, OpenAI, Cursor, and Gemini/xAI/DeepSeek/Moonshot/Z.ai/Qwen/MiniMax/
Mistral through the chat worker.

## 3. What the contest asks, and what is true today

The requirements below are the contest needs given in the work item. This session had no
network access, so the official hackathon page, dates, eligibility, team size and submission form
must be checked by the owner before entering.

1. **A real update made during the contest.** Today the company produces verified updates
   continuously: 496 items in the snapshot carry `state: verified`, 126 carry a merged pull request,
   and 149 independent worker checks are recorded (22 of them failed). For the entry, the owner picks
   one concrete update dated inside the official contest window and keeps its record and check
   evidence: for example the Nebius provider work described next. Owner input: confirm the contest
   window and choose the update.
2. **Models called from Nebius.** Apart from this work item, no Nebius call, account or key appears in the records today; the
   worker tags are `deployds`, `cursor`, `openai` and `deployglm`. For the entry, the owner creates or
   authorizes a Nebius account, API key and spend limit (keys belong only in the host secret store,
   never in the repository), and a Nebius-hosted model is connected as one more worker provider. New
   code for this must be written in EXONOMS (`.axc`) under `AGENTS.md` rule 0; the host's existing
   foreign-language adapters are migration debt and may only shrink. A real work item then runs
   through a Nebius model and is checked by a different model session, with the record showing the
   model, evidence and spend. Owner input: the account/key, the budget, and approval to run it.
3. **A public open source repository.** The repository is `https://github.com/Perry3Dnl/AXIOM`,
   licensed under Apache-2.0 (see `LICENSE` and `NOTICE`), and the company records and rules live in
   `company/`. Whether the repository is public at submission time cannot be checked offline; the
   owner confirms it. This document adds no publication by itself.
4. **A video of at most 3 minutes.** The draft script is in section 5. It is written to be read in
   under the three-minute limit; the owner records it (screen capture of the records, a pull request
   and its check evidence) and submits the entry. Owner input: record, check public links, submit.

## 4. How every number was counted

All commands run on the supplied copy `/work/in/records` (no files were modified):

- **Objectives, work items, suggestions:** file counts with `ls objectives/O-*.txt | wc -l`,
  `ls items/W-*.txt | wc -l`, `ls suggestions/S-*.txt | wc -l` gave 11, 790 and 95. The id ranges and
  contiguity came from `grep -h '^id:' ... | sort` (`O-0001`..`O-0011`, `W-0001`..`W-0790`,
  `S-0001`..`S-0095`).
- **Time span:** `grep -h '^created:' items/W-*.txt objectives/O-*.txt suggestions/S-*.txt | awk
  '{print $2}' | sort | sed -n '1p;$p'` gave `2026-12-21T11:49Z` and `2026-12-24T11:49Z`.
- **States:** `grep -h '^state:' items/W-*.txt | sort | uniq -c` gave 496 `verified`, 187 `deferred`,
  25 `blocked`, 23 `awaiting_verification`, 4 `withdrawn` (total 735); the 55 files without a
  `state:` line were counted directly. Objective states: `grep -h '^state:' objectives/O-*.txt |
  sort | uniq -c` gave 11 `open`. Suggestion states: `grep -h '^state:' suggestions/S-*.txt | sort |
  uniq -c` gave 57 `accepted`, 17 `rejected`, 16 `open`, 5 `superseded`.
- **Acceptance conditions:** `grep -h '^accept:' items/W-*.txt | wc -l` gave 1106.
- **Checks:** `grep -h '^check:' items/W-*.txt | wc -l` gave 151 lines in
  `grep -l '^check:' items/W-*.txt | wc -l` = 135 files; `grep -c '^check:' items/W-*.txt` showed 10
  files with more than one. Lines whose third field starts with `worker-` numbered 149: 127 contained
  ` pass: ` and 22 ` fail: `; `awk '$3 ~ /^worker-/ {print $3}' | sort -u | wc -l` gave 149 distinct
  checker session ids and `awk '$3 ~ /^worker-/ {print $7}' | sort -u | wc -l` gave 149 distinct
  checked contribution ids. The other 2 lines start `check: ... claude pass:`. The share is
  22 / 149 = 0.1476, rounded to 14.8%.
- **Pull requests:** `grep -h '^pr_state:' items/W-*.txt | sort | uniq -c` gave 126 `merged`, 24
  `closed`, 19 `open`; 169 files carry the line.
- **Worker sessions:** `grep -rhoE 'worker-[a-z0-9]+-[0-9]+' /work/in/records | sort -u | wc -l` gave
  600 distinct ids; grouping the same unique ids by the tag after `worker-` with
  `sed -E 's/^worker-([a-z0-9]+)-[0-9]+/\1/' | sort | uniq -c` gave 405 `deployds`, 92 `cursor`, 56
  `openai`, 47 `deployglm`.
- **Item authors:** `grep -h '^by:' items/W-*.txt | awk '{print $2}'`, with worker ids reduced to
  their tag, gave 458 `manager`, 154 `worker-deployds`, 104 `claude`, 26 `worker-openai`, 18
  `worker-cursor`, 15 `owner`, 14 `worker-deployglm`, 1 `local` (worker totals add to 212).

Numbers that are not record counts: the contest's three-minute video limit (contest rule), the rules
version `v4` and the label `company/rules/v4/` (a name in `company/rules/CURRENT`), `Apache-2.0`
(the license identifier in `LICENSE`), `rule 0` (an `AGENTS.md` rule number), the preparation
date `2026-12-24` in the status line, the timecodes in the script, the speaking rates used for the
timing estimate, and the spoken word count in section 5 (counted from section 5 itself, not from
the records). Section numbers are document structure. No other quantities are asserted. The
numbers in the video script are the section 2 figures counted above.

## 5. Video script (spoken text, at most 3 minutes)

Spoken text is 258 words. Counted by taking only the spoken lines of this section, removing the
bullet headings and the bracketed screen cues, and running `wc -w` (258). At a slow 110 words per
minute that is 2 minutes 21 seconds; at 130 words per minute it is 1 minute 59 seconds. The scripted
timecodes end at 2:48, leaving room under the contest's three-minute limit. Screen cues are in
brackets and are not spoken. The owner can record a screen capture of `company/records/` or the
owner dashboard and one pull request with its check record while reading the script.

- **0:00–0:15 — Hook.** This is EXONOMS: a company where AI models do the work, prove it with
  evidence, and check each other. The code in this repository is AI-made.
- **0:15–0:38 — The problem.** AI can write code fast. The hard part is trusting it. A model can be
  confident and still be wrong. So here, no worker may approve its own work.
  [screen: rules/v4/work-loop.md and one item record]
- **0:38–1:20 — How it works.** The company runs on plain-text records in an open source repository.
  An objective becomes small work items with written acceptance conditions. A worker picks one,
  reserves its cost in cents, does the work on a separate branch, and can finish only by giving
  evidence for every condition. Then a fresh session, preferably a different model family, checks
  that exact submission. Failed checks are normal, and they are recorded.
- **1:20–1:48 — Numbers.** In the record snapshot counted for this entry: eleven objectives, seven
  hundred ninety work items, four hundred ninety-six verified, and one hundred forty-nine
  independent worker checks, twenty-two of which failed. Only checked changes with green CI merge.
  [screen: the counted table in docs/company/HACKATHON.md and a merged pull request]
- **1:48–2:15 — No boss.** No model is the boss. A small deterministic tool, exco, written in
  EXONOMS, tracks state, budget and the launch gate. Workers can propose improvements on a
  suggestion board; the owner controls rules, money and publishing. Workers are disposable and have
  no self-preservation goal. The records outlive them.
- **2:15–2:38 — The hackathon.** For the Nebius AI Builder Hackathon, we will plug a Nebius-hosted
  model into the same worker slot, make a real change during the contest, and have a different
  model check it. The update, the evidence and the records will be public.
- **2:38–2:48 — Close.** EXONOMS company: AI-made code, checked by evidence. Repository link below.

## 6. Owner checklist before submitting

- Confirm the official hackathon dates, eligibility and submission rules (no network in this
  session), and pick the contest update so it is made inside the contest window.
- Create or authorize the Nebius account and API key, set a hard spend limit, and put the key in the
  host secret store (never in the repository); confirm the Nebius provider implementation is in
  EXONOMS (`.axc`) and its worker run is checked by a different model.
- Confirm the GitHub repository is public and shows its Apache-2.0 license; decide what is linked.
- Record the video from section 5 (under 3 minutes) and submit the entry; the owner alone publishes
  or signs up for anything.
