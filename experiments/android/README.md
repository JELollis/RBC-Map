# Android compatibility experiment

This is a standalone Qt Widgets smoke test, not a port of the playable RBC Map.
It intentionally does not load accounts, production databases, or game services.
The desktop 1.0.6 source is unchanged.

## Build on Linux

Use matching PySide6 and Shiboken Android aarch64 wheels and host PySide6
(version 6.11.2 baseline), JDK 17, and the SDK/NDK required by that Qt release.
See https://doc.qt.io/qtforpython-6.11/deployment/deployment-pyside6-android-deploy.html.

From this directory, in a Python virtual environment:

    pip install PySide6==6.11.2
    pyside6-android-deploy --name "RBC Map Android Probe" --wheel-pyside=/absolute/path/to/pyside6.whl --wheel-shiboken=/absolute/path/to/shiboken6.whl --sdk-path=/absolute/path/to/sdk --ndk-path=/absolute/path/to/ndk --force

Install the resulting debug APK with adb install -r PATH_TO_APK.
Do not distribute it as a production release.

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
