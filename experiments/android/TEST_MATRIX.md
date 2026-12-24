# Device test matrix

## Known-good community alpha · accepted 2026-12-24

The reference APK is the signed arm64 0.1.0 build `060a3283`. The x86_64 build `c57aec4a` is the emulator counterpart. Full hashes and device results appear in the alpha records below. The maintainer reports positive feedback from web-link testers. This designation adds no new device results.

Both packages run the same application source. Inspection of `assets/private.tar` showed that arm64 runs it directly as `main.py`, while x86_64 uses `android_entry.py` as `main.py` to load `main_1.0.6.py`. Repeat startup checks on arm64 when changing packaging.

Use a debug APK only. This is the synthetic Qt compatibility probe, not the game client.

Minimum SDK is now 29 (Android 10). It was raised from 28 on 2026-12-20 after
Android 9 testing failed at native library load (see below). Earlier records in
this file that say min-sdk 28 describe builds from before that change.

| OS         | API | Device                | Status  |
|------------|-----|-----------------------|---------|
| Android 9  | 28  | ARM64 emulator/device | Unsupported: native libs need API 29+ (arm64 not tested on Android 9, expected to fail) |
| Android 9  | 28  | Medium Tablet x86_64 emulator | Fail: app does not start (native load error, see below) |
| Android 10 | 29  | Medium Tablet x86_64 emulator | Pass: self-test 68/68 |
| Android 12 | 31  | Medium Tablet x86_64 emulator | Pass: self-test 68/68 (wide layout) |
| Android 12 | 31  | Galaxy Tab S6         | Pending (physical device) |
| Android 16 | 36  | Medium Tablet x86_64 emulator | Pass: self-test 68/68 (wide layout) |
| Android 17 | 37  | Galaxy S26            | Pass    |
| Android 17 | 37  | Pixel 3 XL x86_64 emulator | Blocked: emulator package service crashes (host has 9.7 GB RAM, 7.3 GB used); not a probe failure |

