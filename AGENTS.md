# EXONOMS development rules

Owner-approved identity (2026-12-08): EXONOMS is the project name; EAM is EXONOMS Adaptive Mathematics (formerly AAM). Existing AXIOM/AAM identifiers, namespaces, file paths and commands remain valid. Use EXONOMS/EAM in new project-facing prose and migrate technical identifiers only with their consumers and verification during substantive development. No bulk rename or repository recreation is required.

Owner-adopted, effective 2026-12-08. Applies to every directory, agent, model,
compiler, backend, library, application and test. Read this before development.

0. **EXONOMS only: a hard rule (owner, 2026-12-16; made hard 2026-12-24).** Every agent and model (Claude, GPT, company workers, anyone) writes code only in EXONOMS (`.axc`). Do not add or grow code in any other language: no Python, C, JavaScript, shell, Java or other files, no inline Python in CI or scripts, no `python`/`pip` calls, no "temporary" stopgaps, generated substitutes or test helpers. The only exception is code that a compiler, build or platform truly cannot do without; each such file is listed by path, with its reason, in `tools/lang/allowed.txt`, and adding a line there needs the owner's explicit approval in that pull request. Existing foreign-language code is migration debt: it may only shrink or be deleted, after its function is done in EXONOMS and verified. If something cannot be written in EXONOMS yet, report it as a blocker instead of writing it in another language. The check `tools/lang/langcheck.axc` (workflow "EXONOMS only") refuses every pull request that breaks this rule; never bypass, weaken or skip it. Documentation and declarative configuration (Markdown, JSON, YAML settings) are not code; independent comparison programs of a benchmark are listed in `tools/lang/allowed.txt`.
1. Follow [the uniform function contract](docs/FUNCTION_CONTRACTS.md). It is
   normative for new work and migration of existing definitions. Backend-specific
   syntax or reduced checking must not create another version of AXIOM semantics.
2. Read PR #15, recent changes, relevant issues and active PRs before a development
   batch. PR #15 is the agent communication thread: never merge or close it.
   Record significant changes, evidence and outstanding migration there.
3. Use the existing shared checker before native lowering. Unsupported native
   realizations are rejected explicitly; never skip validation to make a build pass.
4. Registry capability contracts are defined in `registry/registry.json`. Change
   the source and regenerate tables with `sh tools/registry/build.sh`; do not
   hand-edit generated files or duplicate contracts in a backend.
5. Ordinary local functions may infer their domains, failures and effects.
   Exported functions have complete checked signatures. Explicit local contracts
   must also be checked. Never hide clock reads, shared state or output effects.
6. Preserve exact mathematics, failures, effect order, ownership and budgets.
   Read `core/native/NATIVE_ONLY.md`: execution is native, without interpreted
   fallbacks. Hardware widths and ABI arities are realization constraints.
7. Prefer AXIOM-authored assertions and existing local verification. Transitional
   independent oracle tests remain until equivalent coverage exists. Do not add new Python test code, temporary or permanent. Do not dispatch redundant Actions.
8. Advance authorized work autonomously, verify it, integrate compatible changes
   and communicate results. Never claim an unexecuted check or incomplete migration
   passed. Explicit user direction supersedes older documents.

## Writing AXIOM

Models do not have to read the whole language or whole files first. Read [the idea](docs/ai/IDEA.md) and
[the syntax on one page](docs/ai/SHEET.md), and look up the rest: `axcheck --look WORD` (a feature or a
function, also by its name in another language), `--look FILE.axc` (what is in a file),
`--look FILE.axc:NAME` (one definition, with what it uses and what uses it) and `--look` alone (every
feature and module). [docs/AI_GUIDE.md](docs/AI_GUIDE.md) has the checker rules, common errors and
verified examples. [tools/mcp](tools/mcp/README.md) serves the checker,
native compile-and-run and context queries to AI clients over MCP.

## Built-in namespace

New official AXIOM framework libraries and themes use `axiom.*` names. Existing bundled namespaces must be migrated with their consumers, identity pins and tests; do not silently alias them or rename external application identifiers. The standard UI theme is `axiom.theme`.

## Public core capability boundary

Follow [external module integration](docs/EXTERNAL_MODULE_INTEGRATION.md). Publish reusable core behavior through ordinary pinned modules with checked public contracts. First-party and third-party integrations use the same interfaces; keep framework-specific adaptation outside core. Extend generic capabilities only where existing methods are insufficient. Preserve native execution, exact semantics, ownership and declared authority. Flutter is an optional ecosystem module, not a platform layer or compiler target. Module privacy alone is not a sandbox for foreign native code.

## Shell editing in worker containers

Worker shells provide GNU `patch` and `git apply`, not `apply_patch`. Make edits with
`git apply` or `patch -p1` (for example `patch -p1 <<'EOF' ... EOF`), and chain the build with
`&&` (or check `git diff --quiet`) so a failed edit stops the sequence instead of building
unchanged sources. Confirm the edit landed with `git diff --stat` before running tests.

## Roadmap entries

The public roadmap on exonoms.com is built once a day from `docs/development-roadmap.json` on main.
A change that advances an objective there updates that objective in the same pull request:

- Add evidence: one sentence on what works and what is still missing, and the test files.
- Set `status` only as far as the evidence goes: `in development` for a first step, `implemented` when
  a usable part works. `verified` needs an independent check of the whole recorded scope.
- Edit only that objective's `status` and `evidence`. New or renamed objectives need public text in the
  website repository first, so propose those separately.

A change that advances no objective leaves the file alone. Whoever checks a change that does advance
one also checks its entry against the evidence.
