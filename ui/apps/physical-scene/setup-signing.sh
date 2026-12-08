#!/bin/sh
# Run locally, authenticated as a repository administrator. Never in public CI.
set -eu
umask 077
repo=Perry3Dnl/AXIOM
dir=${1:-"$HOME/.axiom/physical-preview-signing"}
mkdir -p "$dir"
chmod 700 "$dir"
gh auth status
if [ ! -e "$dir/key.p12" ] && [ ! -e "$dir/password" ]; then
  openssl rand -hex 32 > "$dir/password"
  AXIOM_ANDROID_STORE_PASSWORD=$(cat "$dir/password")
  export AXIOM_ANDROID_STORE_PASSWORD
  keytool -genkeypair -storetype PKCS12 -keystore "$dir/key.p12" -storepass:env AXIOM_ANDROID_STORE_PASSWORD -keyalg RSA -keysize 3072 -validity 10000 -alias physical-preview -dname "CN=AXIOM Physical Preview"
fi
test -s "$dir/key.p12" && test -s "$dir/password"
AXIOM_ANDROID_STORE_PASSWORD=$(cat "$dir/password")
export AXIOM_ANDROID_STORE_PASSWORD
keytool -list -keystore "$dir/key.p12" -storepass:env AXIOM_ANDROID_STORE_PASSWORD -alias physical-preview
# Do not replace an existing remote signing identity with a newly generated one.
existing=$(gh secret list --repo "$repo" --json name --jq '.[].name')
if printf '%s\n' "$existing" | grep -Eq '^AXIOM_PHYSICAL_(KEYSTORE_B64|STORE_PASSWORD)$'; then
  echo "Signing secret already exists. Refusing to overwrite it automatically." >&2
  exit 1
fi
base64 < "$dir/key.p12" | tr -d '\n' | gh secret set AXIOM_PHYSICAL_KEYSTORE_B64 --repo "$repo"
gh secret set AXIOM_PHYSICAL_STORE_PASSWORD --repo "$repo" < "$dir/password"
echo "Persistent preview signing configured. Securely back up $dir."
