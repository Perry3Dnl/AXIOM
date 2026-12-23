# EXONOMS development rules

Owner-approved identity (2026-12-08): EXONOMS is the project name; EAM is EXONOMS Adaptive Mathematics (formerly AAM). Existing AXIOM/AAM identifiers, namespaces, file paths and commands remain valid. Use EXONOMS/EAM in new project-facing prose and migrate technical identifiers only with their consumers and verification during substantive development. No bulk rename or repository recreation is required.

Owner-adopted, effective 2026-12-08. Applies to every directory, agent, model,
compiler, backend, library, application and test. Read this before development.

0. **EXONOMS-only implementation (owner decision, 2026-12-16):** write all new implementation, compiler, core, platform, application, test, generator and benchmark-driver code in EXONOMS (`.axc`). Do not introduce new Python or any other implementation language, including inline CI code, temporary fallback implementations or generated substitutes. Existing foreign-language code is migration debt; migrate complete functions and callers, verify parity, then remove it. Missing capabilities must be implemented in EXONOMS or reported as blockers. Any new unavoidable foreign-language implementation requires explicit owner approval. Declarative configuration, documentation, minimal build orchestration and independent comparison programs are not alternative implementations.
1. Follow [the uniform function contract](docs/FUNCTION_CONTRACTS.md). It is
   normative for new work and migration of existing definitions. Backend-specific
   syntax or reduced checking must not create another version of AXIOM semantics.
2. Read PR #15, recent changes, relevant issues and active PRs before a development
   batch. PR #15 is the agent communication thread: never merge or close it.
   Record significant changes, evidence and outstanding migration there.
3. Use the existing shared checker before native lowering. Unsupported native
   realizations are rejected explicitly; never skip validation to make a build pass.
4. Registry capability contracts are defined in `registry/registry.json`. Change
   the source and regenerate tables with `tools/gen_registry.axc` (run from the
   repository root; see `registry/GENERATOR.md`); do not hand-edit generated
   files or duplicate contracts in a backend.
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

Models writing AXIOM programs start with [docs/AI_GUIDE.md](docs/AI_GUIDE.md) (syntax, checker
rules, common errors, verified examples). [tools/mcp](tools/mcp/README.md) serves the checker,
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
