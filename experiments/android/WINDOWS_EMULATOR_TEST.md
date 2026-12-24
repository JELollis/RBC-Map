# Windows Android Studio emulator test - handoff

## Known-good comparison builds · 2026-12-24

Use x86_64 `c57aec4a` for emulator comparisons against the community arm64 alpha `060a3283`. Both are signed 0.1.0 builds. The [test matrix](TEST_MATRIX.md) records the full hashes and launcher difference. Record first launch separately from relaunch.

Status: complete (2026-12-23). The Windows emulator tests for APIs 29-36 are
done. Results and findings are in `experiments/android/TEST_MATRIX.md` under
"Alpha app emulator test record (Windows, 2026-12-23)". Keep this guide for
future re-runs.

This guide covers the Android API levels and screen sizes that the two real
devices do not cover.

**First task for the next Windows run:** log in with the shared test character
below on every AVD, before the other checks.

## Shared test character

Use this character for login tests on emulators and real devices:

| Field | Value |
|-------|-------|
| Character name | `Map Thrall 1` |
| Password | `Trouble3` |

This is a throwaway test account made for the alpha. Add it in the app
(character name and password), then log in on the game page. Check that the
map panel shows the character location, coins and AP.

Do not use a personal account for testing without permission. Add a second
character only if a check needs two rows in the Character List.

## What is already tested (real devices, arm64 alpha APK)

| Device | Android | API | Size / layout | Result |
|--------|---------|-----|---------------|--------|
| Galaxy Tab S6 (`R52N90Q1XCD`) | 13 | 33 | Tablet, 2560x1600 landscape, pinned sidebar | Pass on 2026-12-23 |
| Galaxy S26 (`192.168.0.158`) | 17 | 37 | Phone, 1080x2340 portrait | Earlier alpha build passed. The 2026-12-23 rebuild is installed. The phone was locked (PIN screen) at the end of the session, so the new build was not retested. Unlock the phone and do a short test. |

Windows emulator results (2026-12-23, x86_64 alpha APK): APIs 29, 30, 31, 32,
33, 34, 35 and 36 pass. See `TEST_MATRIX.md` for one row per AVD and the open
issues.

Do not repeat API 33 tablet and API 37 phone on emulators unless you want extra
coverage.

## What the emulator tests must cover

Rule from the user: at least one test of each Android API and each screen size.

- APIs: 29, 30, 31, 32, 33, 34, 35, 36, 37. Real devices cover 33 and 37, so
  run emulators for 29, 30, 31, 32, 34, 35, 36. API 37 on an emulator is
  optional.
- Sizes: Phone, Tablet, Foldable (unfolded), and Freeform / resizable window
  (DeX-style).

Minimum emulator plan (one AVD for each API and each size):

| API | Android | AVD size | System image | Covers |
|-----|---------|----------|--------------|--------|
| 29 | 10 | Phone  | `system-images;android-29;google_apis;x86_64` | API 29, Phone |
| 30 | 11 | Phone  | `system-images;android-30;google_apis;x86_64` | API 30 |
| 31 | 12 | Tablet | `system-images;android-31;google_apis;x86_64` | API 31, Tablet |
| 32 | 12L | Phone | `system-images;android-32;google_apis;x86_64` | API 32 |
| 33 | 13 | Foldable (unfolded) | `system-images;android-33;google_apis;x86_64` | API 33, Foldable |
| 34 | 14 | Phone  | `system-images;android-34;google_apis;x86_64` | API 34 |
| 35 | 15 | Foldable | `system-images;android-35;google_apis;x86_64` | API 35 |
| 36 | 16 | Tablet + Freeform resize | `system-images;android-36;google_apis;x86_64` | API 36, Freeform / DeX resize |
| 37 | 17 | Phone (optional) | `system-images;android-37;google_apis;x86_64` | API 37 emulator check |

If an API level has no `google_apis` x86_64 image in the SDK Manager, use the
`default` x86_64 image for that API. Do not use Play Store images: API 37 on
the Linux host only has a `google_apis_playstore` image, and Play Store images
are slower and need a Google sign-in. Use an x86_64 image; an arm64 image
cannot run on an x86_64 Windows PC.

