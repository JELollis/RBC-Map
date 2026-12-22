"""Host checks for the JS/CSS-injected web overlay and browser page zoom.

Run with the host build venv:

    /home/jonathan/rbc-android/env/bin/python \
        experiments/android/check_web_overlay.py

The checks run offscreen in separate subprocesses: pure builder checks, the
desktop backend at a wide viewport (PC-style layout), and the Android
QtWebView backend at a phone viewport (compact layout).  They load the real
game page HTML fixtures in ``game_pages.py`` (bank, tavern, transit and
guild pages) and never open the production database or game services.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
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
            raise AssertionError("timed out waiting for web overlay result")
        QCoreApplication.processEvents(
            QEventLoop.ProcessEventsFlag.AllEvents, 50
        )
        time.sleep(0.01)


def _load_page(backend, injector, html: str, url: str) -> None:
    from PySide6.QtCore import QUrl

    loaded: list[bool] = []
    backend.load_finished.connect(loaded.append)
    backend.load_html(html, QUrl(url))
    _wait_for(lambda: loaded)
    assert loaded[-1] is True, url
    _wait_for(lambda: injector.injected)


def _js(backend, script: str) -> object:
    results: list[object] = []
    backend.run_javascript(script, results.append)
    _wait_for(lambda: results)
    return results[0]


def _poll_actions(injector) -> list[dict]:
    found: list = []
    injector.poll_actions(found.append)
    _wait_for(lambda: found)
    return found[0]


def _run_builder_checks() -> None:
    from PySide6.QtWidgets import QApplication

    from map_widget import MapState
    from web_overlay import (
        OVERLAY_CSS,
        OVERLAY_ID,
        OVERLAY_STYLE_ID,
        WIDE_LAYOUT_MIN_WIDTH,
        build_inject_script,
        build_overlay_html,
        build_update_script,
        pixmap_data_url,
    )

    QApplication.instance() or QApplication([])
    state = MapState()
    url = pixmap_data_url(state.render_map(300))
    assert url.startswith("data:image/png;base64,")
    png = base64.b64decode(url.split(",", 1)[1])
    assert png.startswith(b"\x89PNG\r\n\x1a\n"), "map image is not a PNG"

    html = build_overlay_html(state, url)
    assert f'id="{OVERLAY_ID}"' in html
    assert 'id="rbc-overlay-zoom-in"' in html
    assert 'id="rbc-overlay-zoom-out"' in html
    assert 'id="rbc-overlay-recenter"' in html
    assert "Location: " in html

    inject = build_inject_script(state, url, 1.25)
    assert OVERLAY_STYLE_ID in inject
    assert "__rbcSetBrowserZoom" in inject
    assert "__rbcOverlayLayout" in inject
    assert f"window.innerWidth>={WIDE_LAYOUT_MIN_WIDTH}" in inject
    assert "position: fixed" in OVERLAY_CSS
    assert ".wide" in OVERLAY_CSS

    update = build_update_script(state, url)
    assert "rbc-overlay-map" in update
    assert "rbc-overlay-destination" in update

    # Map names with markup must stay data in the HTML and the script.
    state.user_buildings_coordinates = {
        "</script><img src=x onerror=alert(1)>": (41, 41)
    }
    evil_html = build_overlay_html(state, url)
    assert "</script>" not in evil_html
    assert "<img src=x" not in evil_html
    assert "&lt;/script&gt;" in evil_html
    evil_script = build_inject_script(state, url)
    assert "</script><img" not in evil_script


def _overlay_rect(backend) -> str:
    return _js(
        backend,
        "(function(){var r=document.getElementById('rbc-map-overlay')"
        ".getBoundingClientRect();return JSON.stringify({left:r.left,"
        "top:r.top,right:r.right,bottom:r.bottom,width:window.innerWidth,"
        "height:window.innerHeight,zoom:document.documentElement.style.zoom||'',"
        "scrollX:window.scrollX,scrollY:window.scrollY,"
        "wide:document.getElementById('rbc-map-overlay')"
        ".classList.contains('wide')});})()",
    )


def _assert_overlay_inside_viewport(backend) -> None:
    data = json.loads(_overlay_rect(backend))
    assert data["left"] >= -0.5 and data["top"] >= -0.5, data
    assert data["right"] <= data["width"] + 0.5, data
    assert data["bottom"] <= data["height"] + 0.5, data


def _assert_real_page_intact(backend, marker: str) -> None:
    from game_pages import GAME_PAGE_TITLE

    assert _js(backend, "document.title") == GAME_PAGE_TITLE, marker
    cells = _js(backend, "document.querySelectorAll('td').length")
    assert int(cells or 0) >= 9, (marker, cells)
    forms = _js(backend, "document.querySelectorAll('form').length")
    assert int(forms or 0) >= 5, (marker, forms)
    found = _js(
        backend,
        f"document.body.textContent.indexOf({json.dumps(marker)}) >= 0",
    )
    assert found is True, (marker, found)
    parent_ok = _js(
        backend,
        "document.getElementById('rbc-map-overlay').parentElement"
        " === document.body",
    )
    assert parent_ok is True, marker
    outside_ok = _js(
        backend,
        "!document.getElementById('main').contains("
        "document.getElementById('rbc-map-overlay'))",
    )
    assert outside_ok is True, marker


def _check_real_page(backend, injector, name: str) -> None:
    from game_pages import GAME_PAGES

    html, marker = GAME_PAGES[name]
    _load_page(
        backend,
        injector,
        html,
        f"https://probe.local/blood.pl?action=city&page={name}",
    )
    _assert_real_page_intact(backend, marker)
    assert (
        _js(backend, "document.getElementById('rbc-map-overlay') !== null")
        is True
    )
    assert (
        _js(
            backend,
            "document.getElementById('rbc-overlay-map').src.slice(0, 22)",
        )
        == "data:image/png;base64,"
    )
    _assert_overlay_inside_viewport(backend)


def _exercise_overlay(backend, state, injector, wide: bool) -> None:
    injector.inject()
    _wait_for(lambda: injector.injected)
    _assert_real_page_intact(backend, "Welcome to Omnibank")
    _assert_overlay_inside_viewport(backend)
    assert _js(backend, "document.getElementById('rbc-map-overlay') !== null")
    assert _js(backend, "document.getElementById('rbc-map-overlay-style') !== null")
    assert (
        _js(
            backend,
            "document.getElementById('rbc-overlay-map').src.slice(0, 22)",
        )
        == "data:image/png;base64,"
    )
    assert (
        _js(backend, "document.getElementById('rbc-map-overlay').classList.contains('wide')")
        is wide
    )
    assert (
        _js(backend, "document.getElementById('rbc-map-overlay').classList.contains('collapsed')")
        is not wide
    )
    # Expand / collapse toggle.
    _js(backend, "document.getElementById('rbc-overlay-toggle').click(); true")
    assert (
        _js(backend, "document.getElementById('rbc-map-overlay').classList.contains('collapsed')")
        is wide
    )
    _js(backend, "document.getElementById('rbc-overlay-toggle').click(); true")
    assert (
        _js(backend, "document.getElementById('rbc-map-overlay').classList.contains('collapsed')")
        is not wide
    )
    # Zoom controls change the browser page zoom setting, not the map.
    assert (
        _js(
            backend,
            "document.getElementById('rbc-overlay-zoom-in').click();"
            " document.documentElement.style.zoom",
        )
        == "1.1"
    )
    assert state.zoom_level == 3
    assert (
        _js(
            backend,
            "document.getElementById('rbc-overlay-zoom-out').click();"
            " document.documentElement.style.zoom",
        )
        == ""
    )
    actions = _poll_actions(injector)
    assert any(item.get("action") == "zoom" for item in actions), actions
    assert abs(backend.zoom_factor() - 1.0) < 0.01

    # Overlay buttons queue actions that reach MapState through the injector.
    state.column_start = 0
    state.row_start = 0
    _js(backend, "document.getElementById('rbc-overlay-recenter').click(); true")
    actions = _poll_actions(injector)
    assert any(item.get("action") == "recenter" for item in actions), actions
    assert state.column_start == state.character_x + 1
    assert state.row_start == state.character_y + 1

    options = state.destination_options()
    _js(
        backend,
        "var sel=document.getElementById('rbc-overlay-destination-select');"
        " sel.selectedIndex=0;"
        " document.getElementById('rbc-overlay-set').click(); true",
    )
    _poll_actions(injector)
    assert state.destination == options[0][1]

    # Map state updates are pushed back into the injected overlay.
    state.clear_destination()
    _wait_for(
        lambda: _js(
            backend,
            "document.getElementById('rbc-overlay-destination').textContent",
        )
        == "No Destination Set"
    )
    _assert_real_page_intact(backend, "Welcome to Omnibank")
    _assert_overlay_inside_viewport(backend)

    # Every real game page fixture keeps its content and the overlay fits.
    for name in ("bank", "tavern", "transit", "guild"):
        _check_real_page(backend, injector, name)


def _run_desktop_checks() -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication

    from browser_backend import DesktopBrowserBackend
    from game_pages import GAME_BANK_PAGE
    from map_widget import MapState
    from web_overlay import WebOverlayInjector

    app = QApplication.instance() or QApplication([])
    assert app is not None
    with tempfile.TemporaryDirectory() as tmp:
        backend = DesktopBrowserBackend(storage_dir=tmp)
        view = backend.create_widget()
        view.resize(900, 700)
        view.show()
        loaded: list[bool] = []
        backend.load_finished.connect(loaded.append)
        backend.load_html(
            GAME_BANK_PAGE,
            QUrl("https://probe.local/blood.pl?action=city"),
        )
        _wait_for(lambda: loaded)
        assert loaded[-1] is True
        assert _js(backend, "window.innerWidth >= 700") is True
        state = MapState()
        injector = WebOverlayInjector(backend, state)
        _exercise_overlay(backend, state, injector, wide=True)


def _run_android_checks() -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtWebView import QtWebView
    from PySide6.QtWidgets import QApplication

    from browser_backend import AndroidBrowserBackend
    from game_pages import GAME_BANK_PAGE, GAME_TAVERN_PAGE, tavern_page_url
    from map_widget import MapState
    from web_overlay import WebOverlayInjector

    QtWebView.initialize()
    app = QApplication.instance() or QApplication([])
    assert app is not None
    backend = AndroidBrowserBackend()
    widget = backend.create_widget()
    widget.resize(360, 640)
    widget.show()
    loaded: list[bool] = []
    backend.load_finished.connect(loaded.append)
    backend.load_html(
        GAME_BANK_PAGE,
        QUrl("https://probe.local/blood.pl?action=city"),
    )
    _wait_for(lambda: loaded)
    assert loaded[-1] is True
    assert _js(backend, "window.innerWidth < 700") is True
    state = MapState()
    injector = WebOverlayInjector(backend, state)
    _exercise_overlay(backend, state, injector, wide=False)

    # Page zoom survives navigation and the overlay re-injects on the real
    # tavern page, stays screen-sized and inside the viewport.
    backend.set_zoom_factor(1.5)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == "1.5"
    )
    _assert_overlay_inside_viewport(backend)
    second_url = tavern_page_url()
    before = len(loaded)
    backend.set_url(QUrl(second_url))
    _wait_for(lambda: len(loaded) > before)
    _wait_for(lambda: injector.injected)
    assert (
        _js(backend, "document.body.textContent.indexOf('Hunter\\'s Tavern')"
        " >= 0") is True
    )
    assert (
        _js(backend, "document.getElementById('rbc-map-overlay') !== null")
        is True
    )
    _assert_overlay_inside_viewport(backend)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == "1.5"
    )
    assert (
        _js(
            backend,
            "Math.abs(document.getElementById('rbc-map-overlay')"
            ".getBoundingClientRect().width - 300) < 1",
        )
        is True
    )
    backend.set_zoom_factor(1.0)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == ""
    )
    assert (
        _js(
            backend,
            "document.getElementById('rbc-map-overlay').style.zoom",
        )
        == ""
    )
    _assert_overlay_inside_viewport(backend)

    # Wide screen with page zoom: the wide panel also stays inside the viewport.
    widget.resize(900, 700)
    _wait_for(lambda: _js(backend, "window.innerWidth >= 700") is True)
    _load_page(
        backend,
        injector,
        GAME_BANK_PAGE,
        "https://probe.local/blood.pl?action=city&page=wide",
    )
    assert (
        _js(
            backend,
            "document.getElementById('rbc-map-overlay')"
            ".classList.contains('wide')",
        )
        is True
    )
    backend.set_zoom_factor(1.5)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == "1.5"
    )
    _assert_overlay_inside_viewport(backend)
    backend.set_zoom_factor(1.0)
    _wait_for(
        lambda: _js(backend, "document.documentElement.style.zoom") == ""
    )


def _run_mode(mode: str) -> None:
    if mode == "builders":
        _run_builder_checks()
    elif mode == "desktop":
        _run_desktop_checks()
    elif mode == "android":
        _run_android_checks()
    else:
        raise SystemExit(f"unknown mode: {mode}")


def main() -> int:
    """Run each web overlay check group in an isolated subprocess."""
    if len(sys.argv) == 3 and sys.argv[1] == "--mode":
        _run_mode(sys.argv[2])
        return 0
    script = str(Path(__file__).resolve())
    for mode in ("builders", "desktop", "android"):
        print(f"checking web overlay ({mode})...", flush=True)
        result = subprocess.run(
            [sys.executable, script, "--mode", mode], timeout=120
        )
        if result.returncode != 0:
            print(f"web overlay {mode} check failed", file=sys.stderr)
            return result.returncode
    print("web overlay checks passed (builders, desktop wide, android compact)")
    return 0


if __name__ == "__main__":
    exit_code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # PySide6 6.12 offscreen can abort during interpreter finalization after
    # QPixmap/QPainter use; all assertions above have already run.
    os._exit(exit_code)
