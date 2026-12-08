# Android droplet development builds

Android upgrades require the same package name and signing certificate, plus a compatible version code. The physical scene retains `nl.perry3d.axiom.physicalscene`; CI stamps its run number into the Android version code and visible HUD. Older APKs were signed with fresh disposable keys, so a one-time uninstall is unavoidable when migrating to the persistent identity.

## Installable development build

Owner instruction: producing the current droplet test APK must not require
signing-secret setup. The workflow uses a configured persistent identity when
both secrets are available. Otherwise it generates a temporary development key,
packages and verifies `AXIOM-Droplets.apk`, and discards the key after packaging.
The app label is AXIOM Droplets; native source uses the adaptive matter/acoustic
kernels, never the old particle preview.

A temporary certificate cannot update an installed APK signed with another key.
For that development build, Android may require uninstalling the older physical
scene app once before installation. This fallback makes no update-continuity
promise. APK alignment, signature verification and native-package audit remain
mandatory.

## Optional persistent identity setup

On a trusted local machine with GitHub CLI (authenticated with repository admin access), OpenSSL and JDK keytool, run:

```sh
sh ui/apps/physical-scene/setup-signing.sh
```

The script generates a dedicated PKCS12 key and random password locally, sends them directly to encrypted GitHub Actions secrets, and retains a private backup under ~/.axiom/physical-preview-signing. Keep that backup secure. Never commit or attach the private key or password. If secrets already exist, the script refuses to overwrite them. Recover from the original backup if setup is interrupted; do not generate a replacement identity.

Secrets: AXIOM_PHYSICAL_KEYSTORE_B64 and AXIOM_PHYSICAL_STORE_PASSWORD. Alias: physical-preview.

Persistent identity setup is optional for development builds. Once configured, push the next change. Uninstall the last disposable-key APK once, install the first persistent-key APK, then install newer builds directly over it. Compare signing-certificate.txt SHA-256 certificate digests across builds to verify continuity. This does not implement an in-app updater; it enables Android's standard package update flow.

The key is intended for this development app, not Play Store distribution. Do not rotate or delete it without a deliberate migration.
