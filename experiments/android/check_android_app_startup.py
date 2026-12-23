"""Host smoke test for the real app with the Android shim forced on.

Runs offscreen with a temporary data directory. It does not log in or open any
real account; it checks that the app starts, the web shim loads the game page
into the WebView, and the mobile layout switches between game and map.

    QT_QPA_PLATFORM=offscreen QTWEBENGINE_DISABLE_SANDBOX=1 \
    QT_QUICK_BACKEND=software LIBGL_ALWAYS_SOFTWARE=1 \
    /home/jonathan/rbc-android/env/bin/python \
        experiments/android/check_android_app_startup.py
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "experiments" / "android"))

TMP = Path(tempfile.mkdtemp(prefix="rbc-android-app-"))
os.environ["RBC_MAP_FORCE_ANDROID_SHIM"] = "1"
os.environ["XDG_DATA_HOME"] = str(TMP)
os.environ["HOME"] = str(TMP)

from PySide6.QtWebView import QtWebView  # noqa: E402

QtWebView.initialize()
app = QApplication(sys.argv)
app.setOrganizationName("RBCMap")
app.setApplicationName("RBCMapTest")

spec = importlib.util.spec_from_file_location("rbc_main", REPO / "main_1.0.6.py")
mod = importlib.util.module_from_spec(spec)
sys.modules["rbc_main"] = mod
spec.loader.exec_module(mod)

results: list[bool] = []
finished = {"value": False}


def report(name: str, ok: bool, detail: str = "") -> None:
    line = f"{'PASS' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else "")
    print("ANDROID_APP_CHECK", line, flush=True)
    results.append(bool(ok))


def dismiss_dialogs() -> None:
    widget = QApplication.activeModalWidget()
    if isinstance(widget, QDialog):
        widget.reject()


dialog_timer = QTimer()
dialog_timer.timeout.connect(dismiss_dialogs)
dialog_timer.start(400)

try:
    window = mod.RBCCommunityMap()
except Exception as exc:  # pragma: no cover - diagnostic
    import traceback

    traceback.print_exc()
    report("window constructs", False, f"{type(exc).__name__}: {exc}")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1)

report("window constructs", True, type(window).__name__)
report("shim web engine view used", isinstance(window.website_frame, mod.QWebEngineView))
report("mobile map button exists", hasattr(window, "mobile_map_button"))
report(
    "mobile layout starts on game page",
    not window.mobile_webview_container.isHidden()
    and window.mobile_map_scroll.isHidden(),
)
loaded: list[bool] = []
window.website_frame.loadFinished.connect(lambda ok: loaded.append(ok))
window.show()


def check_after_load() -> None:
    if finished["value"]:
        return
    finished["value"] = True
    report("game page loaded in web view", bool(loaded) and loaded[-1], str(loaded))
    page = window.website_frame.page()
    report(
        "page reports game url",
        "ravenblack.net" in page.url().toString(),
        page.url().toString(),
    )
    window.toggle_mobile_map()
    report(
        "mobile map switch",
        window.mobile_map_scroll.isVisible()
        and not window.mobile_webview_container.isVisible(),
        window.mobile_map_button.text(),
    )
    window.toggle_mobile_map()
    report(
        "mobile game switch",
        window.mobile_webview_container.isVisible()
        and not window.mobile_map_scroll.isVisible(),
        window.mobile_map_button.text(),
    )
    ok = all(results)
    print(
        f"ANDROID_APP_CHECK RESULT {'PASS' if ok else 'FAIL'}: "
        f"{sum(results)}/{len(results)}",
        flush=True,
    )
    window.close()
    app.quit()


def on_load(ok: bool) -> None:
    if not finished["value"]:
        QTimer.singleShot(1500, check_after_load)


window.website_frame.loadFinished.connect(on_load)
# Hard stop: the public game page may be slow or blocked on this host.
QTimer.singleShot(20000, check_after_load)

code = app.exec()
dialog_timer.stop()
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if all(results) and len(results) >= 8 else 1)
