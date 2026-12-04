# CI budget rules

GitHub Actions minutes and artifact storage are limited. Tests run locally first; CI
repeats only what a change can break.

- **Every matching PR** runs the cheap `host` job of each workflow: host build and
  AXIOM tests, with no Android SDK, emulator or artifacts.
- **Packaging and emulator jobs** (APK/AAB builds, Android emulator, screenshots) run
  only on `workflow_dispatch`, or on a PR that carries the `platform` label. Adding
  the label starts them; removing it stops them on later pushes.
- **Public preview releases** (`ui-android-native`, `ui-test-app`) are published only
  from a `workflow_dispatch` run.
- **Artifacts** are uploaded only when a job fails or the run was dispatched, and kept
  for 2 days. Artifacts that one job hands to the next (`runtime-bundles`) are kept
  for 1 day.
- **Every workflow** has a `concurrency` group that cancels superseded runs of the
  same ref.
- **No duplicate triggers.** A change is checked on its PR and not again on push.
- **Nothing runs on a schedule.**

Speed and FPS numbers from hosted runners or emulators are not evidence about a phone.
