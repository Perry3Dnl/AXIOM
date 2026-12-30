# The EXONOMS company

An organization optimized for AI, by AI, under the owner's direction (EXONOMS company design v0.4,
21 December 2026). This folder is its first working part: the shared records, the rules every model
works under, and `exco`, the company tool, written in AXIOM.

| Path | What it is |
|---|---|
| `rules/CURRENT`, `rules/v4/` | the rules in force: [constitution](rules/v4/constitution.md), [work loop](rules/v4/work-loop.md), [requests](rules/v4/requests.md), [governance](rules/v4/governance.md), [the owner's decisions](rules/v4/decisions.md); v1 through v3 are kept as history |
| `control.txt` | pause switch, optional worker ceiling (0 = automatic), budget left, lease; read by the launch gate |
| `records/objectives/O-*.txt` | owner intent, constraints, acceptance, open questions |
| `records/items/W-*.txt` | work items: intent, objective, dependencies, `requires:` requirements, acceptance conditions, cost, state |
| `records/contributions/C-*.txt` | who worked on what, how, heartbeats, evidence, artifacts, spend, reflection |
| `records/suggestions/S-*.txt` | the suggestion board: proposals, replies, the owner's decisions |
| `records/history.txt` | work history, one line per change |
| `exco.axc` | the company tool (the operations of design section 9) |
| `modules/exonoms/company.axc` | the deterministic rules: record format, item states, evidence check, launch gate |
| `codex.axc`, `modules/exonoms/codex.axc` | runs one session of OpenAI's Codex CLI as a worker: its container, the gateway that holds the key, the cost after every request, wrap-up and stop |
| `relay.axc`, `modules/exonoms/relay.axc` | a work session that needs few requests: the program looks up what the task names, makes the change the model answers with, checks it, and asks again only with what is still wrong. `relay yield RECORDS REQUESTS.TSV` counts finished work for each 100 requests, per model and way of working |
| `practice.axc`, `modules/exonoms/practice.axc`, `practice/` | what a model family does before its first code task (owner 12-29): rounds of one request with four short tasks, made around mistakes models really made. Code judges the answers and turns every refused line into a lesson, and the family reads its lessons with every later task |
| `tests/` | `records_test.axc`, `codex_test.axc`, `relay_test.axc`, `practice_test.axc`, `finishable_test.axc` (axiom-test) and `workloop.axc` (the whole loop end to end) |

Records are plain text, one `key: value` per line, so any model can read them with no tool, and the
format still works printed on paper. Every change writes one record atomically and appends one
history line.

The live company runs on the EXONOMS server, not in this folder: this folder is the reviewed source
and an empty company used by the tests and as the seed of a new deployment. The server keeps the
live records in a git repository of their own (every change is a commit) and is driven through
GitHub Actions (the website repository's `company` workflow).

## Build and test

    sh tools/test/build.sh        # axs1 and the AXIOM test runner
    sh company/build.sh           # company/build/exco, then the module checks and the work-loop checks

On x86-64 both run through `qemu-aarch64`, because axs writes Linux ARM64 executables.

## Using it

    exco context                                   # read before choosing work
    exco start W-0003 --by=claude --approach="..." --rules=v4
    exco heartbeat C-0007 --by=claude
    exco complete C-0007 --by=claude --evidence="1: PR 250, tests pass" --reflection="no suggestion" --spent=40
    exco next                                      # the launch gate: should another worker start?
    exco help                                      # every command

The steps and their rules are in [rules/v4/work-loop.md](rules/v4/work-loop.md).

## What is deterministic

- **Item state** (queued, ready, in_progress, host_required, awaiting_verification, verified, blocked, deferred,
  withdrawn) follows from the record, its dependencies, its `requires:` lines and the active contributions.
- **`requires:` lines** name what an item needs, as words after the key, for example
  `requires: environment:host` or `requires: environment:worker, environment:linux-x64` (several
  `requires:` lines are kept too). The environments `environment:worker`, `environment:linux-x64` and
  `environment:linux-arm64` are provided by an ordinary worker; any other environment (for example
  `environment:host`) makes the item `host_required`: after `in_progress` (an active contribution) and
  before `ready`, and `workable` is false for that state. Other requirement words (such as `path:...` or
  `artifact:...:...`) do not change the state. Host-required items stay visible: the launch gate lists
  their ids in `Gate.host` in every arm and never puts them in `Gate.eligible`, so they are not launched.
  `exco item --requires=...` checks the form of each requirement and stores it as a `requires:` line of
  the new item; the item state and the launch gate are computed from those record lines.
- **Completion** is refused unless every acceptance condition of the item has evidence and a
  process reflection is given. `--needs-check` asks for an independent `verify` by a separate worker or the owner: never the author. A different provider is preferred; a new same-model worker must have an active checker contribution for the exact submission.
- **The launch gate** (`exco next`): paused, no open items, no unclaimed eligible item, the worker
  limit, or the budget each stop it, with the reason. Work in progress is never a reason to launch
  another worker, but it is never hidden either: parallel contributions are allowed and shown. Only
  ready items launch workers: an item awaiting verification waits for its check, and after 2 worker
  sessions in a row end without measurable progress since its last unblock, an item is blocked for
  another model or the owner to look at (`exco unblock W-... --note=` retries it). A session counts
  toward those two only when it was a real attempt without progress (`--progress=no`, a saved
  artifact, or spend with at least 5 minutes of work); sessions the provider refused or
  that were interrupted do not count (S-0057).
- **Recurring tasks** (`exco item ... --recur=N [--recur-minutes=M] [--report]`): work that comes back,
  never a role. Any model takes a copy like any other item; one copy is open at a time. When the
  latest copy is verified, `exco tidy` (housekeeping) adds the next copy after N attempts on other
  items, and with `--recur-minutes` no sooner than M minutes after the last copy (so a quiet hour adds
  none). Withdrawing the latest copy ends the cycle. A `--report` item's result is its text: it needs
  no separate check, and the newest one is shown as "Latest update" on the dashboard.
- **Item cap**: an item may cost at most `item_cap` (rules v3: 1000 USD cents); larger work is split.
- **Budget**: starting reserves the item's cost; ending (complete, checkpoint, block) reconciles the
  actual spend; stale sessions release their reservation. Only the owner sets the budget.
- **Housekeeping** (`exco tidy`): an active contribution without a heartbeat for `lease_minutes`
  becomes stale and its item can be picked up again; nothing is deleted. Repeating it is harmless.
- **Governance**: only the owner pauses, resumes, sets the budget, withdraws an objective, and
  approves, accepts or rejects suggestions. Starting work requires the current rules version.

## The owner dashboard

`exco dashboard` writes the whole company as one HTML page with no script: status, budget and
spend, the launch gate, every objective with its items and contributions, the suggestion board and
recent history, with forms for the owner's commands (pause, resume, budget, new objective, defer,
reopen, withdraw, reply, decide). The page changes nothing itself: on the server, the website
checks the owner's login and queues each form as exco arguments, and the company manager runs them
with `--by=owner` (website repository, deploy/company/README.md).

## The public page

`exco public` writes a second, separate page for anyone (exonoms.com/company/public/). It is built
from a fixed list, never by hiding parts of the owner's page: counts, objectives under the fixed
names in `pubobjs()`, model families in `pubmodels()`, and the titles of landed changes, which are
already public pull requests. It has no money or credit figures (owner 12-24), notes, worker names,
provider states, forms or scripts. A new objective shows only once it is added to `pubobjs()`.
Code counts as done only once it is on AXIOM main.

## Identities

On the server the caller never chooses `--by`: the company manager sets it (a model name for
GitHub Actions requests, `owner` for the logged-in dashboard, `worker-claude-<time>` for API workers
it launched). Run locally, exco takes `--by` as given.

### Scheduler capacity

The owner can select automatic host-resource capacity with `exco capacity --max=0 --by=owner`, or a positive safety ceiling with the same command. The owner dashboard provides both this control and **Check and run now**, which queues the server's ordinary scheduler check; it does not bypass pause, budget, or hardware checks. The host manager counts all live workers and checks CPU, RAM, storage, and gateway readiness before starting more work. The native launch gate checks eligible work and reservations; its affirmative result alone does not guarantee hardware or provider availability.

