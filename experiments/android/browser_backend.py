"""Browser interface extracted from ``main_1.0.6.py`` for the Android port.

The interface covers every browser operation the real app uses:

- view setup and settings (``_init_web_profile``, ``setup_ui_components``)
- ``loadFinished`` handling and navigation history tracking
  (``NavigationTrackingPage``, ``on_webview_load_finished``)
- ``runJavaScript`` and ``toHtml`` callbacks (login, moves, CSS, HTML capture)
- cookie store access (``setup_cookie_handling``, ``load_cookies``, cookie
  injection in ``switch_to_character``)
- navigation, zoom, focus, screenshot and optional QWebChannel setup.

``main_1.0.6.py`` is not changed. ``DesktopBrowserBackend`` in
``desktop_browser_backend.py`` keeps the existing Qt WebEngine behaviour
intact; ``AndroidBrowserBackend`` wraps the Qt 6.12 ``QWebView`` validated by
the probe. This module imports no Qt WebEngine or Qt Network classes so it can
load on Android. Platform gaps found on Android are listed on the Android
class and in ``README.md``.
"""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QWidget

logger = logging.getLogger(__name__)

DEFAULT_CSS_ELEMENT_ID = "rbc-map-custom-css"

# Page zoom for backends without a native zoom API (QtWebView on Android).
# The same function is used by the injected web overlay zoom buttons so both
# control one browser zoom setting. Applied to the document root element.
BROWSER_ZOOM_JS = """
window.__rbcSetBrowserZoom = window.__rbcSetBrowserZoom || function (factor) {
    factor = Math.round(Number(factor) * 10) / 10;
    if (!isFinite(factor) || factor < 0.5) { factor = 0.5; }
    if (factor > 2.5) { factor = 2.5; }
    window.__rbcBrowserZoomFactor = factor;
    var root = document.documentElement;
    if (root && root.style) {
        root.style.zoom = factor === 1 ? '' : String(factor);
    }
    // Keep the injected overlay at screen size and inside the viewport when
    // the page is zoomed.
    var overlay = document.getElementById('rbc-map-overlay');
    if (overlay && overlay.style) {
        overlay.style.zoom = factor === 1 ? '' : String(1 / factor);
    }
    var label = document.getElementById('rbc-overlay-zoom-label');
    if (label) { label.textContent = Math.round(factor * 100) + '%'; }
    return factor;
};
"""


def build_zoom_script(factor: float) -> str:
    """Return JavaScript that sets the page zoom to *factor*."""
    return (
        BROWSER_ZOOM_JS
        + "window.__rbcSetBrowserZoom("
        + json.dumps(float(factor))
        + ");"
    )


def build_style_script(css: str, element_id: str = DEFAULT_CSS_ELEMENT_ID) -> str:
    """Return JavaScript that injects or replaces a style element.

    The CSS is passed as a JSON string literal so backticks, ``${...}`` and
    ``</style>`` in a theme or user CSS are data, not page script.
    """
    return (
        "(function(){var id=" + json.dumps(element_id) + ";"
        "var css=" + json.dumps(css) + ";"
        "var el=document.getElementById(id);"
        "if(!el){el=document.createElement('style');el.id=id;"
        "(document.head||document.documentElement).appendChild(el);}"
        "el.type='text/css';el.textContent=css;"
        "return el.textContent;})()"
    )


@dataclass(frozen=True)
class BrowserCookie:
    """Platform-neutral cookie, matching the app's ``cookies`` table columns."""

    name: str
    value: Optional[str]
    domain: str
    path: str = "/"
    secure: bool = False
    http_only: bool = False
    expiration: Optional[str] = None  # ISO date, as stored in SQLite


