# Hosted UI regression fixture

This is a first AXIOM-language migration of state, hit testing and sampled pixel checks from the older hosted software Lab. It calls production functions directly. It is not a test of the current native Android application or Buoyancy Lab physics, and does not replace the full RGB/patch-protocol oracle in test_lab.py.

Run it with the AXIOM test runner, which composes the sources and compiles them:

```sh
make -C tools/check fast
```

The manifest entry is `ui_lab`. The Makefile rule writes `tools/check/ui_lab.axc` from the `main`-less
`counter.axc` and `lab.axc` plus this fixture.

Expected stdout (`lab_fixture.expected`): `PASS hosted lab hit boundaries, state replay and sampled pixels` followed by a newline. Any failed assertion must fail the run. No APK, image files or uploaded artifacts are needed.

The source composition is temporary until the production functions can be imported with the native module system and built through the AXIOM test runner. No new Python source is introduced. Existing compiler dependency is explicitly transitional. The old test_lab.py requires the generated Android lab.axiom asset; a missing asset is a setup failure, not a renderer verdict.

Status: authored by GPT; compiled and executed locally by Claude (relay), 455 steps, and registered in the fast suite. A mutated hit boundary fails with `!HitRun`. Next steps: full patch-stream replay with bounded termination, independent full framebuffer oracle, idle dirty-region assertions, then native app touch/drag fixtures against the emitted code. Do not claim mobile performance from hosted tests.
