# AXIOM Runner for Android

Install the developer preview APK from the **Android app** GitHub Actions artifact.
Unzip the artifact, copy app-debug.apk to the phone and open it to install. Android
will ask whether that file-opening app may install an APK. This preview is debug
signed; it is not a Play Store release or a stable publisher signing identity.

Requires Android 9 (API 28) or later, ARM64 or x86_64. The APK includes both native
libraries. GitHub Actions builds both architectures and runs acceptance tests in an
Android 10 x86_64 emulator; physical ARM64 phones have not been tested.

Choose **Open .axiom program**, select a bytecode document, optionally fill Input,
then tap **Run selected program**. Or load one of the four bundled examples first.
The app can also receive content documents via Android's Open with interface where
the document provider supplies a matching MIME type. External documents never
execute automatically. The system picker works even when MIME association is absent.
Input is supplied before execution, one line per read; output appears when the run
finishes. Stop terminates the worker process. Leaving/destroying the activity also
ends an active run.

The APK contains the existing AXIOM interpreter compiled with the Android NDK as a
native shared library. Java supplies Android UI and host callbacks. Programs remain
portable AXIOM bytecode: they are not translated to C on the phone. No Python, C
compiler, terminal, root access or source checkout is required to run them.
Authoring .axc source remains a separate build-time step using compiler/axc.py.

The host offers Out, In, Rnd and Clock only. Other devices (including file access,
network, DHMP and screen capture) are unavailable and report !Deny. This app does not
claim Android native DHMP support. No network or broad storage permissions are
requested. A selected document is copied through Android's document picker to a
private cache file, then passed as a read-only descriptor to an isolated service.
The engine worker has a different Android UID with no app permissions; native
execution and crashes stay outside the UI process. This reduces exposure but is not
a proof that arbitrary hostile bytecode is safe. Use programs from trusted sources.

Preview limits: 4 MiB bytecode, 64 KiB UTF-8 input, 256 KiB output, 30 seconds per run.
Output is buffered. Hitting a limit or an engine failure is shown in Status.
Rotation restarts the screen and stops active work; selected files are not retained.
There is no background execution or persistent program storage in this preview.

All builds and execution for this work run on GitHub-hosted Actions, never the owner's
PC. The workflow compiles examples at build time, builds ARM64/x86_64 libraries and
tests numeric semantics, input, document import, invalid bytecode, Stop and recovery.
The test document provider is installed only with the emulator test APK.

Build on CI: install JDK 17, Gradle 8.11.1, Android SDK 35, NDK 27.2.12479018 and
CMake 3.22.1; run tools/build_android_assets.py, then gradle -p android :app:assembleDebug.
Production distribution needs a maintained release signing key and a release process.
