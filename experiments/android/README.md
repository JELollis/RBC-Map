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

Use matching PySide6 and Shiboken Android aarch64 wheels and host PySide6 (version 6.11.2 baseline), JDK 21 (subject to
the pinned deployment tool requirements), and the SDK/NDK required by the PySide6 deployment tool. Check 16 KB native
library alignment for newer devices.
See https://doc.qt.io/qtforpython-6.11/deployment/deployment-pyside6-android-deploy.html.

From this directory, in a Python virtual environment:

    pip install PySide6==6.11.2
    pyside6-android-deploy --name RBCMapAndroidProbe --keep-deployment-files \
        --wheel-pyside="$PYSIDE_WHEEL" --wheel-shiboken="$SHIBOKEN_WHEEL" \
        --sdk-path="$ANDROID_SDK_ROOT" --ndk-path="$ANDROID_NDK_ROOT" --force

Install the resulting debug APK with adb install -r PATH_TO_APK.
Do not distribute it as a production release.

### Working build steps (Linux Mint, verified)

These steps produced an APK that runs on a Galaxy S26 (Android 17):

1. Use a Python 3.11 virtual environment (the deployment tool rejects newer hosts).
2. Use an application name with no spaces. Spaces break the `libffi` configuration
   step inside python-for-android.
3. Run `pyside6-android-deploy` with `--keep-deployment-files` so that
   `buildozer.spec` survives.
