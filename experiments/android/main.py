"""Isolated Android compatibility probe; does not access RBC accounts."""

import json
import sys
import sqlite3
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, QTimer, QUrl, Signal
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLayout,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QMenu,
    QSizePolicy,
    QStackedWidget,
)
from PySide6.QtWebView import QtWebView

from browser_backend import AndroidBrowserBackend, BrowserCookie
from credential_backend import AndroidCredentialBackend, CredentialStoreError
from game_pages import (
    GAME_BANK_PAGE,
    GAME_PAGE_TITLE,
    GAME_PAGES,
    tavern_page_url,
)
from map_widget import MapState, MapWorkspace
from self_test import SelfTestRunner
from web_overlay import (
    OVERLAY_ID,
    OVERLAY_STYLE_ID,
    WebOverlayInjector,
)

WEBVIEW_PAGE_TWO_URL = tavern_page_url()
WEBVIEW_PAGE_ONE = GAME_BANK_PAGE
REAL_PAGE_NAMES = ("tavern", "transit", "guild")


# noinspection PyMissingOrEmptyDocstring
class WebViewProbe(QWidget):
    """Checks the browser interface on device: JS, cookies, navigation, HTML."""

    finished = Signal(int, int)
    OVERLAY_TEST_CSS = "body { outline: 0 solid transparent; }"

    def __init__(self, parent=None, auto_start=True):
        super().__init__(parent)
        self.setWindowTitle("RBC Map WebView probe")
        self._passed = 0
        self._failed = 0
        self._started = False
        self._finished_emitted = False
        layout = QVBoxLayout(self)
        self.results = []
        self.done = False
        self.auto_quit = False
        self.cookie_added = []
        self.stage = "load"
        self._checks_left = 0
        self._nav_before = 0

        self.backend_a = AndroidBrowserBackend()
        self.container_a = self.backend_a.create_widget()
        self.container_a.setMinimumSize(0, 0)
        self.container_a.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        layout.addWidget(self.container_a, 1)
        self.backend_b = AndroidBrowserBackend()
        self.container_b = self.backend_b.create_widget()
        self.container_b.setMinimumSize(0, 0)
        self.container_b.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        # The second view is only used for the cookie-sharing check at the end.
        self.container_b.setVisible(False)
        layout.addWidget(self.container_b, 1)
        self.status = QLabel("Starting WebView probe...")
        self.status.setWordWrap(True)
        # Long result lines must not widen the main window on a phone, and the
        # label must not take the height the WebView needs in landscape.
        self.status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self.status.setMinimumWidth(0)
        self.status.setMinimumHeight(0)
        self.status.setMaximumHeight(46)
        layout.addWidget(self.status)

        self.backend_a.load_finished.connect(self._on_load_finished)
        self.backend_a.cookie_added.connect(self._on_cookie_added)
        self.backend_b.load_finished.connect(self._on_b_load_finished)
        self.overlay_state = MapState()
        self.overlay_injector = WebOverlayInjector(
            self.backend_a, self.overlay_state
        )

        self.guard = QTimer(self)
        self.guard.setSingleShot(True)
        self.guard.timeout.connect(self._on_timeout)
        self.guard.start(90000)
        if auto_start:
            QTimer.singleShot(500, self.start)

    def start(self):
        if self._started:
            return
        self._started = True
        self._start()

    def _report(self, name, ok, detail=""):
        line = f"{'PASS' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else "")
        print("WEBVIEW_PROBE", line, flush=True)
        if ok:
            self._passed += 1
        else:
            self._failed += 1
        self.results.append(line)
        summary = f"{self._passed} passed, {self._failed} failed"
        latest = self.results[-1][:90] if self.results else ""
        self.status.setText(summary + "\n" + latest)

    @staticmethod
    def _text(value):
        if value is None:
            return ""
        return str(value)

    def _start(self):
        self.backend_a.load_html(
            WEBVIEW_PAGE_ONE,
            QUrl("https://probe.local/blood.pl?action=city"),
        )

    def _on_timeout(self):
        if not self.done:
            self.done = True
            self._report("timeout", False, f"stuck at stage {self.stage}")
            QTimer.singleShot(200, self._finish)

    def _finish(self):
        if not self.done:
            self.done = True
        self.guard.stop()
        print("WEBVIEW_PROBE complete", flush=True)
        if not self._finished_emitted:
            self._finished_emitted = True
            self.finished.emit(self._passed, self._failed)
        if self.auto_quit:
            QTimer.singleShot(300, QApplication.instance().quit)

    def _on_load_finished(self, ok):
        if self.stage == "load":
            if not ok:
                self.stage = "failed"
                self._report("page load", False, self.backend_a.url().toString())
                self._finish()
                return
            self.stage = "after_load"
            self._report("page load", True, self.backend_a.url().toString())
            QTimer.singleShot(700, self._check_page)
        elif self.stage == "navigate":
            if not ok:
                self._report("second page load", False, self.backend_a.url().toString())
                self._start_isolation()
                return
            self._report(
                "second page load",
                True,
                self.backend_a.url().toString()[:60],
            )
            QTimer.singleShot(300, self._check_navigation)
        elif self.stage == "back":
            url = self.backend_a.url()
            self._report(
                "goBack restores first page",
                ok
                and url.host() == "probe.local"
                and self.backend_a.is_history_navigation(),
                f"{url.toString()} history={self.backend_a.is_history_navigation()}",
            )
            QTimer.singleShot(200, self._start_isolation)
        elif self.stage == "realpage":
            if not ok:
                name = REAL_PAGE_NAMES[self._real_page_index]
                self._report(
                    f"real {name} page load",
                    False,
                    self.backend_a.url().toString()[:60],
                )
                self._real_page_index += 1
                self._load_next_real_page()
                return
            QTimer.singleShot(400, self._check_real_page)

    def _check_page(self):
        self._checks_left = 4
        self.backend_a.run_javascript("document.title", self._on_title)
        self.backend_a.run_javascript(
            "document.querySelectorAll('td').length >= 9", self._on_script
        )
        self.backend_a.run_javascript(
            "document.cookie='probe_js=ok; path=/'; document.cookie",
            self._on_cookie_read,
        )
        self.backend_a.to_html(self._on_html)

    def _page_check_done(self):
        self._checks_left -= 1
        if self._checks_left == 0:
            QTimer.singleShot(200, self._start_overlay_checks)

    def _start_overlay_checks(self):
        self.stage = "overlay"
        self.backend_a.apply_css(self.OVERLAY_TEST_CSS)
        QTimer.singleShot(300, self._overlay_read_state)

    def _overlay_read_state(self):
        script = (
                "(function(){var root=document.getElementById("
                + json.dumps(OVERLAY_ID)
                + ");var style=document.getElementById("
                + json.dumps(OVERLAY_STYLE_ID)
                + ");var css=document.getElementById('rbc-map-custom-css');"
                  "var img=document.getElementById('rbc-overlay-map');"
                  "var main=document.getElementById('main');"
                  "var rect=root?root.getBoundingClientRect():null;"
                  "return JSON.stringify({"
                  "title:document.title,"
                  "cells:document.querySelectorAll('td').length,"
                  "forms:document.querySelectorAll('form').length,"
                  "bankText:document.body.textContent.indexOf("
                + json.dumps("Welcome to Omnibank")
                + ")>=0,"
                  "parentBody:!!(root&&root.parentElement===document.body),"
                  "outsideMain:!!(root&&main&&!main.contains(root)),"
                  "inViewport:!!(rect&&rect.left>=-0.5&&rect.top>=-0.5"
                  "&&rect.right<=window.innerWidth+0.5"
                  "&&rect.bottom<=window.innerHeight+0.5),"
                  "rect:rect?[Math.round(rect.left),Math.round(rect.top),"
                  "Math.round(rect.right),Math.round(rect.bottom)]:null,"
                  "innerHeight:window.innerHeight,"
                  "overlay:!!root,style:!!style,"
                  "wideRule:!!(style&&style.textContent.indexOf('.wide')>=0),"
                  "map:!!(img&&img.src.indexOf('data:image/png;base64,')===0),"
                  "css:css?css.textContent:null,"
                  "buttons:!!document.getElementById('rbc-overlay-zoom-in')"
                  "&&!!document.getElementById('rbc-overlay-zoom-out'),"
                  "recenter:!!document.getElementById('rbc-overlay-recenter'),"
                  "wide:!!(root&&root.classList.contains('wide')),"
                  "innerWidth:window.innerWidth,"
                  "location:(document.getElementById('rbc-overlay-location')"
                  "||{}).textContent||''"
                  "});})()"
        )
        self.backend_a.run_javascript(script, self._on_overlay_state)

    def _on_overlay_state(self, value):
        try:
            data = json.loads(self._text(value))
        except (TypeError, ValueError):
            data = {}
        width = int(data.get("innerWidth") or 0)
        cells = int(data.get("cells") or 0)
        forms = int(data.get("forms") or 0)
        self._report(
            "real game page loaded",
            data.get("title") == GAME_PAGE_TITLE
            and cells >= 9
            and forms >= 5
            and bool(data.get("bankText")),
            f"title={data.get('title')!r} cells={cells} forms={forms}",
        )
        self._report(
            "overlay leaves game page intact",
            bool(
                data.get("bankText")
                and data.get("parentBody")
                and data.get("outsideMain")
            ),
            "overlay is a body child, #main unchanged",
        )
        self._report(
            "overlay stays inside viewport",
            bool(data.get("inViewport")),
            f"rect={data.get('rect')} viewport={width}x{data.get('innerHeight')}",
        )
        self._report(
            "overlay injected into website",
            bool(data.get("overlay") and data.get("style") and data.get("wideRule")),
            f"wide={data.get('wide')} width={width} "
            f"iconCount={len(self.overlay_state.map_icons)}",
        )
        self._report(
            "overlay shows rendered map",
            bool(data.get("map")),
            "PNG data URL",
        )
        self._report(
            "custom CSS injected into website",
            data.get("css") == self.OVERLAY_TEST_CSS,
            f"{len(data.get('css') or '')} chars",
        )
        self._report(
            "overlay layout adapts to screen size",
            data.get("wide") == (width >= 700),
            f"wide={data.get('wide')} width={width}",
        )
        self._report(
            "overlay shows current location",
            (data.get("location") or "").startswith("Location: "),
            data.get("location") or "",
        )
        self._report(
            "overlay browser zoom controls present",
            bool(data.get("buttons") and data.get("recenter")),
        )
        QTimer.singleShot(100, self._overlay_zoom_in)

    def _overlay_zoom_in(self):
        self.backend_a.run_javascript(
            "(function(){var b=document.getElementById('rbc-overlay-zoom-in');"
            "if(b){b.click();}return document.documentElement.style.zoom||'';})()",
            self._on_overlay_zoom_in,
        )

    def _on_overlay_zoom_in(self, value):
        self._overlay_zoom_in_value = self._text(value)
        self.backend_a.run_javascript(
            "(function(){var b=document.getElementById('rbc-overlay-zoom-out');"
            "if(b){b.click();}return document.documentElement.style.zoom||'';})()",
            self._on_overlay_zoom_out,
        )

    def _on_overlay_zoom_out(self, value):
        zoom_in = self._overlay_zoom_in_value
        zoom_out = self._text(value)
        self._report(
            "overlay zoom controls set browser zoom",
            zoom_in == "1.1" and zoom_out == "",
            f"{zoom_in!r} -> {zoom_out!r}",
        )
        QTimer.singleShot(100, self._overlay_recenter_test)

    def _overlay_recenter_test(self):
        self.overlay_state.column_start = 0
        self.overlay_state.row_start = 0
        self.backend_a.run_javascript(
            "(function(){var b=document.getElementById('rbc-overlay-recenter');"
            "if(b){b.click();}return true;})()",
            self._on_overlay_recenter_click,
        )

    def _on_overlay_recenter_click(self, _value):
        self.overlay_injector.poll_actions(self._on_overlay_actions)

    def _on_overlay_actions(self, actions):
        recentered = (
                self.overlay_state.column_start
                == self.overlay_state.character_x + 1
                and self.overlay_state.row_start
                == self.overlay_state.character_y + 1
        )
        has_recenter = any(
            isinstance(item, dict) and item.get("action") == "recenter"
            for item in actions
        )
        self._report(
            "overlay action reaches map state",
            has_recenter and recentered,
            f"actions={len(actions)} "
            f"start=({self.overlay_state.column_start},"
            f"{self.overlay_state.row_start})",
        )
        self.backend_a.set_zoom_factor(1.5)
        QTimer.singleShot(250, self._overlay_backend_zoom)

    def _overlay_backend_zoom(self):
        self.backend_a.run_javascript(
            "document.documentElement.style.zoom||''",
            self._on_overlay_backend_zoom,
        )

    def _on_overlay_backend_zoom(self, value):
        zoom = self._text(value)
        self.backend_a.set_zoom_factor(1.0)
        self._report(
            "backend zoom drives website zoom",
            zoom == "1.5",
            repr(zoom),
        )
        QTimer.singleShot(250, self._start_real_pages)

    def _start_real_pages(self):
        self.stage = "realpage"
        self._real_page_index = 0
        self._load_next_real_page()

    def _load_next_real_page(self):
        if self._real_page_index >= len(REAL_PAGE_NAMES):
            self._set_native_cookie()
            return
        name = REAL_PAGE_NAMES[self._real_page_index]
        html, _marker = GAME_PAGES[name]
        self.backend_a.load_html(
            html,
            QUrl(f"https://probe.local/blood.pl?action=city&page={name}"),
        )

    def _check_real_page(self):
        name = REAL_PAGE_NAMES[self._real_page_index]
        _html, marker = GAME_PAGES[name]
        script = (
                "(function(){var root=document.getElementById("
                + json.dumps(OVERLAY_ID)
                + ");var main=document.getElementById('main');"
                  "var rect=root?root.getBoundingClientRect():null;"
                  "return JSON.stringify({marker:document.body.textContent.indexOf("
                + json.dumps(marker)
                + ")>=0,cells:document.querySelectorAll('td').length,"
                  "overlay:!!root,parentBody:!!(root&&root.parentElement"
                  "===document.body),outsideMain:!!(root&&main&&!main.contains(root)),"
                  "inViewport:!!(rect&&rect.left>=-0.5&&rect.top>=-0.5"
                  "&&rect.right<=window.innerWidth+0.5"
                  "&&rect.bottom<=window.innerHeight+0.5),"
                  "rect:rect?[Math.round(rect.left),Math.round(rect.top),"
                  "Math.round(rect.right),Math.round(rect.bottom)]:null,"
                  "innerWidth:window.innerWidth,innerHeight:window.innerHeight,"
                  "map:(function(){var img=document.getElementById("
                  "'rbc-overlay-map');return !!(img&&img.src.indexOf("
                  "'data:image/png;base64,')===0);})()});})()"
        )

        def on_state(value):
            try:
                data = json.loads(self._text(value))
            except (TypeError, ValueError):
                data = {}
            ok = (
                    bool(data.get("marker"))
                    and int(data.get("cells") or 0) >= 9
                    and bool(data.get("overlay"))
                    and bool(data.get("parentBody"))
                    and bool(data.get("outsideMain"))
                    and bool(data.get("inViewport"))
                    and bool(data.get("map"))
            )
            self._report(
                f"real {name} page keeps content and overlay",
                ok,
                f"marker={data.get('marker')} cells={data.get('cells')} "
                f"overlay={data.get('overlay')} "
                f"inViewport={data.get('inViewport')} "
                f"rect={data.get('rect')} "
                f"viewport={data.get('innerWidth')}x{data.get('innerHeight')}",
            )
            self._real_page_index += 1
            self._load_next_real_page()

        self.backend_a.run_javascript(script, on_state)

    def _on_title(self, value):
        self._report(
            "runJavaScript callback",
            self._text(value) == GAME_PAGE_TITLE,
            self._text(value),
        )
        self._page_check_done()

    def _on_script(self, value):
        ok = self._text(value).lower() == "true" or value is True
        self._report(
            "page JavaScript ran",
            ok,
            "9-cell grid found" if ok else self._text(value),
        )
        self._page_check_done()

    def _on_cookie_read(self, value):
        self._report(
            "JavaScript cookie visible",
            "probe_js=ok" in self._text(value),
            self._text(value),
        )
        self._page_check_done()

    def _on_html(self, value):
        text = self._text(value)
        self._report(
            "toHtml returns page HTML",
            GAME_PAGE_TITLE in text and "Haddock and 74th" in text,
            f"{len(text)} chars",
        )
        self._page_check_done()

    def _on_cookie_added(self, cookie):
        self.cookie_added.append(cookie)

    def _set_native_cookie(self):
        self.stage = "cookie"
        self.cookie_added.clear()
        self.backend_a.set_cookie(
            BrowserCookie(
                name="probe_native",
                value="native-ok",
                domain="probe.local",
                path="/",
            )
        )
        QTimer.singleShot(500, self._check_native_cookie)

    def _check_native_cookie(self):
        native = next(
            (c for c in self.cookie_added if c.name == "probe_native"), None
        )
        self._report(
            "cookieAdded carries setCookie value",
            native is not None and native.value == "native-ok",
            repr(native),
        )
        # Simulate a cookie added outside set_cookie() (server Set-Cookie path):
        # cookieAdded fires without a pending value, so the backend must read
        # the value through JavaScript document.cookie.
        self.cookie_added.clear()
        self.backend_a._view.setCookie("probe.local", "probe_external", "external-ok")
        QTimer.singleShot(1200, self._check_external_cookie)

    def _check_external_cookie(self):
        external = next(
            (c for c in self.cookie_added if c.name == "probe_external"), None
        )
        self._report(
            "cookie value retrieved via JavaScript",
            external is not None and external.value == "external-ok",
            repr(external),
        )
        self.backend_a.run_javascript("document.cookie", self._on_native_cookie_read)

    def _on_native_cookie_read(self, value):
        text = self._text(value)
        self._report(
            "setCookie visible to JavaScript",
            "probe_native=native-ok" in text and "probe_external=external-ok" in text,
            text,
        )
        self._start_navigation()

    def _start_navigation(self):
        self.stage = "navigate"
        self._nav_before = self.backend_a.navigation_id()
        self.backend_a.set_url(QUrl(WEBVIEW_PAGE_TWO_URL))

    def _check_navigation(self):
        self._report(
            "setUrl changed URL",
            self.backend_a.url() == QUrl(WEBVIEW_PAGE_TWO_URL),
            self.backend_a.url().toString()[:60],
        )
        self._report(
            "navigation id advanced",
            self.backend_a.navigation_id() > self._nav_before,
            f"{self._nav_before} -> {self.backend_a.navigation_id()}",
        )
        self.backend_a.run_javascript(
            "!!document.getElementById(" + json.dumps(OVERLAY_ID) + ")",
            self._on_nav_overlay,
        )

    def _on_nav_overlay(self, value):
        self._report(
            "overlay re-injected after navigation",
            bool(value),
        )
        self.stage = "back"
        self.backend_a.back()

    def _start_isolation(self):
        self.stage = "isolation"
        self._report(
            "session isolation shared cookie test", True, "loading second view"
        )
        self.container_a.setVisible(False)
        self.container_b.setVisible(True)
        self.backend_b.load_html(
            WEBVIEW_PAGE_ONE,
            QUrl("https://probe.local/blood.pl?action=city"),
        )

    def _on_b_load_finished(self, ok):
        if self.stage == "isolation":
            if not ok:
                self._report("second view load", False, self.backend_b.url().toString())
                self._finish()
                return
            self.stage = "isolation_read"
            QTimer.singleShot(700, self._read_view_b_cookie)

    def _read_view_b_cookie(self):
        self.backend_b.run_javascript("document.cookie", self._on_b_cookie)

    def _on_b_cookie(self, value):
        text = self._text(value)
        shared = "probe_native=native-ok" in text
        self._report(
            "second backend sees first view cookie",
            shared,
            f"{text} ({'shared cookie store' if shared else 'isolated'})",
        )
        self.stage = "delete"
        self.backend_a.clear_cookies()
        QTimer.singleShot(1200, self._check_cookies_cleared)

    def _check_cookies_cleared(self):
        self.backend_a.run_javascript("document.cookie", self._on_cookie_after_delete)

    def _on_cookie_after_delete(self, value):
        self._report(
            "clear_cookies clears JavaScript cookie",
            "probe_native=" not in self._text(value),
            self._text(value),
        )
        self._finish()


