"""Desktop Qt WebEngine implementation of the browser interface.

Kept separate from ``browser_backend.py`` so the Android module can be imported
without Qt WebEngine or Qt Network libraries. The behaviour matches
``main_1.0.6.py``; that file is unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDateTime, QObject, Qt, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWidgets import QWidget
from PySide6.QtWebEngineCore import (
    QWebEngineCookieStore,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from browser_backend import (
    DEFAULT_CSS_ELEMENT_ID,
    BrowserBackend,
    BrowserCookie,
    build_style_script,
)


class NavigationTrackingPage(QWebEnginePage):
    """Web page that records how the latest main-frame document was reached.

    Copied from ``main_1.0.6.py`` (class ``NavigationTrackingPage``): location
    learning skips Back/Forward pages but still learns from reloads, links and
    form submissions.
    """

    def __init__(self, profile, parent=None):
        super().__init__(profile, parent)
        self.last_main_frame_navigation = None
        self.main_frame_navigation_id = 0

    def acceptNavigationRequest(  # noqa: N802 (Qt override)
        self, url, navigation_type, is_main_frame
    ):
        """Track main-frame navigation before delegating to Qt."""
        if is_main_frame:
            self.last_main_frame_navigation = navigation_type
            self.main_frame_navigation_id += 1
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


def is_history_navigation(navigation_type) -> bool:
    """True for a Back/Forward traversal to a previously shown page."""
    return navigation_type == QWebEnginePage.NavigationType.NavigationTypeBackForward


def _cookie_to_neutral(cookie: QNetworkCookie) -> BrowserCookie:
    """Convert a Qt cookie to the neutral form used by the interface."""
    name = bytes(cookie.name().data()).decode(errors="replace")
    value = bytes(cookie.value().data()).decode(errors="replace")
    expiration = None
    if not cookie.isSessionCookie():
        expiration = cookie.expirationDate().toString(Qt.DateFormat.ISODate)
    return BrowserCookie(
        name=name,
        value=value,
        domain=cookie.domain(),
        path=cookie.path(),
        secure=bool(cookie.isSecure()),
        http_only=bool(cookie.isHttpOnly()),
        expiration=expiration,
    )


def _cookie_from_neutral(cookie: BrowserCookie) -> QNetworkCookie:
    """Convert a neutral cookie to Qt's representation."""
    qt_cookie = QNetworkCookie(cookie.name.encode(), (cookie.value or "").encode())
    qt_cookie.setDomain(cookie.domain)
    qt_cookie.setPath(cookie.path or "/")
    qt_cookie.setSecure(cookie.secure)
    qt_cookie.setHttpOnly(cookie.http_only)
    if cookie.expiration:
        qt_cookie.setExpirationDate(
            QDateTime.fromString(cookie.expiration, Qt.DateFormat.ISODate)
        )
    return qt_cookie


class DesktopBrowserBackend(BrowserBackend):
    """Qt WebEngine implementation matching ``main_1.0.6.py``."""

    supports_web_channel = True

    def __init__(
        self,
        storage_dir: str | Path | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._view: QWebEngineView | None = None
        self._profile = QWebEngineProfile.defaultProfile()
        # Same policy as RBCCommunityMap._init_web_profile: cookies are
        # restored explicitly from the credential store, never persisted here.
        self._profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
        )
        if storage_dir is not None:
            self._profile.setPersistentStoragePath(str(storage_dir))
        self._cookie_store: QWebEngineCookieStore = self._profile.cookieStore()
        self._cookie_store.cookieAdded.connect(self._on_cookie_added)

    def create_widget(self, parent: QWidget | None = None) -> QWidget:
        """Create the QWebEngineView with NavigationTrackingPage."""
        view = QWebEngineView(self._profile, parent)
        view.setPage(NavigationTrackingPage(self._profile, view))
        settings = view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, False)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, False
        )
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled, True
        )
        view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        view.loadFinished.connect(self.load_finished)
        self._view = view
        return view

    def _require_view(self) -> QWebEngineView:
        if self._view is None:
            raise RuntimeError("create_widget() must be called first")
        return self._view

    def url(self) -> QUrl:
        """Return the current page URL."""
        return self._require_view().page().url()

    def set_url(self, url: QUrl | str) -> None:
        """Navigate to *url*."""
        self._require_view().setUrl(QUrl(url))

    def load_html(self, html: str, base_url: QUrl | None = None) -> None:
        """Load *html* directly."""
        self._require_view().setHtml(html, base_url or QUrl())

    def back(self) -> None:
        """Go back in history."""
        self._require_view().back()

    def forward(self) -> None:
        """Go forward in history."""
        self._require_view().forward()

    def reload(self) -> None:
        """Reload the current page."""
        self._require_view().reload()

    def run_javascript(
        self,
        script: str,
        callback: Callable[[object], None] | None = None,
    ) -> None:
        """Run *script* in the page and pass its result to *callback*."""
        page = self._require_view().page()
        if callback is None:
            page.runJavaScript(script)
        else:
            page.runJavaScript(script, callback)

    def to_html(self, callback: Callable[[str], None]) -> None:
        """Pass the current page HTML to *callback*."""
        self._require_view().page().toHtml(callback)

    def set_cookie(self, cookie: BrowserCookie) -> None:
        """Install one cookie in the default profile."""
        self._cookie_store.setCookie(
            _cookie_from_neutral(cookie), QUrl(f"https://{cookie.domain}")
        )

    def clear_cookies(self) -> None:
        """Delete all cookies in the default profile."""
        self._cookie_store.deleteAllCookies()

    def navigation_id(self) -> int:
        """Monotonic id of the latest main-frame navigation."""
        page = self._require_view().page()
        return getattr(page, "main_frame_navigation_id", 0)

    def is_history_navigation(self) -> bool:
        """True when the latest navigation came from Back/Forward history."""
        page = self._require_view().page()
        return is_history_navigation(
            getattr(page, "last_main_frame_navigation", None)
        )

    def apply_css(
        self, css: str, element_id: str = DEFAULT_CSS_ELEMENT_ID
    ) -> None:
        """Inject or replace one style element in the current page."""
        self.run_javascript(build_style_script(css, element_id))

    def set_zoom_factor(self, factor: float) -> None:
        """Set the page zoom factor."""
        self._require_view().setZoomFactor(factor)

    def zoom_factor(self) -> float:
        """Return the page zoom factor."""
        return self._require_view().zoomFactor()

    def grab(self) -> QPixmap | None:
        """Grab the browser view."""
        return self._require_view().grab()

    def focus(self) -> None:
        """Give keyboard focus to the browser view."""
        self._require_view().setFocus()

    def set_web_channel(self, channel: object) -> None:
        """Attach a QWebChannel to the page."""
        self._require_view().page().setWebChannel(channel)  # type: ignore[arg-type]

    def _on_cookie_added(self, cookie: QNetworkCookie) -> None:
        self.cookie_added.emit(_cookie_to_neutral(cookie))