4. The Python version must match the PySide6 wheel:
    - Qt 6.11.2 wheels are `cp311`; `libshiboken6.abi3.so` needs
      `libpython3.11.so`. The deployment tool sets `p4a.branch = develop`,
      which now builds Python 3.14.2, so the app fails at startup with
      `library "libpython3.11.so" not found`. Patch the spec and rebuild:

          python3 - buildozer.spec <<'PY'
          import configparser
          c = configparser.ConfigParser(interpolation=None); c.read("buildozer.spec")
          c["app"]["android.minapi"] = "29"
          c["app"]["android.api"] = "36"
          c["app"]["requirements"] = "python3==3.11.15,hostpython3==3.11.15,shiboken6,PySide6"
          with open("buildozer.spec", "w") as f: c.write(f)
          PY
          rm -rf .buildozer/android/platform/build-arm64-v8a/dists/RBCMapAndroidProbe \
                 .buildozer/android/platform/build-arm64-v8a/build/other_builds/python3 \
                 .buildozer/android/platform/build-arm64-v8a/build/other_builds/hostpython3
          python -m buildozer android debug
    - Qt 6.12.0 wheels are `cp310-abi3` and `libshiboken6.abi3.so` needs
      `libpython3.14.so`, so use `python3==3.14.2,hostpython3==3.14.2`
      (the version in p4a's current recipe) and delete the cached
      `python3`/`hostpython3` builds the same way.

   Do not run `pyside6-android-deploy --force` after this; it rewrites
   `buildozer.spec` and removes the patch.
5. Check the APK contains `lib/arm64-v8a/libpython3.11.so` (6.11.2) or
   `lib/arm64-v8a/libpython3.14.so` (6.12.0) and run `verify_apk.sh`.

The `build_probe.sh` dry-run path fails closed because this deployment tool does
not write `buildozer.spec` in `--dry-run` mode.

### Known warnings on device

- Debug build shows the Android App Compatibility warning for debuggable apps.
- Android 16 and later warn that bundled Qt libraries are not 16 KB aligned.
  The app still runs on devices with 4 KB pages. Fixing this needs Qt/PySide
  wheels rebuilt with 16 KB ELF alignment.
- The local probe spec sets `orientation = all`, so the app follows device rotation (portrait and landscape).

## WebView probe (Qt 6.12)

Qt 6.12 added a `QWebView` widget (`PySide6.QtWebView`) that uses the native
Android WebView and provides `runJavaScript()` with a result callback,
`cookieAdded`/`cookieRemoved` signals, `setCookie`/`deleteCookie`/
`deleteAllCookies`, and navigation history. This replaces the earlier plan of
calling Android WebView through Java/JNI.

The probe window has a **WebView** toolbar button (Menu: **Test WebView**), and
the app accepts `--webview-self-test` to open only the WebView probe and exit
when it finishes.
It checks page load, JavaScript callbacks, Android-side cookies, navigation and
cookie sharing between two `QWebView` instances.

Call `QtWebView.initialize()` before creating `QApplication` and list WebView
in the p4a Qt bootstrap arguments. Join these three arguments with spaces
on one line after `p4a.extra_args =` in `buildozer.spec`.

    --qt-libs=Gui,Widgets,Core,WebView
    --load-local-libs=plugins_platforms_qtforandroid,plugins_webview_qtwebview_android
    --init-classes=

p4a writes these lists into `res/values/libs.xml`; QtLoader loads only those
libraries at startup. Without `WebView` and the plugin, the Java WebView
controller's native method stays unregistered and the app crashes with
`UnsatisfiedLinkError: ... QtAndroidWebViewController.c_onProgressChanged`.
Android then shows an "Uninstall WebView updates?" dialog. Choose **Cancel**;
the WebView version is not the cause.

On Android, `runJavaScript()` callbacks run on a thread without an event
dispatcher. Do not call `QTimer.singleShot()` directly inside them; use a queued
signal to continue on the GUI thread, as `WebViewProbe.advance` does.

Host results (Linux, QtWebEngine backend): all checks pass. Two `QWebView`
instances share one cookie store, and `deleteAllCookies()` clears cookies for
the whole app. The real app must swap or clear cookies when it switches
characters instead of relying on separate profiles. On the Galaxy S26 (Android 17) all WebView checks pass except
`cookieRemoved`: `deleteAllCookies()`
clears cookies but emits no `cookieRemoved` signal. JavaScript `document.cookie`
changes did not emit `cookieAdded`; `setCookie()` did. See `TEST_MATRIX.md`.

For the build, the local PySide6 recipe copies `QtWebView.abi3.so` and
`libplugins_webview_qtwebview_android_arm64-v8a.so` into the APK libs, and
`buildozer.spec` lists `Qt6AndroidWebView.jar` in `android.add_jars`. p4a
skips the PySide6 recipe when the package already exists in site-packages.
After changing the recipe, delete the dist and the cached PySide6/shiboken6
site-packages, then rebuild. On the laptop, buildozer also needs
`sdk/tools` linked to `cmdline-tools/latest` and `android.skip_update = True`
so it does not try to install an unavailable release-candidate build-tools
package.

## Android SDK baseline

Minimum supported OS: Android 10 (API 29), ARM64 and x86_64. Target Android 16 (API 36), the highest OS listed by Qt 6.11; newer OS
versions require device testing. Qt 6.11 supports API 28–36:
https://doc.qt.io/qtforpython-6.11/overviews/qtdoc-supported-platforms.html

Android 9 (API 28) is NOT supported by the current Qt 6.12 build. The
official PySide6/Shiboken 6.12.0 Android bindings are built with native API 35
(`libshiboken6.abi3.so` carries `R_X86_64_DTPMOD64` on x86_64 and
`R_AARCH64_TLSDESC` on arm64). Android's linker supports ELF TLS only from
API 29, so on Android 9 the app installs but fails at startup with
`UnsatisfiedLinkError: dlopen failed: unknown reloc type 16` (x86_64).

On an x86_64 host, use the x86_64 probe build instead of an arm64 emulator:
QEMU2 refuses arm64 system images on x86_64 hosts. The x86_64 build uses the
official `pyside6-6.12.0-6.12.0-cp310-abi3-android_x86_64.whl` and
`shiboken6-6.12.0-6.12.0-cp310-abi3-android_x86_64.whl` wheels and the same
buildozer spec patches, with `android.archs = x86_64`.

The generated `buildozer.spec` must include these entries under `[app]`.

    android.minapi = 29
    android.api = 36

Use the deployment tool's generated configuration and retain its pinned
python-for-android revision. If regenerating the spec, reapply the minimum.
Before installing or publishing any APK, verify the actual manifest:

    apkanalyzer manifest min-sdk PATH_TO_APK

Also run `apkanalyzer manifest target-sdk PATH_TO_APK`. The results must be 29 and 36 respectively. If the pinned
PySide6 deployment tool cannot build against API 36, stop and resolve the toolchain mismatch rather than silently
lowering the target. This is a documented build requirement, not a claim
that the current deployment tool automatically applies it. Do not release
an APK until the manifest and both devices have been checked.

## Device acceptance

- Galaxy S26 and Tab S6: launch, rotate, resize (including DeX if available).
- Verify grid, route line, compass, menu, and navigation panel.
- Verify the SQLite status reads OK; restart and repeat.
- Confirm wide/compact layout changes without crashing.

## Browser interface (gate 1)

`browser_backend.py` defines the platform-neutral `BrowserBackend` interface and
`BrowserCookie` dataclass from the browser usage in `main_1.0.6.py`:

- `load_finished(bool)` and `cookie_added(BrowserCookie)` signals
- `create_widget`, `url`, `set_url`, `load_html`, `back`, `forward`, `reload`
- `run_javascript`, `to_html`, `set_cookie`, `clear_cookies`, `apply_css`
- `navigation_id`, `is_history_navigation`, `set_zoom_factor`, `zoom_factor`
- `grab`, `focus`, optional `set_web_channel`

`DesktopBrowserBackend` in `desktop_browser_backend.py` keeps the existing Qt
WebEngine behaviour: the same `NavigationTrackingPage` history tracking,
JS-enabled settings with WebGL and Accelerated2dCanvas disabled, no persistent
cookies, cookie store access, zoom, screenshot and QWebChannel support.
`main_1.0.6.py` is unchanged. `browser_backend.py` imports no Qt WebEngine or
Qt Network classes, so it loads on Android. `AndroidBrowserBackend` wraps the
Qt 6.12 `QWebView` and relays JS callbacks to the GUI thread. The probe
`main.py` now uses `AndroidBrowserBackend` for both WebView panels and checks
the interface.

Android cookie value retrieval: `QWebView.cookieAdded` gives only domain and
name. `set_cookie()` remembers the cookie passed in, so its `cookie_added`
signal carries the full value. Cookies added outside `set_cookie()` (server
`Set-Cookie`) get their value from JavaScript `document.cookie` with short
retries. HttpOnly cookies are not visible to JavaScript, so their value stays
`None`.

Known Android gaps:

- HttpOnly cookie values cannot be read with JavaScript.
- Only `back()`/`forward()` calls through the backend are marked as history
  navigation; page-script history traversal is not detected.
- Native zoom is unavailable: `set_zoom_factor()` applies page zoom with
  injected CSS (`document.documentElement.style.zoom`) and re-applies it after
  each page load. QWebChannel is unavailable, and `grab()` returns `None`.
- `cookieRemoved` is not part of the interface; on Android it is still not
  emitted after `deleteAllCookies()`.

Run the offscreen check with the host build venv:

    /home/jonathan/rbc-android/env/bin/python experiments/android/check_browser_backend.py

It checks both backends in separate subprocesses (load, JS callback, HTML,
CSS injection, cookies including both value paths, clear, navigation/history,
zoom, grab and web channel). On Android the check verifies that page zoom is
applied with CSS and survives navigation.

## Web overlay injection and browser zoom (gate 4 follow-up)

`web_overlay.py` injects the map/navigation overlay into the game page with
JS/CSS injection (a `<style>` element and a DOM element):

- `build_inject_script()` and `build_update_script()` JSON-encode all values,
  so map names and CSS stay data. The map image is `MapState.render_map(300)`
  encoded as a PNG data URL. `WebOverlayInjector` injects on every successful
  page load, updates the overlay when `MapState` changes, and polls the
  overlay action queue into `MapState` (recenter, set/clear destination,
  Direct/Transit route, zoom). It does not need QWebChannel.
- Zoom controls in the overlay change the browser page zoom setting (`document.documentElement.style.zoom`, 0.5-2.5 in
  0.1 steps), the same
  function `AndroidBrowserBackend.set_zoom_factor()` uses. They never change
  the fixed 3x3 map. On desktop `DesktopBrowserBackend.set_zoom_factor()`
  keeps the native Qt zoom.
- On a phone the overlay is a compact floating panel. On large screens (`>= 700` CSS pixels, for example a tablet or
  landscape window) it switches
  to the wide PC-style side panel with a larger map. The layout follows window
  resizes. When page zoom changes, the overlay sets its own `zoom` to
  `1 / factor`, so it keeps screen size and stays inside the viewport.
- `apply_css(css, element_id)` on both backends injects or replaces a style
  element with JSON-encoded CSS (same safe pattern as the desktop theme
  injection in `main_1.0.6.py`).

`game_pages.py` holds real game page HTML fixtures (bank, next to a tavern,
next to a transit and tavern, hidden guild). They keep the real page markup (3x3 city table, forms, links, game CSS
link); session tokens (`z=`) are
replaced with a dummy value. The overlay tests run on these real pages and
check that the game page content stays intact, the overlay is a direct child
of `body`, and the overlay stays inside the viewport. They never open the
production database, accounts or live game services.

Host checks with the build venv:

    /home/jonathan/rbc-android/env/bin/python experiments/android/check_web_overlay.py

They check the builders and safe encoding, then inject the overlay through
both backends on the real game pages: desktop at 900x700 (wide layout) and
Android at 360x640 (compact layout, plus 900x700 wide with zoom). They check
the map image, collapse/expand, zoom buttons setting browser zoom, action
polling into `MapState`, state updates back to the page, re-injection and
zoom persistence after navigation to the real tavern page, and overlay size
and position with page zoom 1.5.

The WebView probe now runs 31 checks: the 15 gate 1 checks plus overlay
injection, rendered map, custom CSS injection, screen-width layout, location,
zoom controls, browser zoom from the overlay and the backend, action queue,
real game page loaded, overlay leaves the page intact, overlay stays inside
the viewport, re-injection after navigation to the real tavern page, and the
real tavern/transit/guild pages keep their content and the overlay.

## Credential interface (gate 2)

`credential_backend.py` defines the platform-neutral `CredentialBackend`
interface, `CredentialStoreError`, `SERVICE_NAME` and `account_name()` from the
keyring usage in `main_1.0.6.py`:

- `set_secret(namespace, identifier, value)` (verify write, roll back on failure)
- `get_secret(namespace, identifier)` (`None` when absent; errors raise)
- `delete_secret(namespace, identifier)` (verify delete; absent succeeds)

`DesktopCredentialBackend` in `desktop_credential_backend.py` keeps the existing
keyring behaviour: Linux timeout/quarantine, locked Secret Service preflight,
readback verification and compensation. `import keyring` is lazy, so the module
loads on Android and the host build venv does not need `keyring`.
`main_1.0.6.py` is unchanged.

`AndroidCredentialBackend` uses a Java helper,
`java/org/rbcmap/credentials/AndroidCredentialVault.java`, through `pyjnius`.
The helper creates a non-exportable AES-256 key in Android Keystore (alias
`rbc-map-credential-vault`), encrypts each value with AES-GCM (random IV) and
stores only base64 ciphertext in app-private SharedPreferences (`rbc_map_credentials`). Any missing bridge, Keystore or
decryption failure
raises `CredentialStoreError`; there is no plaintext fallback (`no_plaintext_fallback = True`).

Build requirements for the Android backend (already in the local probe spec):

- add `pyjnius` to `requirements` (local recipe
  `deployment/recipes/pyjnius` drops the missing `six` dependency);
- copy `java/` into the build project and set
  `android.add_src = /home/jonathan/rbc-android/probe/java`;
- set `p4a.commit = HEAD` in the local `buildozer.spec`; otherwise buildozer
  resets python-for-android to the pinned commit on every build and removes the
  next patch;
- run `bash experiments/android/patch_p4a_qt_jnius.sh` before the build. It adds
  the webview bootstrap's `pyjniusjni.c` to the p4a Qt bootstrap `Android.mk` and
  deletes the cached Qt bootstrap build, so `libmain_arm64-v8a.so` exports
  `WebView_AndroidGetJNIEnv` and `JNI_OnLoad` for `jnius.so`.

The probe has a **Test Credentials** menu action and **Credentials** toolbar
button. It runs inline in the main window (a second top-level Qt window crashes on the S26 with
an EGL deadlock-protector abort) and logs `CREDENTIAL_PROBE PASS/FAIL` lines.
It checks round-trip, overwrite, rejected empty value keeping the old value,
namespace isolation, delete, deleting an absent entry, and a persistent marker (`gate2-probe` / `marker` /
`gate2-keystore-ok-7c3f`). On the second run the
probe reports `persistent marker after restart`.

Host checks with the build venv:

    /home/jonathan/rbc-android/env/bin/python experiments/android/check_credential_backend.py

They cover the desktop keyring fake (including timeout/quarantine and rollback)
and Android failure modes with a fake vault. The real Android Keystore path is
checked on device. On the Galaxy S26 the probe passed all checks, including the
restart persistence check, and
`adb shell run-as org.rbcmapandroidprobe.rbcmapandroidprobe cat shared_prefs/rbc_map_credentials.xml`
shows only base64 ciphertext (no plaintext marker).

## Map widget and compact overlay (gate 3)

`map_data.py` contains the real city street tables (102 columns and 102 rows,
including city-limit aliases) extracted from `main_1.0.6.py`, plus sample
locations placed on real intersections. It never opens the production database,
accounts, or game services. `map_widget.py` ports the desktop minimap:

- `MapState`: grid, locations, icons, nearest bank/transit/tavern AP info,
  compass Direct/Transit routes, manual route choice (sticky for the current
  destination; a new destination resets it), recenter,
  click-to-recenter, go-to-location, destination set/clear, and (the game board is fixed at 3x3, so the mobile map has
  no zoom),
  `render_map()` (the desktop `draw_minimap()` port with icons, labels and
  nearest/route lines).
- `MapCanvas`: responsive map widget that paints the rendered map and maps
  clicks back to map cells for recentering.
- `CompactNavigationOverlay`: one collapsible floating panel over the map (not a second top-level window). It starts
  minimized to an **Expand** bar so
  the map stays visible on a phone, and expands to show location,
  compass text, Direct/Transit route buttons, destination picker with Set and
  Clear, Recenter, and nearest bank/transit/tavern AP labels.

`main.py` now uses `MapWorkspace` (canvas plus overlay) instead of the synthetic
grid. The Menu has the ported map actions (Show navigation, Recenter map, Set
destination, Clear destination), and **Test Map** runs the
inline map probe. The required icon PNGs are copied into
`experiments/android/images/` and must be copied to `probe/images/` for a
local build; `source.include_exts` includes `png`.

Host checks with the build venv:

    /home/jonathan/rbc-android/env/bin/python experiments/android/check_map_widget.py

They run offscreen and cover real street tables, icon loading, rendering,
nearest info, fixed 3x3 map with no zoom, recenter, click recenter,
go-to-location, compact overlay
layout/collapse, destination actions, Direct and Transit route lines (pixel
checks), manual route reset, and Clear destination.

On the Galaxy S26 (Android 17): all 16 `MAP_PROBE` checks pass, including
Direct and Transit route line pixel checks. The minimized overlay leaves the
map visible; the WebView probe and credential probe still pass after the
layout change.

## Ordered self-test runner (gate 4)

`self_test.py` defines `SelfTestRunner`, which runs phases one at a time.
A synchronous phase returns `(passed, failed)`; an asynchronous phase calls
`done(passed, failed)`. An exception or a phase timeout counts as one failed
check and the runner continues. Host check:

    /home/jonathan/rbc-android/env/bin/python experiments/android/check_self_test.py

The probe has a **Run Self-Test** button (its own row below the toolbar, so it
is easy to tap on a phone) and a Menu action. It runs all phases in order:

1. `storage` - app-local storage and SQLite write/delete check.
2. `credentials` - the gate 2 Android Keystore probe.
3. `map` - the gate 3 map widget and compact overlay probe.
4. `ui` - main window and workspace visible, window fits the screen width,
   canvas size, overlay child panel inside the workspace, toolbar controls, menu
   actions, storage label.
5. `webview` - the gate 1 WebView probe plus overlay injection and browser
   zoom checks, embedded as a page in the main window (no second top-level
   window). WebView runs last because it is asynchronous.

The toolbar buttons use short labels (**WebView**, **Credentials**, **Map**) so
the row fits a 360 dp phone screen; the Menu keeps the full **Test WebView**, **Test Credentials**, and **Test Map**
names. The window width is capped to the
screen width, and the stacked page does not pass its minimum size to the
window, so a hidden WebView page cannot widen the app. The expanded Navigation
panel widens to use the available phone width and its destination combo box
shrinks to fit.

Each phase still logs its normal `STORAGE_PROBE`, `CREDENTIAL_PROBE`,
`MAP_PROBE`, `UI_PROBE`, and `WEBVIEW_PROBE` lines. The runner adds
`SELF_TEST phase <name>` / `SELF_TEST phase <name>: X passed, Y failed` and ends
with `SELF_TEST complete: X passed, Y failed, N checks` and
`SELF_TEST RESULT PASS|FAIL`. The toolbar status and the self-test status label
show the same result. The phase timeout is 120 s.

## Next gates

1. Browser interface is extracted, wired into the probe, and tested on the
   Galaxy S26 (all 15 interface checks pass).
2. Credential interface is extracted and Android Keystore-backed storage passes
   the Galaxy S26 probe, restart persistence and ciphertext checks; no plaintext
   fallback.
3. Map widget, real map actions and compact overlay navigation pass the host
   checks and 16 S26 map probe checks.
4. Ordered self-test runner is implemented; host checks pass and the Galaxy
   S26 reports `SELF_TEST RESULT PASS` with 68 checks (storage 1, credentials
   11, map 16, ui 9, webview 31). The webview phase uses the real game page
   HTML fixtures and checks JS/CSS overlay injection, browser page zoom from
   the overlay buttons and the backend, overlay viewport fit, the action
   queue, and compact or wide layout. The toolbar fits the 360 dp screen width
   and the expanded Navigation panel is fully visible. Rotation passes on the
   S26 in portrait and landscape: the window widens to 780 dp, the Qt
   Navigation panel docks beside the map, and the web overlay uses the wide
   layout on the real pages. Next: the assembled backwards-compatibility
   device pass before merging.

The probe uses sample locations on real city street tables, not production
accounts or the live game. A debug APK passed the manifest checks and the
Galaxy S26 (Android 17) tests recorded in `TEST_MATRIX.md`. The 6.12.0 APK (Python 3.14.2) also passed manifest checks
and every bundled ELF library has
16 KB LOAD alignment. On the Galaxy S26 it launches without the 16 KB warning,
passes the UI and SQLite checks, and passes the WebView probe except the
`cookieRemoved` signal. The phone uses 4 KB pages, so a 16 KB-page kernel was
not tested. The Galaxy Tab S6 (Android 12) and Android 9 device checks are
still pending until the build is fully assembled.

## Real app prototype (Android, 2026-12-22)

The real `main_1.0.6.py` now runs on Android through `IS_ANDROID`-guarded
seams. Desktop behavior is unchanged.

- `android_web_shim.py`: QWebEngine/QWebChannel/QNetworkCookie-compatible
  layer over `AndroidBrowserBackend` (Qt 6.12 QtWebView) and a keyring bridge
  over `AndroidCredentialBackend` (Android Keystore). Saved cookies set before
  the web view exists are queued and flushed when the view attaches.
- `android_entry.py`: Android entry point (copied as `main.py` in the build).
  It calls `QtWebView.initialize()` before QApplication, sets the app name,
  and runs `main_1.0.6.py` with the existing QApplication.
- `main_1.0.6.py` Android seams: app data under `AppLocalDataLocation`,
  Android keyring bridge, no 900x600 minimum window size, maximized window,
  deferred first-run character dialog after the window is shown, and a
  phone layout that stacks the game page and the map panel (toolbar button
  **Map** / **Game**).
- Pure-Python `requests`/`beautifulsoup4` (and certifi CA bundle) are bundled
  in the build because p4a has no recipes for them.
- Build: `bash experiments/android/setup_app_build.sh \
  /home/jonathan/rbc-android/rbcapp arm64-v8a` (or `rbcapp-x86_64 x86_64`),
  then run `python -m buildozer android debug` in that project with the build
  venv activated. Package id: `org.rbcmap.app`; debug signed prototype,
  version 0.1.0, minSdk 29, targetSdk 36.
- Host check (offscreen, temporary data directory, no login):
  `check_android_app_startup.py` forces the Android shim on the desktop build
  and checks startup, game page load in the WebView, and the Map/Game switch.

Known prototype limits (to fix before release):
- QtWebView cannot read HttpOnly cookie values, so an HttpOnly `ip` login
  cookie is not saved. Password login from the Android Keystore is the
  fallback.
- QWebChannel console logging, webpage screenshot grab and history type
  detection are not available on Android.
- The in-page overlay from the probe is not wired into the real app yet; the
  map is a separate Map panel page on phones.
