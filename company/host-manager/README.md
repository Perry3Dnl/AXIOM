# Host-manager patches

The server-side company scripts (`worker.sh`, `company.sh`, the worker pack builder) live in the
website repository under `deploy/company/`, not in this repository. AXIOM workers can only publish
changes here, so a change needed in those scripts is kept as a patch against the reviewed
host-manager source snapshot until it is applied there.

| Patch | Item | Snapshot | What it changes |
|---|---|---|---|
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