class BrowserBackend(QObject):
    """Operations the real app needs from its embedded browser.

    Callbacks passed to ``run_javascript()`` and ``to_html()`` run on the GUI
    thread. ``cookie_added`` emits :class:`BrowserCookie` objects.
    """

    load_finished = Signal(bool)
    cookie_added = Signal(object)

    # False when the platform cannot attach a QWebChannel to the page.
    supports_web_channel = True

    @abstractmethod
    def create_widget(self, parent: QWidget | None = None) -> QWidget:
        """Create and return the browser widget for the UI layout."""

    @abstractmethod
    def url(self) -> QUrl:
        """Return the current page URL."""

    @abstractmethod
    def set_url(self, url: QUrl | str) -> None:
        """Navigate to *url*."""

    @abstractmethod
    def load_html(self, html: str, base_url: QUrl | None = None) -> None:
        """Load *html* directly (used by probe and checks)."""

    @abstractmethod
    def back(self) -> None:
        """Go back in history."""

    @abstractmethod
    def forward(self) -> None:
        """Go forward in history."""

    @abstractmethod
    def reload(self) -> None:
        """Reload the current page."""

    @abstractmethod
    def run_javascript(
        self,
        script: str,
        callback: Callable[[object], None] | None = None,
    ) -> None:
        """Run *script* in the page and pass its result to *callback*."""

    @abstractmethod
    def to_html(self, callback: Callable[[str], None]) -> None:
        """Pass the current page HTML to *callback*."""

    @abstractmethod
    def set_cookie(self, cookie: BrowserCookie) -> None:
        """Install one cookie in the browser profile."""

    @abstractmethod
    def clear_cookies(self) -> None:
        """Delete all cookies in the browser profile."""

    @abstractmethod
    def navigation_id(self) -> int:
        """Monotonic id of the latest main-frame navigation."""

    @abstractmethod
    def is_history_navigation(self) -> bool:
        """True when the latest navigation came from Back/Forward history."""

    @abstractmethod
    def apply_css(
        self, css: str, element_id: str = DEFAULT_CSS_ELEMENT_ID
    ) -> None:
        """Inject or replace one style element in the current page."""

    @abstractmethod
    def set_zoom_factor(self, factor: float) -> None:
        """Set the page zoom factor."""

    @abstractmethod
    def zoom_factor(self) -> float:
        """Return the page zoom factor."""

    @abstractmethod
    def grab(self) -> QPixmap | None:
        """Grab the browser view, or return None when unsupported."""

    @abstractmethod
    def focus(self) -> None:
        """Give keyboard focus to the browser view."""

    def set_web_channel(self, channel: object) -> None:
        """Attach a QWebChannel when the platform supports it."""
        if not self.supports_web_channel:
            raise NotImplementedError(
                "QWebChannel is not available in QtWebView on Android"
            )
        raise NotImplementedError("web channel is not implemented")


# ---------------------------------------------------------------------------
# Android implementation (Qt 6.12 QtWebView)
# ---------------------------------------------------------------------------


def __getattr__(name: str):
    """Load the desktop backend only when it is requested."""
    if name in {
        "DesktopBrowserBackend",
        "NavigationTrackingPage",
        "is_history_navigation",
    }:
        import desktop_browser_backend

        return getattr(desktop_browser_backend, name)
    raise AttributeError(name)


class _JsResultRelay(QObject):
    """Deliver a QtWebView JS callback on the GUI thread.

    QtWebView calls ``runJavaScript`` callbacks on a thread without an event
    dispatcher on Android, so a queued signal is required before using timers.
    """

    received = Signal(object)

    def __init__(self, callback: Callable[[object], None]):
        super().__init__()
        self._callback = callback
        self.received.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def _deliver(self, value: object) -> None:
        try:
            self._callback(value)
        finally:
            self.deleteLater()