On Windows, use Android Studio for AVDs and adb; build the Qt APK on Linux.
An ARM64 APK requires an ARM64-compatible emulator image or physical device.
The Android emulator's QEMU2 on an x86_64 host refuses arm64 system images
("Avd's CPU Architecture 'arm64' is not supported by the QEMU2 emulator on
x86_64 host"). Use the separate x86_64 probe APK
(`RBCMapAndroidProbe-0.1-x86_64-debug.apk`, built in
`/home/jonathan/rbc-android/probe-x86_64` with the official PySide6 6.12
`android_x86_64` wheels) with an x86_64 system image on this host.

### Android 9 vs Android 10 native library result (2026-12-20)

On the API 28 x86_64 emulator the x86_64 probe installs and starts Python,
but `libshiboken6.abi3.so` fails to load:

    QtLoader: Can't load '.../lib/x86_64/libshiboken6.abi3.so'
    UnsatisfiedLinkError: dlopen failed: unknown reloc type 16

The official PySide6/Shiboken 6.12 Android bindings are built with native
API 35 (`.note.android.ident` = 0x23); the Qt libraries are built with API 28
(0x1c). The x86_64 `libshiboken6` contains one `R_X86_64_DTPMOD64` (type 16)
relocation and the aarch64 `libshiboken6` has six `R_AARCH64_TLSDESC`
relocations. Android's linker supports ELF TLS only from API 29 (Android 10),
so Android 9 rejects these libraries. The arm64 build was not tested on an
Android 9 device; it likely fails the same way. On Android 10 (API 29)
x86_64 the same APK runs and the self-test passes 68/68 (wide layout,
2560x1600 at 320 dpi = 1280x800 dp).

Decision (2026-12-20): raise `android.minapi` to 29 and make `verify_apk.sh`
expect min-sdk 29. Android 9 is not a supported target for the Qt 6.12
build.

Virtual device pass (2026-12-21, x86_64 APK, Medium Tablet 2560x1600 at
320 dpi = 1280x800 dp, wide layout):

- Android 10 (API 29): self-test 68/68 PASS.
- Android 12 (API 31): self-test 68/68 PASS.
- Android 16 (API 36): self-test 68/68 PASS. The slow emulator showed
  "Pixel Launcher isn't responding" and "System UI isn't responding" dialogs;
  tapping Wait dismissed them and did not affect the probe.
- Android 17 (API 37) Pixel 3 XL phone AVD: could not install the APK. The
  emulator's system_server restarted during install ("Failure calling service
  package: Broken pipe (32)", "Can't find service: package") because the host
  laptop was low on RAM (9.7 GB total, 7.3 GB used). This is an emulator/host
  limit, not a probe failure; the physical Galaxy S26 already passes Android
  17. The API 29/31/36 images and test AVDs were deleted after their tests to
  save disk space.

Rebuilt APKs with min-sdk 29 (both pass `verify_apk.sh`, min-sdk 29,
target-sdk 36):

- arm64-v8a: `172,557,415` bytes, SHA-256
  `4f551fd12a450a0b46ffab9b0774714661e9750ef22927443a96be7275d0ae9f`.
  Galaxy S26 (Android 17): self-test 68/68 PASS.
- x86_64: `174,668,824` bytes, SHA-256
  `3cd9309db18d4b4fe429e44b55a3bd5d8eadb6dfb4384012d9abb7eaeb5a0579`.
  Medium Tablet API 29 x86_64 emulator (Android 10): self-test 68/68 PASS.

Run `bash verify_apk.sh path/to.apk` on Linux before testing.
Check launch, rotation, resize, map paint, menu, SQLite status, and restart.
Record device, API, ABI, build SHA, and logcat errors. Android 17 is a
forward-compatibility test, not a verified supported Qt target.

## Test record: Galaxy S26 (SM-S942U), Android 17, arm64-v8a

Debug APK, min-sdk 28, target-sdk 36, `verify_apk.sh` passed.

| Check                          | Result                                                                                                                                                       |
|--------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Launch                         | Pass after dismissing the Android App Compatibility warning                                                                                                  |
| Grid and route paint           | Pass                                                                                                                                                         |
| Menu open and close            | Pass                                                                                                                                                         |
| Navigation panel (wide layout) | Pass                                                                                                                                                         |
| SQLite status                  | Pass (`App-local storage and SQLite: OK`)                                                                                                                    |
| Restart persistence            | Pass                                                                                                                                                         |
| DeX resize, compact and wide   | Pass; wide probe matches window size                                                                                                                         |
| Phone rotation                 | Pass; window 360 dp in portrait and 780 dp in landscape; Qt panel docks beside the map; wide web overlay on real game pages (local spec `orientation = all`) |

Known issues on this device:

- The debug build shows the "debuggable app" compatibility warning. Expected.
- The 16 KB compatibility warning lists bundled Qt libraries that are not
  16 KB aligned (for example `libQt63DQuickScene2D_arm64-v8a.so`). Harmless on
  this device, but blocks 16 KB-page kernels. Fixing it needs Qt/PySide wheels
  rebuilt with 16 KB ELF alignment.
- `libpenguin.so` not found appears in logcat. Harmless Samsung line.
- Clipboard access is denied while the app is not in focus. Expected Android
  behavior.

The build helper and `--dry-run` path were not used for this build. The APK
was built with `pyside6-android-deploy --keep-deployment-files`, then the
generated `buildozer.spec` was patched and rebuilt with
`python -m buildozer android debug` (see README).

Do not publish probe APKs as production releases.

## WebView probe checks

Qt 6.12 `QWebView` (`PySide6.QtWebView`) uses Android WebView on device.

| Check                                  | Host (Linux QtWebEngine) | Galaxy S26                                              |
|----------------------------------------|--------------------------|---------------------------------------------------------|
| Page load with `loadHtml`              | Pass                     | Pass                                                    |
| `runJavaScript` result callback        | Pass                     | Pass                                                    |
| Page JavaScript runs                   | Pass                     | Pass                                                    |
| `setCookie` visible to JavaScript      | Pass                     | Pass                                                    |
| `cookieAdded` signal                   | Pass                     | Pass (native cookie only)                               |
| `setUrl` navigation and `goBack`       | Pass                     | Pass                                                    |
| Two `QWebView` instances share cookies | Pass (shared store)      | Pass (shared store)                                     |
| `deleteAllCookies` clears cookies      | Pass                     | Pass                                                    |
| `cookieRemoved` signal                 | Pass                     | Fail: not emitted within 1.2 s after `deleteAllCookies` |

The shared cookie store means two views are not session-isolated. The real app
must clear or swap cookies when switching characters. On Android,
`deleteAllCookies()` clears cookies but does not emit `cookieRemoved`; do not
rely on that signal. The page's JavaScript cookie did not emit `cookieAdded`
on Android either; the native `setCookie` call did.

## Browser interface probe (gate 1)

`WebViewProbe` in `main.py` now uses `AndroidBrowserBackend` for both views.
It also checks cookie value retrieval: `set_cookie()` values come from the
pending call, and cookies added outside `set_cookie()` (native `setCookie`
simulating a server `Set-Cookie`) get their value through JavaScript
`document.cookie`.

Result on Galaxy S26 (Android 17): all 15 checks pass. The page loads and
the JS callback, page JavaScript, and `toHtml` work. JavaScript sees both the
JS cookie and the cookie from `setCookie`. The `cookieAdded` signal carries
the value from `setCookie`, and JavaScript retrieves the cookie value.
Navigation with `setUrl` advances the navigation ID. With history enabled,
`goBack` restores the first page. Both backends share the cookie store.
The second sees the first backend's cookie, and `clear_cookies` clears it.

Not tested on device: HttpOnly cookies are not visible to JavaScript, so their
value stays `None`; this is a documented gap. The build is debug-only and
`verify_apk.sh` passed (min-sdk 28, target-sdk 36).

## Web overlay injection and browser zoom (gate 4 follow-up)

`web_overlay.py` injects the map/navigation overlay into the website with JS/CSS
injection: a `<style>` element plus a DOM element in the page. The map image is
the real `MapState.render_map(300)` PNG. Overlay zoom buttons set the browser
page zoom (`document.documentElement.style.zoom`), the same function as
`AndroidBrowserBackend.set_zoom_factor()`; they do not change the 3x3 map. On a
large screen (`>= 700` CSS pixels) the overlay switches to the wide PC-style
side panel; on a phone it stays compact. `apply_css()` injects theme CSS with
JSON-encoded data.

Host checks (`check_browser_backend.py`, `check_web_overlay.py`): pass. The
overlay check runs desktop at 900x700 (wide layout) and Android QtWebView at
360x640 (compact layout), including map image, collapse/expand, zoom buttons,
action polling into `MapState`, state updates back to the page, and
re-injection plus zoom persistence after navigation.

| Check (S26 `WEBVIEW_PROBE`)                             | Galaxy S26                       |
|---------------------------------------------------------|----------------------------------|
| Overlay injected into website (style + DOM + wide rule) | Pass (compact, width 336)        |
| Overlay shows rendered map (PNG data URL)               | Pass                             |
| Custom CSS injected into website                        | Pass                             |
| Overlay layout adapts to screen size                    | Pass (wide=False, width 336)     |
| Overlay shows current location                          | Pass (`Location: Kraken & 21st`) |
| Overlay browser zoom controls present                   | Pass                             |
| Overlay zoom controls set browser zoom                  | Pass (`1.1` -> `1.0`)            |
| Overlay action reaches map state                        | Pass                             |
| Backend zoom drives website zoom                        | Pass (`1.5`)                     |
| Overlay re-injected after navigation                    | Pass                             |

Real game page HTML fixtures (`game_pages.py`: bank, tavern, transit and
tavern, hidden guild; session tokens replaced with a dummy value) are used for
the overlay checks. The probe verifies the real page loads (title, 3x3 grid,
forms), the overlay is a direct child of `body` and leaves `#main` intact, and
the overlay stays inside the viewport. Page zoom now sets the overlay's own
`zoom` to `1 / factor`, so the overlay keeps its screen size and stays inside
the viewport at zoom 1.5 (this failed before the fix on the real page).

The compact layout is verified on the S26 (portrait, width 336); the wide
PC-style layout is verified on the S26 in landscape (width 719) and on the
host at 900x700. A large-format device (tablet) is still pending.

Visual check on the S26 (2026-12-20): the minimized `RBC Map` bar is visible
on the real bank and tavern pages. Tapping `Expand` on the real guild page
shows the full panel (map, routes, location, destination combo, Recenter,
zoom) inside the viewport. In landscape the wide overlay is at the left on
the real page. The probe WebView area is short in landscape (viewport
719x145 CSS px) because the probe status label sits below it; the real app
has no such label. The overlay starts collapsed and resets on each page load.

New S26 probe checks (all pass): real game page loaded (title, 10 cells,
10 forms), overlay leaves game page intact (body child, `#main` unchanged),
overlay stays inside viewport, and the real tavern/transit/guild pages keep
their content and the overlay (marker, cells, overlay, in viewport). WebView
probe total: 31 checks.

The 6.12.0 APK with the WebView probe was built and checked locally:
`verify_apk.sh` passed (min-sdk 28, target-sdk 36), `zipalign -c -P 16` passed,
and all bundled ELF libraries use 16 KB LOAD alignment. PySide6 6.12.0 wheels
need Python 3.14 (`libshiboken6.abi3.so` links `libpython3.14.so`), so the
build uses `python3==3.14.2,hostpython3==3.14.2`.

On the Galaxy S26 (Android 17):

- Installed over the old probe after uninstalling the old package (signing key
  changed). The app starts; Qt starts and Python initializes.
- First launch crashed with `UnsatisfiedLinkError: No implementation found for
  QtAndroidWebViewController.c_onProgressChanged` because the WebView plugin
  was not loaded. Android then showed an "Uninstall WebView updates?" dialog;
  this is not a WebView version problem. Choose Cancel.
- Fixes: call `QtWebView.initialize()` before `QApplication`; add `WebView` to
  `--qt-libs` and `plugins_webview_qtwebview_android` to `--load-local-libs`
  in `p4a.extra_args` so QtLoader loads the plugin (otherwise its JNI methods
  stay unregistered).
- `runJavaScript` callbacks run off the GUI thread on Android, so
  `QTimer.singleShot()` inside them fails with "current thread's event
  dispatcher has already been destroyed". The probe now emits a queued signal
  to continue on the GUI thread.
- Final APK: launch, map paint, Menu open, SQLite status (`OK`), and restart
  persistence pass. No 16 KB compatibility warning appeared on launch, and
  the device log has no 16 KB warning. Note: this phone runs with 4 KB pages (`getconf PAGE_SIZE` = 4096), so a true 16
  KB-page kernel was not tested.
- WebView probe results are in the table above; all checks pass except the
  `cookieRemoved` signal.
- Rotation passes on the current build (local spec `orientation = all`): the
  window widens to 780 dp in landscape, the Qt Navigation panel docks beside
  the map (`overlay inside workspace: 376,0 355x142 in 731x142`), and the web
  overlay uses the wide layout (`wide=True width=719`). DeX resize was not
  retested for this build (it passed on 6.11.2).

## Credential probe (gate 2)

`AndroidCredentialBackend` uses Android Keystore AES-256-GCM through the Java
helper `AndroidCredentialVault`; SharedPreferences stores only base64
ciphertext. The probe runs inline in the main window.

| Check                                     | Host (fake vault)  | Galaxy S26 |
|-------------------------------------------|--------------------|------------|
| Backend created via pyjnius               | N/A (fails closed) | Pass       |
| No plaintext fallback flag                | Pass               | Pass       |
| Absent secret returns None                | Pass               | Pass       |
| Set/get secret                            | Pass               | Pass       |
| Overwrite secret                          | Pass               | Pass       |
| Empty secret rejected                     | Pass               | Pass       |
| Existing secret kept after rejected write | Pass               | Pass       |
| Namespaces isolated                       | Pass               | Pass       |
| Delete secret                             | Pass               | Pass       |
| Delete absent secret succeeds             | Pass               | Pass       |
| Persistent marker after restart           | N/A                | Pass       |

On the Galaxy S26 (Android 17), `CREDENTIAL_PROBE` logged PASS for all checks (including
`persistent marker after restart`). After the first run,
`run-as ... cat shared_prefs/rbc_map_credentials.xml` contained one entry whose
value was base64 ciphertext; the plaintext marker did not appear in
SharedPreferences (it exists only in the probe source). `keyring` is not
installed on the host venv, so `desktop_credential_backend.py` is checked with a
fake keyring by `check_credential_backend.py`.

The WebView probe was rerun after adding pyjnius and the Java helper: all
checks still pass on the S26.

## Map widget and compact overlay probe (gate 3)

`map_widget.py` ports the desktop minimap rendering, info/compass routing,
recenter/click-recenter/go-to-location and destination actions. The game board
is fixed at 3x3, so the mobile map has no zoom.
`map_data.py` uses the real 102-column/102-row street tables with sample
locations. `CompactNavigationOverlay` is a child panel over the map and starts
minimized to an Expand bar so the map stays visible on the phone.

Host checks (`check_map_widget.py`, offscreen): pass.

| Check (S26 inline `MAP_PROBE`)                    | Galaxy S26 |
|---------------------------------------------------|------------|
| Real street tables loaded (102 columns, 102 rows) | Pass       |
| Intersection name resolves (`Kraken & 21st`)      | Pass       |
| Map icons loaded (12)                             | Pass       |
| Recenter centers character                        | Pass       |
| Map renders (non-empty sampled colors)            | Pass       |
| Map stays fixed at 3x3 (no zoom actions)          | Pass       |
| Click recenter action                             | Pass       |
| Overlay is a child of the main window             | Pass       |
| Compact overlay collapse/expand                   | Pass       |
| Nearest info has AP costs                         | Pass       |
| Set destination and automatic Direct route        | Pass       |
| Direct route line draws (green pixel check)       | Pass       |
| Manual Transit route selection                    | Pass       |
| Transit route line draws (purple pixel check)     | Pass       |
| New destination resets manual route               | Pass       |
| Clear destination action                          | Pass       |

Final debug APK (`172,552,707` bytes) passed `verify_apk.sh` (min-sdk 28,
target-sdk 36). On the Galaxy S26 the map renders the real grid, icons,
nearest-location lines and intersection label; the minimized overlay leaves the
map visible. The credential probe still passes all checks (including restart
persistence), and the WebView probe still passes all checks.

## Ordered self-test runner (gate 4)

`SelfTestRunner` in `self_test.py` runs the phases in order and emits a
combined result. The probe has a **Run Self-Test** button and Menu action.
Order: `storage` -> `credentials` -> `map` -> `ui` -> `webview` (WebView is
asynchronous and runs last). Each phase reports its existing probe lines and
the runner logs `SELF_TEST phase ...`, `SELF_TEST complete: X passed, Y failed,
N checks`, and `SELF_TEST RESULT PASS|FAIL`.

Host checks (`check_self_test.py`, `check_browser_backend.py`,
`check_credential_backend.py`, `check_map_widget.py`,
`tools/check_credential_store.py`): pass.

| Check                             | Galaxy S26                                          |
|-----------------------------------|-----------------------------------------------------|
| Ordered self-test combined result | Pass: 68 passed, 0 failed (`SELF_TEST RESULT PASS`) |
| Backwards-compatibility devices   | Pending                                             |

Final debug APK (`172,567,023` bytes, SHA-256
`7aac1aafc0db5b2abd5aee41ddc8476ccead51ccc40e317502f54f10db7c4632`) passed
`verify_apk.sh` (min-sdk 28, target-sdk 36). On the S26, Run Self-Test ran all five phases in order and
logged: storage 1/1, credentials 11/11 (including persistent marker after
restart), map 16/16, ui 9/9, webview 31/31, total 68 passed, 0 failed, in
portrait and landscape.

The window width limit follows the screen on rotation (the startup value of
360 dp kept the window narrow after rotating to landscape). The WebView probe
hides its second view until the cookie-sharing check and limits its status
label height, so the test view still has room in landscape.

The WebView probe runs embedded in the main window as the last (asynchronous)
phase; it does not open a second top-level window. The map probe switches the
stack back to the map workspace before running. The toolbar uses short labels (`WebView`, `Credentials`, `Map`) so it
fits the 360 dp screen; the Menu keeps
the full names. The UI phase checks that the window fits the screen width (`360 <= 360`), which caught the hidden
WebView page widening the window. The
expanded Navigation panel fits the screen (`10,167 328x377 in 348x554`) and its
buttons and destination combo box are fully visible.

Note: the first launch after installing a debug APK can take long enough that
a tap during startup triggers an Android ANR dialog. Relaunching (extraction is
cached) avoids it.

## Alpha app test record (real devices, arm64-v8a release APK)

App: `org.rbcmap.app`, version 0.1.0, minSdk 29, targetSdk 36, signed alpha
release. Test build SHA-256 `060a32834e0c3434cc5f99f97ebb69597a96fda698016620d38a0886e620ede5`
(2026-12-23).

| Device | Android | API | Size / layout | Result |
|--------|---------|-----|---------------|--------|
| Galaxy Tab S6 (`R52N90Q1XCD`) | 13 | 33 | Tablet 2560x1600 landscape, pinned sidebar | Pass (2026-12-23) |
| Galaxy S26 | 17 | 37 | Phone 1080x2340 portrait | Earlier alpha build passed. 2026-12-23 rebuild installed; device was locked at PIN screen, so this build was not retested. |

Galaxy Tab S6 checks on 2026-12-23 (build `060a3283...`):

- Launch, login, pinned map panel and sidebar width. The sidebar stays at the
  computed 20% docked width and is not clipped after relayout.
- Map data, nearest bank/transit/tavern AP info, destination bar, route line on
  the minimap and over the 3x3 grid, compass text.
- Column and Row drop-downs: they are non-editable on Android, so a tap opens
  the list without the keyboard. Picked Cedar and 15th, tapped Go, the minimap
  recentered on Cedar & 15th.
- Character List: raised the compact list to about three rows (104 dp). Both
  characters (Nesmuth, Corbine) show and can be tapped. The list scroll bar is
  always visible in compact mode.
- Zoom In at max zoom does nothing; Zoom Out works and shows the full city map.
  Refresh redraws the map. Website and Resources > RB Wiki open Chrome.
- Pin Map Panel (Landscape) off: the map hides, the game fills the screen and
  the toolbar shows GPS. On again: the pinned sidebar returns.
- Menu > File > Exit closes the app (process gone, launcher on top). Relaunch
  keeps characters and settings; Column/Row reset to the placeholder text.
- Help submenu opens (FAQ, How to Play, About, Credits, Report an Issue, View
  Help). Menu > Settings submenu opens.
- Earlier on the same tablet: Set Destination dialog, validation and
  autocomplete (`The Booze Hall`), Tools dialogs (Database Viewer, Shopping
  List, Damage Calculator, Power Reference, Log Viewer), touch pad movement,
  character switch, scrollbar drag, no logcat errors.

Not retested on the tablet for this build: portrait rotation (the tablet
ignored `wm user-rotation lock 1` and settings `user_rotation 1`; settings were
restored to `accelerometer_rotation 1`, `user_rotation 0`, `wm user-rotation
free`), theme/CSS dialogs, and the On-screen Movement Pad toggle. Check these
on an emulator or at the next device pass.

Android API and size coverage for APIs 29, 30, 31, 32, 34, 35, 36 and the
Foldable / Freeform sizes was done on Windows emulators; see "Alpha app
emulator test record (Windows, 2026-12-23)" below. The Linux host could not
run these emulators (9 GB RAM, 16 GB disk free, only API 37 Play Store
x86_64 image, arm64-only alpha APK). The steps are in
`WINDOWS_EMULATOR_TEST.md`.

x86_64 alpha APK for emulators (same source, `verify_apk.sh` passed, minSdk 29,
targetSdk 36): `experiments/android/RBCMap-0.1.0-x86_64-alpha.apk`, SHA-256
`c57aec4abbaf53e8aae97874cc71f9a48cdcb827666de70d5a009da8e22f7fed`. Copy on the
ISO share: `software/Android Packages/RBCMap-0.1.0-x86_64-alpha.apk`. It was
tested on Windows emulators; see the emulator test record below.

## Alpha app emulator test record (Windows, 2026-12-23)

APK: `experiments/android/RBCMap-0.1.0-x86_64-alpha.apk`, 171,404,823 bytes,
SHA-256 `c57aec4abbaf53e8aae97874cc71f9a48cdcb827666de70d5a009da8e22f7fed`
(same source as the arm64 alpha `060a3283...`). Checked on Windows with
`aapt` and `apksigner`: package `org.rbcmap.app` 0.1.0, minSdk 29, targetSdk 36,
native-code x86_64, v3 signature, CN=RBC Map Alpha
(`a3946b314c299a9e833a1fcc102a2acd3fe930a7b24a498e41f7425ebe468c2a`).

Host: Windows PC (46 GB RAM), Android emulator 37.3.10.0 with WHPX.
`cmdline-tools` (sdkmanager/avdmanager) was installed into the Android SDK and
the `google_apis;x86_64` system images for APIs 29-36 were installed. AVDs were
created with `avdmanager` and run one at a time, headless (`-no-window -no-boot-anim
-no-audio -memory 3072 -gpu swiftshader_indirect`). API 37 has no `google_apis`
x86_64 image (only Play Store), so API 37 stays covered by the real S26.

| API | Android | AVD | Size | APK SHA-256 (first 12) | Result | Notes |
|-----|---------|-----|------|------------------------|--------|-------|
| 29 | 10 | rbc_api29_phone | Phone 1080x2400 @420 | c57aec4abbaf | PASS | Launch, first-run dialog, Contribute prompt, GPS map page, route lines, info bars, Column/Row drop-downs (no keyboard), Zoom/Set Dest. buttons, Menu (File/Settings/Tools/Resources/Help), File > Exit closes the app, relaunch OK. No crash/ANR. |
| 30 | 11 | rbc_api30_phone | Phone 1080x2400 @420 | c57aec4abbaf | PASS | Launch, dialog, map page, Column > Cedar, Row > 15th, Go recentered to Cedar & 15th, route line redrawn. No crash/ANR. |
| 31 | 12 | rbc_api31_tablet | Tablet 2560x1600 @320 | c57aec4abbaf | PASS | Pinned sidebar map (Bank/Transit/Tavern/No Destination, Character List, movement pad). Column/Row/Go recentered. Rotate to portrait: sidebar hides, toolbar shows GPS/Menu, map page opens in portrait. Rotate back keeps state. File > Exit closes the app; relaunch OK. No crash/ANR. |
| 32 | 12L | rbc_api32_phone | Phone 1080x2400 @420 | c57aec4abbaf | PASS | Launch, dialog, Contribute dialog fills the screen, map page, "<- Game" returns, Menu opens. |
| 33 | 13 | rbc_api33_fold | 2560x1600 @320 with taskbar; then unfolded foldable override 1812x2176 @420 | c57aec4abbaf | PASS with UI input issue | Launch OK. In landscape with the taskbar (desktop-style window) adb taps on the first-run dialog buttons missed: taps focused the Name/Password fields and opened the soft keyboard. After rotating to portrait the dialog Close and Contribute No taps worked and GPS opened the map page. Unfolded 1812x2176 @420 (690x829 dp) uses the compact layout: toolbar GPS/Menu, movement pad, no pinned sidebar. No crash/ANR. |
| 34 | 14 | rbc_api34_phone | Phone 1080x2400 @420 | c57aec4abbaf | PASS (second launch) | First launch after install: process died about 7 s after start (logcat: "ActivityThread: ApplicationInfo updating for org.rbcmap.app", activity destroyed, "Destroy: end of app", SIG 9). No FATAL/crash. Second launch: launch, dialog, Contribute dialog wider than the screen (right edge clipped), map page, "<- Game", Menu. No crash/ANR. |
| 35 | 15 | rbc_api35_fold | Large 2560x1600 @320 | c57aec4abbaf | PASS with UI input issue | First launch after install died the same way as API 34. Second launch OK: pinned sidebar, route lines, game page, first-run dialog, movement pad. adb taps on the dialog's Close button focused the Password field and opened the soft keyboard; the dialog could not be dismissed with adb taps. No crash/ANR. |
| 36 | 16 | rbc_api36_resize | Tablet 2560x1600 @320 + freeform | c57aec4abbaf | PASS | First launch OK: pinned sidebar, map, game page, dialog, movement pad, "Initial data update completed". Freeform (`settings put global enable_freeform_support 1`, `force_resizable_activities 1`, `am start --windowingMode 5`): window 776x1380 px (388x690 dp) shows the compact layout, no sidebar; in that small window the first-run dialog is wider than the window and Close is off-window. Resize to 2200x1250 px (1100x625 dp): pinned sidebar with map, route lines and scrollable Character List; dialog fits. Resize to 800x1300 px (400x650 dp): compact layout. App stayed alive through all resizes; no crash/ANR. |

Findings for the Linux build:

1. Android 14 and 15 (API 34, 35) emulators: the first launch right after
   installing the x86_64 alpha exits ~7 s after start. Logcat shows
   `ActivityThread: ApplicationInfo updating for org.rbcmap.app, new timestamp`,
   the activity is destroyed, then `Destroy : end of app` and
   `Process : Sending signal. PID: ... SIG: 9`. No `FATAL EXCEPTION`, no ANR.
   The second launch starts normally. APIs 29, 30, 31, 32, 33 and 36 did not
   show this. Check what happens on Android 14/15 real devices after an
   install/update (the app exits instead of letting Android recreate the
   activity).
2. Soft keyboard + first-run dialog: on API 33 (taskbar mode), API 35 and
   API 36 large-screen images, tapping the dialog's Close/Add buttons put focus
   in the Name/Password field and opened the soft keyboard; the dialog stayed
   open. Worked on API 31 tablet, API 29/30/32/34 phones. On phones the
   Contribute dialog is wider than the screen in portrait (known issue).
3. API 33/35 AVDs: the `pixel_fold` device profile failed to start ("requires
   foldable feature"); the AVDs were created from that profile and then switched
   to the `medium_tablet` device profile. The unfolded foldable size was tested
   with `wm size 1812x2176` and `wm density 420` on API 33.
4. `am task resize` takes five numbers: `am task resize <taskId> <l> <t> <r> <b>`.
5. Emulator limits: the API 29 phone showed a transient duplicate of the login
   form at the bottom-left after returning from the map page to the game page;
   it cleared on the next redraw and did not repeat on API 30.