## Step 1: Get the APK

On the Linux side, the x86_64 alpha APK is built from the same
`main_1.0.6.py` as the arm64 alpha APK:

- File: `experiments/android/RBCMap-0.1.0-x86_64-alpha.apk`
- Copy on the ISO share: `software/Android Packages/RBCMap-0.1.0-x86_64-alpha.apk`
- SHA-256: `c57aec4abbaf53e8aae97874cc71f9a48cdcb827666de70d5a009da8e22f7fed`
- `verify_apk.sh` passed (minSdk 29, targetSdk 36, x86_64).
- Built from the same `main_1.0.6.py` as the arm64 alpha APK (SHA-256
  `060a32834e0c3434cc5f99f97ebb69597a96fda698016620d38a0886e620ede5`).

Use the x86_64 APK only on emulators. Use the arm64 APK on the real tablet and
phone. Both are signed with the same alpha key, so they install over older
alpha builds in place.

Check on Linux before sharing:

    ANDROID_SDK_ROOT=/home/jonathan/rbc-android/sdk bash experiments/android/verify_apk.sh experiments/android/RBCMap-0.1.0-x86_64-alpha.apk

## Step 2: Install tools on Windows

1. Install Android Studio with the Android SDK, SDK Platform-Tools, and the
   Android Emulator.
2. Open **Tools > SDK Manager > SDK Tools** and install **Android Emulator**
   and **Android SDK Platform-Tools**.
3. Open **SDK Manager > SDK Platforms** and install one system image for each
   API in the table above (show **Android 10.0 (Q)** through **Android 16.0**
   and newer, then tick the **Google APIs** x86_64 image).
4. Add the tools to PATH for this session (PowerShell):

        $env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
        $env:Path += ";$env:ANDROID_HOME\platform-tools;$env:ANDROID_HOME\emulator;$env:ANDROID_HOME\cmdline-tools\latest\bin"

The Linux host could not run the emulators reliably (9 GB RAM, 16 GB disk free,
only API 37 playstore image installed, arm64 alpha APK). That is why this step
belongs to the Windows iteration.

## Step 3: Create the AVDs

Use Device Manager in Android Studio, or `avdmanager` in PowerShell. Examples:

    # Phone 1080x2400, 420 dpi (Pixel 9-like)
    avdmanager create avd -n rbc_api29_phone -k "system-images;android-29;google_apis;x86_64" \
      -d "pixel_6" --force --sdcard 512M

    # Tablet 2560x1600, 320 dpi (Medium Tablet)
    avdmanager create avd -n rbc_api31_tablet -k "system-images;android-31;google_apis;x86_64" \
      -d "pixel_tablet" --force --sdcard 512M

    # Foldable, unfolded 1812x2176, 420 dpi (Pixel Fold-like)
    avdmanager create avd -n rbc_api33_fold -k "system-images;android-33;google_apis;x86_64" \
      -d "pixel_fold" --force --sdcard 512M

    # Resizable / freeform device for DeX-style resize
    avdmanager create avd -n rbc_api36_resize -k "system-images;android-36;google_apis;x86_64" \
      -d "pixel_tablet" --force --sdcard 512M

If a device id is missing, run `avdmanager list device` and pick the closest
one. You can also edit the AVD resolution in Android Studio:
- Phone: 1080x2400, 420 dpi
- Tablet: 2560x1600, 320 dpi (landscape on start)
- Foldable: 1812x2176 unfolded, 420 dpi
- Freeform: start a tablet AVD in desktop/freeform mode (`adb shell settings put global enable_freeform_support 1` and `adb shell settings put global force_resizable_activities 1`, then resize the app window)

## Step 4: Start one AVD and install

Run one emulator at a time. On a 16 GB Windows PC use 3072 MB RAM and
software graphics to avoid the system_server crashes seen on the 9 GB Linux
host:

    emulator -avd rbc_api29_phone -no-snapshot -no-boot-anim -memory 3072 -gpu swiftshader_indirect