class AndroidBrowserBackend(BrowserBackend):
    """Qt 6.12 ``QWebView`` implementation for Android.

    Call ``QtWebView.initialize()`` before creating ``QApplication``. Known
    platform differences from the desktop backend:

    - ``cookieAdded`` reports only domain and name. Cookies installed through
      :meth:`set_cookie` keep their value from the pending call. For other
      cookies (for example a server ``Set-Cookie``), the backend reads the
      value through JavaScript ``document.cookie``. HttpOnly cookies are not
      visible to JavaScript, so their ``BrowserCookie.value`` is ``None``.
    - ``QWebView`` does not expose navigation types; only calls through this
      backend's ``back()``/``forward()`` are marked as history navigation.
      Page-script history traversal is not detected.
    - ``QWebView`` has no native zoom API; :meth:`set_zoom_factor` changes the
      page zoom with injected CSS (``document.documentElement.style.zoom``) and
      re-applies it after each successful page load.
    - ``QWebView`` has no ``QWebChannel`` and is a ``QWindow``, so web channel
      setup raises ``NotImplementedError`` and ``grab()`` returns ``None``.
    - JavaScript callbacks are relayed to the GUI thread by this class.
    """

    supports_web_channel = False

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        from PySide6.QtWebView import (
            QWebView,
            QWebViewLoadingInfo,
            QWebViewSettings,
        )

        self._QWebView = QWebView
        self._LoadingStatus = QWebViewLoadingInfo.LoadStatus
        self._view = QWebView()
        settings = self._view.settings()
        settings.setAttribute(
            QWebViewSettings.WebAttribute.JavaScriptEnabled, True
        )
        settings.setAttribute(
            QWebViewSettings.WebAttribute.LocalStorageEnabled, True
        )
        self._view.loadingChanged.connect(self._on_loading_changed)
        self._view.cookieAdded.connect(self._on_cookie_added)
        self._container: QWidget | None = None
        self._navigation_id = 0
        self._history_navigation = False
        self._zoom_factor = 1.0
        self._relays: set[_JsResultRelay] = set()
        # Cookies installed through set_cookie(), keyed by (domain, name) with
        # a timestamp. cookieAdded() does not carry the value on QtWebView.
        self._pending_cookies: dict[tuple[str, str], tuple[float, BrowserCookie]] = {}

    def create_widget(self, parent: QWidget | None = None) -> QWidget:
        """Wrap the QWebView window in a widget for the UI layout."""
        container = QWidget.createWindowContainer(self._view, parent)
        container.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._container = container
        return container

    def _on_loading_changed(self, info) -> None:
        status = info.status()
        if status == self._LoadingStatus.Started:
            self._navigation_id += 1
        elif status == self._LoadingStatus.Succeeded:
            self.load_finished.emit(True)
            # The new document's JS context is ready shortly after the load
            # status changes; apply the stored page zoom after that.
            QTimer.singleShot(50, self._apply_zoom)
        elif status == self._LoadingStatus.Failed:
            self.load_finished.emit(False)

    @staticmethod
    def _cookie_key(domain: str, name: str) -> tuple[str, str]:
        return domain.lstrip(".").lower(), name

    def _on_cookie_added(self, domain: str, name: str) -> None:
        """Add the missing cookie value, then emit cookie_added."""
        key = self._cookie_key(domain, name)
        pending = self._pending_cookies.pop(key, None)
        if pending is not None and time.monotonic() - pending[0] <= 5.0:
            self.cookie_added.emit(pending[1])
            return
        self._lookup_cookie_value(domain, name)

    def _lookup_cookie_value(
        self, domain: str, name: str, attempt: int = 0
    ) -> None:
        """Read a non-HttpOnly cookie value with JavaScript.

        QtWebView delivers only domain and name. Retry briefly because the
        cookie may not yet be visible to document.cookie when cookieAdded
        fires. Emit with value None if it stays unavailable.
        """
        target = json.dumps(name)
        script = (
            "(function(){var target=" + target + ";"
            "var cookie;try{cookie=document.cookie;}catch(e){return null;}"
            "var pairs=cookie?cookie.split('; '):[];"
            "for(var i=0;i<pairs.length;i++){"
            "var p=pairs[i];var eq=p.indexOf('=');if(eq<0){continue;}"
            "var k=p.slice(0,eq);if(k===target||decodeURIComponent(k)===target){"
            "var v=p.slice(eq+1);try{return decodeURIComponent(v);}"
            "catch(e){return v;}}}return null;})()"
        )

        def deliver(value: object) -> None:
            if value is not None:
                self.cookie_added.emit(
                    BrowserCookie(
                        name=name, value=str(value), domain=domain
                    )
                )
            elif attempt < 10:
                QTimer.singleShot(
                    100,
                    lambda: self._lookup_cookie_value(
                        domain, name, attempt + 1
                    ),
                )
            else:
                self.cookie_added.emit(
                    BrowserCookie(name=name, value=None, domain=domain)
                )

        self.run_javascript(script, deliver)

    def url(self) -> QUrl:
        """Return the current page URL."""
        return self._view.url()

    def set_url(self, url: QUrl | str) -> None:
        """Navigate to *url*."""
        self._history_navigation = False
        self._view.setUrl(QUrl(url))

    def load_html(self, html: str, base_url: QUrl | None = None) -> None:
        """Load *html* with an optional base URL."""
        self._history_navigation = False
        self._view.loadHtml(html, base_url or QUrl())

    def back(self) -> None:
        """Go back and mark the next load as a history navigation."""
        self._history_navigation = True
        self._view.goBack()

    def forward(self) -> None:
        """Go forward and mark the next load as a history navigation."""
        self._history_navigation = True
        self._view.goForward()

    def reload(self) -> None:
        """Reload the current page."""
        self._history_navigation = False
        self._view.reload()

    def run_javascript(
        self,
        script: str,
        callback: Callable[[object], None] | None = None,
    ) -> None:
        """Run *script* and deliver *callback* on the GUI thread."""
        if callback is not None:
            relay = _JsResultRelay(callback)
            self._relays.add(relay)
            relay.destroyed.connect(lambda *_: self._relays.discard(relay))
            self._view.runJavaScript(script, relay.received.emit)
            return
        # QtWebView requires the callback argument; discard the result.
        relay = _JsResultRelay(lambda _value: None)
        self._relays.add(relay)
        relay.destroyed.connect(lambda *_: self._relays.discard(relay))
        self._view.runJavaScript(script, relay.received.emit)

    def to_html(self, callback: Callable[[str], None]) -> None:
        """Read the document HTML with JavaScript and pass it to *callback*."""

        def deliver(value: object) -> None:
            callback("" if value is None else str(value))

        self.run_javascript("document.documentElement.outerHTML", deliver)

    def set_cookie(self, cookie: BrowserCookie) -> None:
        """Install a cookie and remember its value for cookieAdded."""
        key = self._cookie_key(cookie.domain, cookie.name)
        self._pending_cookies[key] = (time.monotonic(), cookie)
        self._view.setCookie(
            cookie.domain, cookie.name, cookie.value or ""
        )

    def clear_cookies(self) -> None:
        """Delete all cookies in the shared QtWebView store."""
        self._pending_cookies.clear()
        self._view.deleteAllCookies()

    def navigation_id(self) -> int:
        """Monotonic id of the latest started navigation."""
        return self._navigation_id

    def is_history_navigation(self) -> bool:
        """True when the latest navigation came through back()/forward()."""
        return self._history_navigation

    def apply_css(
        self, css: str, element_id: str = DEFAULT_CSS_ELEMENT_ID
    ) -> None:
        """Inject or replace one style element in the current page."""
        self.run_javascript(build_style_script(css, element_id))

    def _apply_zoom(self) -> None:
        """Apply the stored page zoom to the current document."""
        self.run_javascript(build_zoom_script(self._zoom_factor))

    def set_zoom_factor(self, factor: float) -> None:
        """Set page zoom with CSS; QtWebView has no native zoom API."""
        self._zoom_factor = float(factor)
        self._apply_zoom()

    def zoom_factor(self) -> float:
        """Return the stored page zoom factor."""
        return self._zoom_factor

    def grab(self) -> QPixmap | None:
        """Screenshots are not supported for the QtWebView QWindow."""
        return None

    def focus(self) -> None:
        """Give keyboard focus to the browser container."""
        if self._container is not None:
            self._container.setFocus()
        else:
            self._view.requestActivate()
