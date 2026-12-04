# Hosted UI regression fixture

This is a first AXIOM-language migration of state, hit testing and sampled pixel checks from the older hosted software Lab. It calls production functions directly. It is not a test of the current native Android application or Buoyancy Lab physics, and does not replace the full RGB/patch-protocol oracle in test_lab.py.

From the repository root, using the existing transitional compiler and host:

```sh
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sed '/^main =/,$d' ui/renderer/counter.axc > "$tmp/lab.axc"
sed '/^main =/,$d' ui/renderer/lab.axc >> "$tmp/lab.axc"
cat ui/renderer/regression/lab_fixture.axc >> "$tmp/lab.axc"
make -C axiom_adapter axiom-host
python3 compiler/axc.py "$tmp/lab.axc" -o "$tmp/lab.axiom"
axiom_adapter/axiom-host "$tmp/lab.axiom"
```

Expected stdout: `PASS hosted lab hit boundaries, state replay and sampled pixels` followed by a newline. Any failed assertion must fail the run. No APK, image files or uploaded artifacts are needed.

The source composition is temporary until the production functions can be imported with the native module system and built through the AXIOM test runner. No new Python source is introduced. Existing compiler dependency is explicitly transitional. The old test_lab.py requires the generated Android lab.axiom asset; a missing asset is a setup failure, not a renderer verdict.

Status: authored, not compiled or executed by GPT. Run locally before registering in the default suite. Next steps: full patch-stream replay with bounded termination, independent full framebuffer oracle, idle dirty-region assertions, then native app touch/drag fixtures against the emitted code. Do not claim mobile performance from hosted tests.
