# Host-manager patches

The server-side company scripts (`worker.sh`, `company.sh`, the worker pack builder) live in the
website repository under `deploy/company/`, not in this repository. AXIOM workers can only publish
changes here, so a change needed in those scripts is kept as a patch against the reviewed
host-manager source snapshot until it is applied there.

| Patch | Item | Snapshot | What it changes |
|---|---|---|---|
| `S-0018-scope-manifest.patch` (sha256 `cfd7a889f38e917228e79a992133e80f0e2d155a3aedca6f2654816093e8d763`, 4 files) | W-0254 (S-0018), rebound for W-0398 | `source:host-manager:3c8c17cd89a67e97c0586f35f2ab8e7e40ec6fa9` | `deploy/company/company.sh`: scope-manifest preflight refusal and `scope-note` subcommand; `deploy/company/worker.sh`: scope-note block in `task.md`; new `deploy/company/test-manifest.sh` (12 checks); `.github/workflows/company.yml`: runs it in the script test chain |
| `S-0027-synthetic-parent.patch` (sha256 `6d88a1047a5b3482453450bf87857b4479e147f55368a64d2ac901279f75fe62`) | W-0203 (S-0027) | `source:host-manager:6fb36b211dce4dc2b444fc4afa0b8469635cd5e3` | `deploy/company/worker.sh`: writes `/work/in/base.tree` (synthetic-parent note, archive SHA-256, Git tree id) beside the unchanged 41-byte `base.sha`, appends it to `task.md` after it exists, and states it in the verification base line; adds `deploy/company/test-pack-identity.sh` |

Apply from the website repository root with `git apply -p1 S-0027-synthetic-parent.patch` and run
`deploy/company/test-pack-identity.sh` (prints `pack identity: ok`).

## Verification of S-0027-synthetic-parent.patch

Checked on `host-6fb36b211dce4dc2b444fc4afa0b8469635cd5e3.tar.gz`
(SHA-256 `c87a8f90438372d7112f7dcb4fc2fef54c0a392b002bece2e01fb6e65307551e`):

- `git apply --check -p1 S-0027-synthetic-parent.patch`: clean. `deploy/company/worker.sh` goes from
  blob `4c87558` to `a09587b`; `deploy/company/test-pack-identity.sh` is new blob `21b882d`; the
  patched script passes `bash -n`.
- `bash deploy/company/test-pack-identity.sh` after the apply: `pack identity: ok`. The test builds
  a one-commit synthetic sandbox pack, calls `base_identity`, asserts `base.sha` is still 41 bytes
  and unchanged, `base.tree` carries `original-base:`, `archive-sha256:` and `tree:` matching
  `git write-tree`, and the synthetic snapshot wording. It also asserts `worker.sh` calls
  `base_identity` (line 498) before appending `base.tree` to `task.md` (line 500) and runs that
  exact append line on a task.md, because an earlier draft appended before `base_identity` and so
  put an empty section in `task.md`.
- Real pack check: `base_identity` sourced from the patched `worker.sh` and run on a copy of the
  W-0203 pack (`axiom.tar.gz`, `base.sha` = `41eecb59c7fe1860b36250861cf88a3d711d7e45`, archive
  SHA-256 `a6c5b09a243ab07bb583c71c6be1eb56689375f3ce1769fa37532fb0a5bdc1cd`) wrote
  `tree: be59b9e979454a1e766c9cd643411e1be4986b89`, equal to `git rev-parse 'HEAD^{tree}'` in the
  unpacked sandbox worktree, so a verifier can corroborate the synthetic base by tree id.

Limit: `archive_tree` assumes the pack archive has a single top-level `AXIOM-<sha>/` directory
(strip-components=1, W-0204); if tar or git fails it writes `tree: unavailable` and does not abort
the pack. The patch has not been applied to the website repository from here (no network access);
that remaining apply is the website-side deploy change this patch carries.

## S-0018 scope-manifest check (W-0254 rebased, W-0398)

