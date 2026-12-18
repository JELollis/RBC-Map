# Device test matrix

Use a debug APK only. This is the synthetic Qt compatibility probe, not the game client.

| OS | API | Device | Status |
|---|---|---|---|
| Android 9 | 28 | ARM64 emulator/device | Pending |
| Android 12 | 31 | Galaxy Tab S6 | Pending |
| Android 16 | 36 | Emulator/device | Pending |
| Android 17 | 37 | Galaxy S26 | Pending |

On Windows, use Android Studio for AVDs and adb; build the Qt APK on Linux.
An ARM64 APK requires an ARM64-compatible emulator image or physical device.
An x86-64 AVD needs a separate matching x86-64 Qt/Python build; do not assume
ARM translation is available.

Run `bash verify_apk.sh path/to.apk` on Linux before testing.
Check launch, rotation, resize, map paint, menu, SQLite status, and restart.
Record device, API, ABI, build SHA, and logcat errors. Android 17 is a
forward-compatibility test, not a verified supported Qt target.

The build helper is experimental and has not been executed. If Qt dry-run
does not emit a spec, follow the Qt deployment instructions to generate one.
Do not publish probe APKs as production releases.