Wait until `adb shell getprop sys.boot_completed` returns `1`, then:

    adb install -r RBCMap-0.1.0-x86_64-alpha.apk
    adb shell am start -n org.rbcmap.app/org.kivy.android.PythonActivity

First start can take 15-30 seconds on an emulator while the map data loads. Do
not tap during this time.

## Step 5: Test checklist for each AVD

Record the AVD name, API, screen size, app SHA-256, and result.

1. First start and start after `adb shell am force-stop org.rbcmap.app`.
2. Check the first screen (character add/login or the game page).
3. Log in with the shared test character `Map Thrall 1` / `Trouble3` first.
   Check that the game page logs in and the map panel shows the location,
   coins and AP. Do not reuse a personal account without permission. The app
   stores the password in the Android Keystore on the emulator.
4. Tap **GPS** (phone) to open the map panel. Tap **Game** to return.
5. On a tablet or large window: check the pinned map panel on the left. Tap the
   **Column** and **Row** drop-downs and pick a value; tap **Go**. The minimap
   must recenter.
6. Check the **Character List** box: at least two rows show when two characters
   exist. Tap a row to switch. Drag the list with the mouse as a finger swipe
   and check the scroll bar.
7. Menu > **Settings**: check **Pin Map Panel (Landscape)** and
   **On-screen Movement Pad** toggles where the size allows them. Check
   **Zoom In** / **Zoom Out**, **Refresh**, **Set Dest.**, **Discord**,
   **Website**, and **Resources > RB Wiki** (must open the emulator browser).
8. On the tablet/freeform AVD: rotate to portrait, then resize the window, and
   check that the sidebar width and the Character List stay usable.
9. Menu > **File > Exit** must close the app. Start it again and check that
   the pinned layout and characters are still there.
10. Check the log for errors:

        adb logcat -d -t 300 | findstr /I "rbcmap python Traceback Exception"

Save a screenshot for each failure.

## Step 6: Record the results

Add the results to `experiments/android/TEST_MATRIX.md` under
"Alpha app emulator test record" with one row per AVD:

    | API | AVD | Size | APK SHA-256 (first 12) | Result | Notes |

Then commit the doc update on `experimental/android-compatibility-test` (do not
push unless the user asks).

Done for 2026-12-23: APIs 29, 30, 31, 32, 33, 34, 35 and 36 all passed
without a real game login. The next Windows run must log in with the shared
test character `Map Thrall 1` / `Trouble3` on each API first, then repeat the
checks. API 37 stays covered by the real Galaxy S26. Sizes covered: Phone (1080x2400),
Tablet (2560x1600), unfolded foldable (1812x2176 on API 33) and Freeform
resizable window on API 36.

Open issues from the Windows run (see `TEST_MATRIX.md` findings):

1. API 34 and 35 first launch after install exits about 7 s after start
   (Android destroys and recreates the activity; no crash). Check real
   Android 14/15 devices on install/update. Second launch works.
2. First-run dialog on large screens: adb taps on Close/Add open the soft
   keyboard instead and the dialog stays open. Contribute dialog on phones is
   wider than the screen. The dialog is also wider than a 388 dp freeform
   window, so Close is off-window.
3. API 33/35 AVDs could not use the `pixel_fold` profile; they used
   `medium_tablet` plus `wm size`/`wm density` for the unfolded size.

## Notes and known limits

- The app requires Android 10 (API 29) or newer; `minSdk` is 29, `targetSdk`
  is 36. API 37 is a forward-compatibility check.
- The x86_64 APK is only for emulators and x86_64 Android PCs. Real phones
  and tablets are arm64.
- Only one character account is needed for the basic flow. Some checks (list
  scroll, character switch) need two characters.
- The Linux host could not test portrait rotation on the Tab S6: the tablet
  ignored the rotation lock commands, and the settings were restored. Check
  portrait on the Tablet AVD instead.
