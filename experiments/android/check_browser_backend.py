"""Offscreen checks for the browser interface and both backends.

Run on the host build venv:

    /home/jonathan/rbc-android/env/bin/python \
        experiments/android/check_browser_backend.py

The desktop backend is checked with Qt WebEngine; the Android backend is checked
with QtWebView's host backend (the same PySide6 wheel and API as on Android).
Each backend runs in its own subprocess because both initialize Qt WebEngine.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def _prepare_env() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    os.environ.setdefault(
        "QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu"
    )


def _wait_for(predicate, timeout_ms: int = 20000) -> None:
    from PySide6.QtCore import QCoreApplication, QEventLoop

    deadline = time.monotonic() + timeout_ms / 1000
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for browser result")
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        time.sleep(0.01)


def _js(backend, script: str) -> object:
    results: list[object] = []
    backend.run_javascript(script, results.append)
    _wait_for(lambda: results)
    return results[0]


def _run_desktop_checks() -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QPixmap
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWidgets import QApplication

    from browser_backend import (
        BrowserCookie,
        DesktopBrowserBackend,
        is_history_navigation,
    )

    app = QApplication.instance() or QApplication([])
    assert app is not None
    with tempfile.TemporaryDirectory() as tmp:
        backend = DesktopBrowserBackend(storage_dir=tmp)
        assert backend.supports_web_channel is True
        widget = backend.create_widget()
        assert widget is not None

        loaded: list[bool] = []
        cookies: list[object] = []
        backend.load_finished.connect(loaded.append)
        backend.cookie_added.connect(cookies.append)

        backend.load_html(
            "<html><body><h1 id='x'>hello</h1>"
            "<script>document.cookie='probe_js=ok; path=/';</script>"
            "</body></html>",
            QUrl("https://probe.local/"),
        )
        _wait_for(lambda: loaded)
        assert loaded[-1] is True
        assert backend.url().host() == "probe.local"
        assert _js(backend, "document.getElementById('x').textContent") == "hello"

        html: list[str] = []
        backend.to_html(html.append)
        _wait_for(lambda: html)
        assert "hello" in html[0]

        css = 'BODY { color: "`${x}`"; } </style>'
        backend.apply_css(css)
        _wait_for(
            lambda: _js(
                backend,
                "document.getElementById('rbc-map-custom-css').textContent",
            )
            == css
        )
        backend.apply_css("BODY { color: red; }")
        assert (
            _js(
                backend,
                "document.querySelectorAll('#rbc-map-custom-css').length",
            )
            == 1
        )
        assert (
            _js(
                backend,
                "document.getElementById('rbc-map-custom-css').textContent",
            )
            == "BODY { color: red; }"
        )

        backend.set_cookie(
            BrowserCookie(
                name="probe_native", value="native-ok", domain="probe.local"
            )
        )
        _wait_for(lambda: any(c.name == "probe_native" for c in cookies))
        native = next(c for c in cookies if c.name == "probe_native")
        assert native.value == "native-ok"
        assert native.domain.lstrip(".") == "probe.local"
        assert "probe_native=native-ok" in str(_js(backend, "document.cookie"))

        backend.clear_cookies()
        _wait_for(lambda: "probe_native" not in str(_js(backend, "document.cookie")))

        before_nav = backend.navigation_id()
        backend.set_url(
            QUrl(
                "data:text/html,<html><body><h1 id='y'>second</h1></body></html>"
            )
        )
        _wait_for(lambda: len(loaded) >= 2)
        assert loaded[-1] is True
        assert backend.navigation_id() > before_nav
        assert backend.is_history_navigation() is False

        finished = len(loaded)
        backend.back()
        _wait_for(lambda: len(loaded) > finished)
        assert backend.is_history_navigation() is True
        assert backend.url().host() == "probe.local"

        finished = len(loaded)
        backend.forward()
        _wait_for(lambda: len(loaded) > finished)
        assert backend.is_history_navigation() is True
        assert backend.url().scheme() == "data"

        backend.set_zoom_factor(1.5)
        assert abs(backend.zoom_factor() - 1.5) < 0.01
        assert isinstance(backend.grab(), QPixmap)
        channel = QWebChannel()
        backend.set_web_channel(channel)
        assert is_history_navigation(None) is False


def _run_android_checks() -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtWebView import QtWebView
    from PySide6.QtWidgets import QApplication

    from browser_backend import AndroidBrowserBackend, BrowserCookie

    QtWebView.initialize()
    app = QApplication.instance() or QApplication([])
    assert app is not None
    backend = AndroidBrowserBackend()
    assert backend.supports_web_channel is False
    widget = backend.create_widget()
    assert widget is not None

    loaded: list[bool] = []
    cookies: list[object] = []
    backend.load_finished.connect(loaded.append)
    backend.cookie_added.connect(cookies.append)

    backend.load_html(
        "<html><body><h1 id='x'>hello</h1>"
        "<script>document.cookie='probe_js=ok; path=/';</script>"
        "</body></html>",
        QUrl("https://probe.local/"),
    )
    _wait_for(lambda: loaded)
    assert loaded[-1] is True
    assert backend.url().host() == "probe.local"
    assert _js(backend, "document.getElementById('x').textContent") == "hello"

    html: list[str] = []
    backend.to_html(html.append)
    _wait_for(lambda: html)
    assert "hello" in html[0]

    css = 'BODY { color: "`${x}`"; } </style>'
    backend.apply_css(css)
    _wait_for(
        lambda: _js(
            backend,
            "document.getElementById('rbc-map-custom-css').textContent",
        )
        == css
    )
    backend.apply_css("BODY { color: red; }")
    assert (
        _js(
            backend,
            "document.querySelectorAll('#rbc-map-custom-css').length",
        )
        == 1
    )
    assert (
        _js(
            backend,
            "document.getElementById('rbc-map-custom-css').textContent",
        )
        == "BODY { color: red; }"
    )

    backend.set_cookie(
        BrowserCookie(
            name="probe_native", value="native-ok", domain="probe.local"
        )
    )
    _wait_for(lambda: any(c.name == "probe_native" for c in cookies))
    native = next(c for c in cookies if c.name == "probe_native")
    # The pending set_cookie value supplies the missing signal value.
    assert native.value == "native-ok"
    assert native.domain.lstrip(".") == "probe.local"
    assert "probe_native=native-ok" in str(_js(backend, "document.cookie"))

    # A cookie that did not come through set_cookie() (for example a server
    # Set-Cookie) gets its value through JavaScript document.cookie.
    backend._view.setCookie("probe.local", "probe_external", "external-ok")
    _wait_for(lambda: any(c.name == "probe_external" for c in cookies))
    external = next(c for c in cookies if c.name == "probe_external")
    assert external.value == "external-ok", external

    backend.clear_cookies()
    _wait_for(lambda: "probe_native" not in str(_js(backend, "document.cookie")))

    before_nav = backend.navigation_id()
    backend.set_url(
        QUrl("data:text/html,<html><body><h1 id='y'>second</h1></body></html>")
    )
    _wait_for(lambda: len(loaded) >= 2)
    assert loaded[-1] is True
    assert backend.navigation_id() > before_nav
    assert backend.is_history_navigation() is False

    finished = len(loaded)
    backend.back()
    _wait_for(lambda: len(loaded) > finished)
    assert backend.is_history_navigation() is True
    assert backend.url().host() == "probe.local"

    finished = len(loaded)
    backend.forward()
    _wait_for(lambda: len(loaded) > finished)
    assert backend.is_history_navigation() is True
    assert backend.url().scheme() == "data"

    backend.set_zoom_factor(1.5)
    assert backend.zoom_factor() == 1.5
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == "1.5"
    )
    loaded_before = len(loaded)
    backend.set_url(
        QUrl(
            "data:text/html,<html><body><h1 id='z'>zoom</h1></body></html>"
        )
    )
    _wait_for(lambda: len(loaded) > loaded_before)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == "1.5"
    )
    backend.set_zoom_factor(1.0)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == ""
    )
    assert backend.grab() is None
    try:
        backend.set_web_channel(object())
    except NotImplementedError:
        pass
    else:
        raise AssertionError("Android web channel setup must be unsupported")


def _run_backend(backend: str) -> None:
    _prepare_env()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if backend == "desktop":
        _run_desktop_checks()
    elif backend == "android":
        _run_android_checks()
    else:
        raise SystemExit(f"unknown backend: {backend}")


def main() -> int:
    """Run each backend check in an isolated subprocess."""
    if len(sys.argv) == 3 and sys.argv[1] == "--backend":
        _run_backend(sys.argv[2])
        return 0
    script = str(Path(__file__).resolve())
    for backend in ("desktop", "android"):
        print(f"checking {backend} browser backend...", flush=True)
        result = subprocess.run(
            [sys.executable, script, "--backend", backend],
            timeout=120,
        )
        if result.returncode != 0:
            print(f"{backend} browser backend failed", file=sys.stderr)
            return result.returncode
    print("browser interface checks passed (desktop and android backends)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
