# Android compatibility experiment

This is a standalone Qt Widgets smoke test, not a port of the playable RBC Map.
It intentionally does not load accounts, production databases, or game services.
The desktop 1.0.6 source is unchanged.

## Linux Mint host setup

Run from this directory:

    bash install_requirements.sh
    source .venv/bin/activate

The installer uses sudo for apt only and installs Python packages in a local
virtual environment. It assumes a current Ubuntu-based Mint release with
OpenJDK 21 available. SDK/NDK and matching Android wheels remain explicit
prerequisites; the installer reports missing paths rather than guessing versions
or accepting SDK licenses on your behalf. Follow the pinned Qt deployment docs.
The installer has not yet been run on Mint.

## Build on Linux

Use matching PySide6 and Shiboken Android aarch64 wheels and host PySide6
(version 6.11.2 baseline), JDK 21 (subject to the pinned deployment tool requirements), and the SDK/NDK required by the PySide6 deployment tool. Check 16 KB native library alignment for newer devices.
See https://doc.qt.io/qtforpython-6.11/deployment/deployment-pyside6-android-deploy.html.

From this directory, in a Python virtual environment:

    pip install PySide6==6.11.2
    pyside6-android-deploy --name "RBC Map Android Probe" --wheel-pyside=/absolute/path/to/pyside6.whl --wheel-shiboken=/absolute/path/to/shiboken6.whl --sdk-path=/absolute/path/to/sdk --ndk-path=/absolute/path/to/ndk --force

Install the resulting debug APK with adb install -r PATH_TO_APK.
Do not distribute it as a production release.

## Android SDK baseline

Minimum supported OS: Android 9 (API 28), ARM64. Target Android 16 (API 36), the highest OS listed by Qt 6.11; newer OS versions require device testing. Qt 6.11 supports API 28–36:
https://doc.qt.io/qtforpython-6.11/overviews/qtdoc-supported-platforms.html

The generated buildozer.spec must contain the following under [app]:

    android.minapi = 28
    android.api = 36

Use the deployment tool's generated configuration and retain its pinned
python-for-android revision. If regenerating the spec, reapply the minimum.
Before installing or publishing any APK, verify the actual manifest:

    apkanalyzer manifest min-sdk PATH_TO_APK

Also run `apkanalyzer manifest target-sdk PATH_TO_APK`. The results must be 28 and 36 respectively. If the pinned PySide6 deployment tool cannot build against API 36, stop and resolve the toolchain mismatch rather than silently lowering the target. This is a documented build requirement, not a claim
that the current deployment tool automatically applies it. Do not release
an APK until the manifest and both devices have been checked.

## Device acceptance

- Galaxy S26 and Tab S6: launch, rotate, resize (including DeX if available).
- Verify grid, route line, compass, menu, and navigation panel.
- Verify the SQLite status reads OK; restart and repeat.
- Confirm wide/compact layout changes without crashing.

## Next gates

1. Validate native QtWebView or Android WebView integration, including JS callbacks,
   cookies, navigation, and session isolation. QtWebEngine is not an Android target.
2. Extract browser and credential interfaces from main_1.0.6.py; keep desktop
   implementations intact. Use Android Keystore-backed storage; never silently
   fall back to plaintext credentials.
3. Port real map widgets and actions, then add compact overlay navigation.
4. Run desktop regression checks and device tests before merging.

The probe uses a synthetic grid and a simple collapsible panel, not the actual
map or final phone overlay. No APK or device test has been verified yet.