# noinspection PyMissingOrEmptyDocstring
class _ProbeStack(QStackedWidget):
    """Stack that never lets a page force the window wider than the screen."""

    def minimumSizeHint(self):
        return QSize(0, 0)

    def sizeHint(self):
        return QSize(0, 0)


class Probe(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RBC Map Android compatibility probe")
        self._sync_screen_width_limit()
        app = QApplication.instance()
        if app is not None:
            app.primaryScreenChanged.connect(self._on_screen_changed)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            screen.availableGeometryChanged.connect(self._sync_screen_width_limit)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.menu_button = QPushButton("Menu")
        menu = QMenu(self.menu_button)
        menu.addAction("Show navigation", self.toggle_navigation)
        menu.addAction("Recenter map", self.recenter_map)
        menu.addAction("Set destination", self.open_destination_picker)
        menu.addAction("Clear destination", self.clear_destination)
        menu.addAction("Show map", self.show_map)
        menu.addSeparator()
        menu.addAction("Run Self-Test", self.run_self_test)
        menu.addAction("Test WebView", self.open_webview_probe)
        menu.addAction("Test Credentials", self.run_credential_probe)
        menu.addAction("Test Map", self.run_map_probe)
        self.menu_button.setMenu(menu)
        toolbar.addWidget(self.menu_button)
        self.webview_button = QPushButton("WebView")
        self.webview_button.clicked.connect(self.open_webview_probe)
        toolbar.addWidget(self.webview_button)
        self.credential_button = QPushButton("Credentials")
        self.credential_button.clicked.connect(self.run_credential_probe)
        toolbar.addWidget(self.credential_button)
        self.map_button = QPushButton("Map")
        self.map_button.clicked.connect(self.run_map_probe)
        toolbar.addWidget(self.map_button)
        toolbar.addStretch(1)
        selftest_row = QHBoxLayout()
        self.selftest_button = QPushButton("Run Self-Test")
        self.selftest_button.clicked.connect(self.run_self_test)
        selftest_row.addWidget(self.selftest_button)
        self.selftest_status = QLabel("Self-test not run")
        selftest_row.addWidget(self.selftest_status, 1)
        layout.addLayout(selftest_row)
        self.stack = _ProbeStack()
        self.stack.layout().setSizeConstraint(
            QLayout.SizeConstraint.SetNoConstraint
        )
        self.workspace = MapWorkspace()
        self.stack.addWidget(self.workspace)
        layout.addWidget(self.stack, 1)
        self.credential_status = QLabel()
        self.credential_status.setWordWrap(True)
        layout.addWidget(self.credential_status)
        self.info = QLabel(self.storage_check())
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.webview_probe = None
        self._self_test_runner = None

    # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
    def _storage_result(self):
        try:
            root = Path(
                QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.AppLocalDataLocation
                )
            )
            root.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(root / "probe.sqlite") as db:
                db.execute("CREATE TABLE IF NOT EXISTS probe (value INTEGER)")
                db.execute("INSERT INTO probe VALUES (1)")
                db.execute("DELETE FROM probe")
            return True, "App-local storage and SQLite: OK"
        except Exception as exc:
            return False, f"Storage check failed: {type(exc).__name__}"

    # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
    def storage_check(self):
        return self._storage_result()[1]

    # noinspection PyMissingOrEmptyDocstring
    def toggle_navigation(self):
        self.workspace.overlay.toggle_collapsed()

    # noinspection PyMissingOrEmptyDocstring
    def recenter_map(self):
        self.workspace.state.recenter_minimap()

    # noinspection PyMissingOrEmptyDocstring
    def open_destination_picker(self):
        overlay = self.workspace.overlay
        overlay.set_collapsed(False)
        overlay.destination_combo.setFocus()
        overlay.reposition()

    # noinspection PyMissingOrEmptyDocstring
    def clear_destination(self):
        self.workspace.overlay.clear_destination()

    # noinspection PyMissingOrEmptyDocstring
    def run_map_probe(self):
        """Check the ported map widget, actions, and compact overlay inline."""
        self.stack.setCurrentWidget(self.workspace)
        self.workspace.overlay.reposition()
        state = self.workspace.state
        overlay = self.workspace.overlay
        results = []

        def report(name, ok, detail=""):
            line = f"{'PASS' if ok else 'FAIL'} {name}" + (
                f": {detail}" if detail else ""
            )
            print("MAP_PROBE", line, flush=True)
            results.append(line)
            return ok

        def combo_index(prefix):
            for index in range(overlay.destination_combo.count()):
                if overlay.destination_combo.itemText(index).startswith(prefix):
                    return index
            return -1

        try:
            report(
                "real street tables loaded",
                len(state.columns) == 102 and len(state.rows) == 102,
                f"{len(state.columns)} columns, {len(state.rows)} rows",
            )
            report(
                "intersection name resolves",
                state.get_intersection_name((42, 42)) == "Kraken & 21st",
                state.get_intersection_name((42, 42)),
            )
            icons_ok = all(not pixmap.isNull() for pixmap in state.map_icons.values())
            report(
                "map icons loaded",
                icons_ok and len(state.map_icons) == 12,
                f"{len(state.map_icons)} icons",
            )

            state.clear_destination()
            state.zoom_level = 3
            state.recenter_minimap()
            report(
                "recenter centers character",
                state.column_start + state.zoom_level // 2
                == state.character_square[0]
                and state.row_start + state.zoom_level // 2
                == state.character_square[1],
                f"start=({state.column_start},{state.row_start})",
            )

            base = state.render_map(300)
            colors = {
                base.toImage().pixelColor(x, y).rgb()
                for x in range(0, 300, 30)
                for y in range(0, 300, 30)
            }
            report(
                "map renders",
                not base.isNull() and len(colors) >= 4,
                f"{len(colors)} sampled colors",
            )

            report(
                "map stays fixed at 3x3",
                state.zoom_level == 3
                and not hasattr(state, "zoom_in")
                and not hasattr(state, "zoom_out")
                and not hasattr(overlay, "zoom_in_button")
                and not hasattr(overlay, "zoom_out_button"),
                f"zoom={state.zoom_level}",
            )

            state.recenter_from_click(50, 50, 300)
            click_ok = (state.column_start, state.row_start) == (40, 40)
            state.recenter_minimap()
            report(
                "click recenter action",
                click_ok and (state.column_start, state.row_start) == (41, 41),
            )

            report(
                "overlay is a child of main window",
                not overlay.isWindow()
                and overlay.parentWidget() is self.workspace,
            )

            overlay.set_collapsed(False)
            overlay.toggle_collapsed()
            collapsed_ok = overlay.collapsed and not overlay.body.isVisible()
            overlay.toggle_collapsed()
            expanded_ok = not overlay.collapsed and overlay.body.isVisible()
            report("compact overlay collapse/expand", collapsed_ok and expanded_ok)

            report(
                "nearest info has AP costs",
                all(
                    key in state.info and "AP:" in state.info[key]
                    for key in ("bank", "transit", "tavern")
                ),
            )

            from PySide6.QtGui import QColor

            green = QColor("#008000")
            purple = QColor(170, 0, 170)
            base_green = state.color_pixel_count(base, green, tolerance=4, step=4)
            base_purple = state.color_pixel_count(base, purple, tolerance=4, step=4)

            overlay.destination_combo.setCurrentIndex(
                combo_index("Tavern · The Brass Raven")
            )
            overlay.apply_destination()
            direct_ok = (
                    state.destination == (41, 43)
                    and state.selected_route_label == "Direct Route"
                    and "AP: 1" in state.info.get("destination", "")
            )
            report(
                "set destination and direct route",
                direct_ok,
                f"dest={state.destination} route={state.selected_route_label}",
            )
            direct_pixmap = state.render_map(300)
            direct_green = state.color_pixel_count(
                direct_pixmap, green, tolerance=4, step=4
            )
            report(
                "direct route line draws",
                direct_green > base_green + 5,
                f"green samples {base_green} -> {direct_green}",
            )

            overlay.select_transit_route()
            transit_ok = (
                    state.selected_route_label == "Transit Route"
                    and state.manual_route_selection
                    and state.selected_route_path is not None
                    and len(state.selected_route_path) == 4
            )
            report(
                "manual transit route selection",
                transit_ok,
                f"route={state.selected_route_label}",
            )
            transit_pixmap = state.render_map(300)
            transit_purple = state.color_pixel_count(
                transit_pixmap, purple, tolerance=4, step=4
            )
            report(
                "transit route line draws",
                transit_purple > base_purple + 5,
                f"purple samples {base_purple} -> {transit_purple}",
            )

            overlay.destination_combo.setCurrentIndex(
                combo_index("Bank · Kraken & 21st")
            )
            overlay.apply_destination()
            report(
                "new destination resets manual route",
                state.destination == (43, 43)
                and state.manual_route_selection is False,
            )

            overlay.clear_destination()
            report(
                "clear destination action",
                state.destination is None
                and state.compass_text == "Compass: None"
                and state.info.get("destination") == "No Destination Set",
            )
            state.recenter_minimap()
            self.selftest_status.setText(
                f"MAP_PROBE {sum(1 for line in results if line.startswith('PASS'))}"
                " passed, "
                f"{sum(1 for line in results if line.startswith('FAIL'))} failed"
            )
        except Exception as exc:
            report("map probe error", False, f"{type(exc).__name__}: {exc}")
        passed = sum(1 for line in results if line.startswith("PASS"))
        failed = sum(1 for line in results if line.startswith("FAIL"))
        print("MAP_PROBE complete", flush=True)
        return passed, failed

    # noinspection PyMissingOrEmptyDocstring
    def show_map(self):
        if self._self_test_runner is not None:
            return
        self.stack.setCurrentWidget(self.workspace)
        self.workspace.overlay.reposition()

    # noinspection PyMissingOrEmptyDocstring
    def _new_webview_probe(self):
        probe = WebViewProbe(self, auto_start=False)
        self.stack.addWidget(probe)
        old = self.webview_probe
        self.webview_probe = probe
        if old is not None:
            self.stack.removeWidget(old)
            old.deleteLater()
        return probe

    # noinspection PyMissingOrEmptyDocstring
    def open_webview_probe(self):
        if self._self_test_runner is not None:
            return
        probe = self.webview_probe
        if probe is None or probe._started:
            probe = self._new_webview_probe()
        self.stack.setCurrentWidget(probe)
        probe.start()

    # noinspection PyMissingOrEmptyDocstring
    def run_self_test(self):
        """Run all probe phases in order and log one combined result."""
        if self._self_test_runner is not None:
            return
        self.stack.setCurrentWidget(self.workspace)
        self.workspace.overlay.reposition()
        self.selftest_button.setEnabled(False)
        self.selftest_status.setText("Self-test running...")
        runner = SelfTestRunner(
            [
                ("storage", lambda done: self._selftest_storage()),
                ("credentials", lambda done: self.run_credential_probe()),
                ("map", lambda done: self.run_map_probe()),
                ("ui", lambda done: self._selftest_ui()),
                ("webview", self._selftest_webview),
            ],
            parent=self,
        )
        self._self_test_runner = runner

        def on_started(name):
            print(f"SELF_TEST phase {name}", flush=True)
            self.selftest_status.setText(f"Self-test: {name}...")

        def on_phase_finished(name, passed, failed):
            print(
                f"SELF_TEST phase {name}: {passed} passed, {failed} failed",
                flush=True,
            )
            self.selftest_status.setText(
                f"Self-test: {name} ({passed} passed, {failed} failed)"
            )

        def on_line(name, ok, detail):
            verdict = "PASS" if ok else "FAIL"
            print(f"SELF_TEST {verdict} {name}: {detail}", flush=True)

        def on_finished(passed, failed):
            total = passed + failed
            verdict = "PASS" if failed == 0 and passed > 0 else "FAIL"
            print(
                "SELF_TEST complete: "
                f"{passed} passed, {failed} failed, {total} checks",
                flush=True,
            )
            print(f"SELF_TEST RESULT {verdict}", flush=True)
            self.selftest_status.setText(
                f"SELF_TEST {verdict}: {passed} passed, {failed} failed"
            )
            self._self_test_runner = None
            self.selftest_button.setEnabled(True)
            QTimer.singleShot(0, runner.deleteLater)

        runner.phase_started.connect(on_started)
        runner.phase_finished.connect(on_phase_finished)
        runner.line.connect(on_line)
        runner.finished.connect(on_finished)
        runner.start()

    # noinspection PyMissingOrEmptyDocstring
    def _selftest_storage(self):
        ok, detail = self._storage_result()
        line = f"{'PASS' if ok else 'FAIL'} {detail}"
        print("STORAGE_PROBE", line, flush=True)
        return (1, 0) if ok else (0, 1)

    # noinspection PyMissingOrEmptyDocstring
    def _selftest_ui(self):
        results = []

        def report(name, ok, detail=""):
            line = f"{'PASS' if ok else 'FAIL'} {name}" + (
                f": {detail}" if detail else ""
            )
            print("UI_PROBE", line, flush=True)
            results.append(line)
            return ok

        try:
            report("main window visible", self.isVisible())
            screen = self.screen()
            screen_width = (
                screen.availableGeometry().width()
                if screen is not None
                else self.width()
            )
            report(
                "window fits screen width",
                self.width() <= screen_width,
                f"{self.width()} <= {screen_width}",
            )
            report(
                "map workspace visible",
                self.stack.currentWidget() is self.workspace
                and self.workspace.isVisible(),
            )
            canvas = self.workspace.canvas
            report(
                "map canvas has size",
                canvas.width() > 0 and canvas.height() > 0,
                f"{canvas.width()}x{canvas.height()}",
            )
            overlay = self.workspace.overlay
            report(
                "overlay is child panel",
                not overlay.isWindow()
                and overlay.parentWidget() is self.workspace,
            )
            geo = overlay.geometry()
            report(
                "overlay inside workspace",
                geo.left() >= 0
                and geo.top() >= 0
                and geo.right() <= self.workspace.width()
                and geo.bottom() <= self.workspace.height(),
                f"{geo.x()},{geo.y()} {geo.width()}x{geo.height()} "
                f"in {self.workspace.width()}x{self.workspace.height()}",
            )
            other_buttons = (
                self.menu_button,
                self.webview_button,
                self.credential_button,
                self.map_button,
            )
            report(
                "toolbar controls present",
                self.selftest_button is not None
                and all(
                    button is not None and button.isEnabled()
                    for button in other_buttons
                ),
            )
            actions = {
                action.text()
                for action in self.menu_button.menu().actions()
                if not action.isSeparator()
            }
            expected = {
                "Show navigation",
                "Recenter map",
                "Set destination",
                "Clear destination",
                "Show map",
                "Run Self-Test",
                "Test WebView",
                "Test Credentials",
                "Test Map",
            }
            report(
                "menu actions present",
                expected.issubset(actions),
                f"{len(actions)} actions",
            )
            report(
                "storage status label",
                self.info.text().startswith(
                    "App-local storage and SQLite: OK"
                ),
                self.info.text(),
            )
        except Exception as exc:
            report("ui probe error", False, f"{type(exc).__name__}: {exc}")
        passed = sum(1 for line in results if line.startswith("PASS"))
        failed = sum(1 for line in results if line.startswith("FAIL"))
        print("UI_PROBE complete", flush=True)
        return passed, failed

    # noinspection PyMissingOrEmptyDocstring
    def _selftest_webview(self, done):
        probe = self._new_webview_probe()

        def on_finished(passed, failed):
            self.stack.setCurrentWidget(self.workspace)
            self.workspace.overlay.reposition()
            done(passed, failed)

        probe.finished.connect(on_finished)
        self.stack.setCurrentWidget(probe)
        probe.start()

    # noinspection PyMissingOrEmptyDocstring
    def run_credential_probe(self):
        """Check Android Keystore storage inside the main window."""
        results = []

        def report(name, ok, detail=""):
            line = f"{'PASS' if ok else 'FAIL'} {name}" + (
                f": {detail}" if detail else ""
            )
            print("CREDENTIAL_PROBE", line, flush=True)
            results.append(line)
            summary = (
                f"{sum(1 for l in results if l.startswith('PASS'))} passed, "
                f"{sum(1 for l in results if l.startswith('FAIL'))} failed"
            )
            self.credential_status.setText(
                summary + "\n" + "\n".join(results[-3:])
            )
            return ok

        namespace = "gate2-probe"
        marker = "gate2-keystore-ok-7c3f"
        try:
            backend = AndroidCredentialBackend()
            report("Android Keystore backend created", True, type(backend).__name__)
            report(
                "no plaintext fallback flag",
                getattr(backend, "no_plaintext_fallback", False) is True,
            )
            backend.delete_secret(namespace, "roundtrip")
            report(
                "absent secret returns None",
                backend.get_secret(namespace, "roundtrip") is None,
            )
            backend.set_secret(namespace, "roundtrip", "probe-secret-one")
            report(
                "set/get secret",
                backend.get_secret(namespace, "roundtrip") == "probe-secret-one",
            )
            backend.set_secret(namespace, "roundtrip", "probe-secret-two")
            report(
                "overwrite secret",
                backend.get_secret(namespace, "roundtrip") == "probe-secret-two",
            )
            rejected = False
            try:
                backend.set_secret(namespace, "roundtrip", "")
            except CredentialStoreError:
                rejected = True
            report("empty secret rejected", rejected)
            report(
                "existing secret kept after rejected write",
                backend.get_secret(namespace, "roundtrip") == "probe-secret-two",
            )
            backend.set_secret(namespace, "nested", "alpha")
            backend.set_secret("gate2-other", "nested", "beta")
            report(
                "namespaces isolated",
                backend.get_secret(namespace, "nested") == "alpha"
                and backend.get_secret("gate2-other", "nested") == "beta",
            )
            backend.delete_secret(namespace, "roundtrip")
            backend.delete_secret(namespace, "nested")
            backend.delete_secret("gate2-other", "nested")
            report(
                "delete secret",
                backend.get_secret(namespace, "roundtrip") is None
                and backend.get_secret(namespace, "nested") is None
                and backend.get_secret("gate2-other", "nested") is None,
            )
            backend.delete_secret(namespace, "roundtrip")
            report("delete absent secret succeeds", True)
            previous = backend.get_secret(namespace, "marker")
            if previous is None:
                backend.set_secret(namespace, "marker", marker)
                report(
                    "stored persistent marker",
                    backend.get_secret(namespace, "marker") == marker,
                )
            else:
                report("persistent marker after restart", previous == marker)
        except Exception as exc:
            report("credential probe error", False, f"{type(exc).__name__}: {exc}")
        passed = sum(1 for line in results if line.startswith("PASS"))
        failed = sum(1 for line in results if line.startswith("FAIL"))
        print("CREDENTIAL_PROBE complete", flush=True)
        return passed, failed

    def _sync_screen_width_limit(self, *_args):
        """Keep the window no wider than the current screen orientation."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        screen_width = screen.availableGeometry().width()
        if screen_width > 0 and self.maximumWidth() != screen_width:
            # A hidden stacked page can raise the minimum width; keep the
            # window at the phone screen width so nothing is clipped.  Update
            # it on rotation so the layout can use the wider landscape screen.
            self.setMaximumWidth(screen_width)

    def _on_screen_changed(self, screen):
        if screen is not None:
            screen.availableGeometryChanged.connect(self._sync_screen_width_limit)
        self._sync_screen_width_limit()

    # noinspection PyMissingOrEmptyDocstring
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_screen_width_limit()
        self.workspace.overlay.reposition()


if __name__ == "__main__":
    QtWebView.initialize()
    app = QApplication(sys.argv)
    app.setOrganizationName("RBCMap")
    app.setApplicationName("AndroidCompatibilityProbe")
    if "--webview-self-test" in sys.argv:
        window = WebViewProbe()
        window.auto_quit = True
        window.showMaximized() if sys.platform == "android" else window.resize(900, 600)
        window.show()
    else:
        window = Probe()
        if sys.platform == "android":
            window.showMaximized()
        else:
            window.resize(900, 600)
            window.show()
    sys.exit(app.exec())
