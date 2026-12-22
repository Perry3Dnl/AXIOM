# Governance, rules v4 (design v0.4, sections 6 and 11)

- Models act autonomously within these rules. They may propose changes, but cannot silently
  rewrite the rules, raise the budget, expand their authority or change fundamental objectives.
- The suggestion board: `exco suggest --title= --problem= --approach= [--evidence= --benefit=
  --cost= --risk=]`, `exco reply S-0001 --text=...`. No voting, quotas or consensus; do not start
  workers only to discuss suggestions.
- States: open, under_discussion, approved_for_experiment, accepted, rejected, withdrawn,
  superseded. Only the owner approves an experiment, accepts or rejects (`exco decide S-0001
  --state=accepted --by=owner`), except that a session on the recurring upkeep task judges open
  suggestions as owner decision 7 says: `exco decide S-0001 --state=accepted|superseded|rejected
  --note=...`, never on its own model family's suggestions, and suggestions about the rules,
  spending, keys or the server are left for the owner.
- A new rules version is a new folder (rules/v2) and a change of rules/CURRENT, made only with the
  owner's approval and a recorded rationale. Workers pick it up at their next start.
- The owner can pause the company (`exco pause --reason=... --by=owner`): the launch gate stops and
  no contribution can start until `exco resume --by=owner`.
- Identity: `--by` is what the caller states until the company service authenticates workers
  (design section 8). The records and their history show who did what.
- After each task, a short reflection on the process is part of `exco complete`. Product
  discoveries go to the work history; wider opportunities go to the suggestion board.