`S-0018-scope-manifest.patch` applies with `git apply -p1` (or `patch -p1`) at the root of the
reviewed `host-manager` snapshot `3c8c17cd89a67e97c0586f35f2ab8e7e40ec6fa9`
(`/work/in/host-3c8c17cd89a67e97c0586f35f2ab8e7e40ec6fa9.tar.gz`, sha256
`a3f4aad0ee0ec1f97b2ef9142ee6964a4018eba5f5e938a95d9b0746d49806f7`). That snapshot does not
contain the check (no `scope_manifest`/`scope-note`/`_RECOVERY` text, no `test-manifest.sh`), so the
W-0254 change verified on base 9c31827a was rebased onto it:

- `deploy/company/company.sh`: `scope_manifest_paths`, `scope_manifest_in_archive`,
  `scope_manifest_check` and `scope_manifest_note`; `preflight()` calls `scope_manifest_check`
  after the archive is resolved and before the sha is printed, so a recovery-part item whose named
  `docs/*_RECOVERY.md` manifest is absent from the pinned base is refused with `missing scope
  manifest: ...`; `scope-note` subcommand added.
- `deploy/company/worker.sh`: a `scope-note` helper and the `## Scope manifest note (S-0018)` block
  in `task.md`, pointing at `/work/axiom/<manifest>` or warning that the base lacks it.
- `deploy/company/test-manifest.sh`: 12 checks, prints `scope-manifest check: 12 checks passed`.
- `.github/workflows/company.yml`: runs `test-manifest.sh` in the script test chain.

Verification: `git apply --check -p1`, `bash -n deploy/company/{company,worker,test-manifest}.sh`
and `bash deploy/company/test-manifest.sh` (12 checks passed) on a fresh copy of the snapshot.

Recorded run (W-0398, C-1617) on a fresh unpacked copy of that snapshot: `git apply --check -p1`
exit 0 and then a clean apply (`.github/workflows/company.yml`, `deploy/company/company.sh` and
`deploy/company/worker.sh` modified, `deploy/company/test-manifest.sh` new); `bash -n` exit 0 on
all three scripts; `bash deploy/company/test-manifest.sh` printed
`scope-manifest check: 12 checks passed`. In that patched copy `deploy/company/company.sh:538`
holds the refusal `missing scope manifest: $missing (recovery-part item $item); ...`, `:543`
`scope_manifest_note() { # item, sha: scope-note lines for task.md ...` and `:1356` the
`scope-note)` subcommand; `deploy/company/worker.sh:485-486` computes the note (`scope_note="$(scope-note "$item" "$sha")"`) and appends `## Scope manifest note
(S-0018)` to `task.md`; `deploy/company/test-manifest.sh:36,39` assert the two refusal messages
and `:44,47` the two scope-note texts. This is the evidence for parent item W-0200 (S-0018).

Snapshot `ccf7dbaf2cf8bd5faf53f39dd81fdddca807ed11` (also attached, newer) lacks the check as
well: the same grep is empty and it has no `test-manifest.sh`. The three `deploy/company/` hunks
apply to it unchanged (`git apply --check -p1 --exclude=.github/workflows/company.yml` exit 0);
only its single-line CI chain differs, so to land the check there append
`&& bash deploy/company/test-manifest.sh` after `bash deploy/company/test-guard.sh` on line 58 of

Re-run any patch here without the live server:
`bash company/host-manager/verify-host-patch.sh company/host-manager/S-0018-scope-manifest.patch
/work/in/host-<commit>.tar.gz`. It unpacks the snapshot into a temporary directory, checks and
applies the patch with `git apply -p1`, runs `bash -n` on every touched `.sh` and runs every
touched `deploy/**/test-*.sh`; it prints `verify: ok (...)` or exits non-zero with the apply error.
Checked here: 3c8c17cd prints `scope-manifest check: 12 checks passed` then `verify: ok
(S-0018-scope-manifest.patch patch=cfd7a889f38e files=4 bash-n=3 tests=1)`; ccf7dbaf exits 1 with
`error: patch failed: .github/workflows/company.yml:55`.
