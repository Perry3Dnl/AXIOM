# CI budget rules

GitHub Actions minutes and artifact storage are limited. Tests run locally first; CI
repeats only what a change can break.

- **Every matching PR** runs the cheap `host` job of each workflow: host build and
  AXIOM tests, with no Android SDK, emulator or artifacts.
- **Packaging and emulator jobs** (APK/AAB builds, Android emulator, screenshots) run
  only on `workflow_dispatch`, or once at the moment the `platform` label is added to
  a PR. Later pushes do not repackage; remove and re-add the label to package again.
  Other label events start nothing and cancel nothing.
- **Public preview releases** (`ui-android-native`, `ui-test-app`) are published only
  from a `workflow_dispatch` run with the `publish` input ticked (default off), so a
  diagnostic packaging run never replaces a release.
- **Artifacts** are uploaded only when a job fails or the run was dispatched, and kept
  for 2 days.
- **Every PR-triggered workflow** should have a `concurrency` group that cancels
  superseded runs of the same ref.
- **No duplicate triggers.** A change is checked on its PR and not again on push.
- **Nothing runs on a schedule.**

Speed and FPS numbers from hosted runners or emulators are not evidence about a phone.
