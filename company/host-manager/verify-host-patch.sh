#!/bin/bash
# Re-verify a host-manager patch kept under company/host-manager/ against a reviewed host snapshot
# tarball, without the live server: unpack, git apply -p1, bash -n every touched script, and run
# every touched deploy/**/test-*.sh. Usage: verify-host-patch.sh PATCH SNAPSHOT.tar.gz
set -euo pipefail
patch_file="${1:?usage: verify-host-patch.sh PATCH SNAPSHOT.tar.gz}"
snapshot="${2:?usage: verify-host-patch.sh PATCH SNAPSHOT.tar.gz}"
patch_file="$(cd "$(dirname "$patch_file")" && pwd)/$(basename "$patch_file")"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
tar xzf "$snapshot" --no-same-owner -C "$work"
cd "$work"
git init -q .
git add -A && git -c user.email=verify@local -c user.name=verify commit -qm snapshot
git apply --check -p1 "$patch_file"
git apply -p1 "$patch_file"
mapfile -t touched < <(git status --porcelain | sed 's/^...//')
[ "${#touched[@]}" -gt 0 ] || { echo "verify: patch changed nothing" >&2; exit 1; }
sh_count=0; test_count=0
for f in "${touched[@]}"; do
  case "$f" in
    *.sh) bash -n "$f"; sh_count=$((sh_count + 1))
          case "$(basename "$f")" in
            test-*.sh) echo "== $f"; bash "$f"; test_count=$((test_count + 1)) ;;
          esac ;;
  esac
done
printf 'verify: ok (%s patch=%s files=%s bash-n=%s tests=%s)\n' \
  "$(basename "$patch_file")" "$(sha256sum "$patch_file" | cut -c1-12)" \
  "${#touched[@]}" "$sh_count" "$test_count"
