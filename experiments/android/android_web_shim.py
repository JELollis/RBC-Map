"""Qt WebEngine / keyring compatibility layer for the Android prototype.

``main_1.0.6.py`` uses a small part of the Qt WebEngine API and ``keyring``.
The PySide6 Android wheel has no QtWebEngine and no keyring package.  This
module provides the same small API over the validated Android backends:

- ``QWebEngineView`` / ``QWebEnginePage`` wrap ``AndroidBrowserBackend``
  (Qt 6.12 ``QWebView``).
- ``QWebEngineProfile`` / ``QWebEngineCookieStore`` wrap the shared cookie
  store.  Cookies set before the web view exists (saved cookies loaded at
  startup) are queued and flushed when the view attaches.
- ``QWebChannel`` / ``QWebEngineSettings`` are no-op stubs.
- ``QNetworkCookie`` is a small stand-in for the Qt Network class (Qt Network
  is not loaded in the Android build).
- ``install_keyring_adapter()`` connects the app's ``keyring`` calls to
  ``AndroidCredentialBackend`` (Android Keystore).

Desktop builds keep using the real Qt WebEngine classes; this module is only
imported when ``main_1.0.6.py`` detects Android.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QDateTime, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QVBoxLayout, QWidget

from browser_backend import AndroidBrowserBackend, BrowserCookie

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# QNetworkCookie stand-in
# ---------------------------------------------------------------------------


class _CookieBytes:
    """Minimal stand-in for the QByteArray methods the app calls."""

    def __init__(self, data: bytes):
        self._data = bytes(data)

    def data(self) -> bytes:
        return self._data

    def __bytes__(self) -> bytes:
        return self._data

    def toStdString(self) -> str:  # pragma: no cover - Qt compatibility only
        return self._data.decode("utf-8", "replace")


class QNetworkCookie:
    """Cookie object with the API surface used by ``main_1.0.6.py``."""

    def __init__(self, name: bytes | str = b"", value: bytes | str = b""):
        self._name = name.encode() if isinstance(name, str) else bytes(name)
        self._value = value.encode() if isinstance(value, str) else bytes(value)
        self._domain = ""
        self._path = "/"
        self._secure = False
        self._http_only = False
        self._expiration = QDateTime()

    def name(self) -> _CookieBytes:
        return _CookieBytes(self._name)

    def value(self) -> _CookieBytes:
        return _CookieBytes(self._value)

    def domain(self) -> str:
        return self._domain

    def path(self) -> str:
        return self._path

    def setDomain(self, domain: str) -> None:  # noqa: N802
        self._domain = domain or ""

    def setPath(self, path: str) -> None:  # noqa: N802
        self._path = path or "/"

    def isSecure(self) -> bool:  # noqa: N802
        return self._secure

    def setSecure(self, secure: bool) -> None:  # noqa: N802
        self._secure = bool(secure)

    def isHttpOnly(self) -> bool:  # noqa: N802
        return self._http_only

    def setHttpOnly(self, http_only: bool) -> None:  # noqa: N802
        self._http_only = bool(http_only)

    def expirationDate(self) -> QDateTime:  # noqa: N802
        return self._expiration

    def setExpirationDate(self, expiration: QDateTime) -> None:  # noqa: N802
        self._expiration = expiration

    def isSessionCookie(self) -> bool:  # noqa: N802
        return not self._expiration.isValid()

    def toBrowserCookie(self) -> BrowserCookie:  # noqa: N802
        expiration = None
        if self._expiration.isValid():
            expiration = self._expiration.toString(Qt.DateFormat.ISODate)
        return BrowserCookie(
            name=self._name.decode("utf-8", "replace"),
            value=self._value.decode("utf-8", "replace"),
            domain=self._domain,
            path=self._path,
            secure=self._secure,
            http_only=self._http_only,
            expiration=expiration,
        )

    @classmethod
    def fromBrowserCookie(cls, cookie: BrowserCookie) -> "QNetworkCookie":  # noqa: N802
        obj = cls(cookie.name, cookie.value or "")
        obj.setDomain(cookie.domain)
        obj.setPath(cookie.path)
        obj.setSecure(cookie.secure)
        obj.setHttpOnly(cookie.http_only)
        if cookie.expiration:
            parsed = QDateTime.fromString(cookie.expiration, Qt.DateFormat.ISODate)
            if parsed.isValid():
                obj.setExpirationDate(parsed)
        return obj


# ---------------------------------------------------------------------------
# WebEngine stubs and wrappers
# ---------------------------------------------------------------------------


class QWebChannel(QObject):
    """No-op stand-in: QtWebView on Android has no QWebChannel."""

    def __init__(self, parent=None):
        super().__init__(parent)

    def registerObject(self, name, obj) -> None:  # noqa: N802
        logger.debug("QWebChannel.registerObject(%s) ignored on Android", name)


class QWebEngineSettings:
    """No-op settings stub (JavaScript is enabled by the backend)."""

    class WebAttribute:
        WebGLEnabled = "WebGLEnabled"
        Accelerated2dCanvasEnabled = "Accelerated2dCanvasEnabled"
        JavascriptEnabled = "JavascriptEnabled"

    def setAttribute(self, attribute, on) -> None:  # noqa: N802
        logger.debug("QWebEngineSettings.setAttribute(%s, %s) ignored", attribute, on)


class QWebEngineCookieStore(QObject):
    """Cookie store backed by ``AndroidBrowserBackend``."""

    cookieAdded = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._backend: AndroidBrowserBackend | None = None
        self._pending: list[BrowserCookie] = []

    def attach(self, backend: AndroidBrowserBackend) -> None:
        """Route later cookie calls to *backend* and flush queued cookies."""
        if self._backend is backend:
            return
        self._backend = backend
        backend.cookie_added.connect(self._on_backend_cookie)
        pending, self._pending = self._pending, []
        for cookie in pending:
            backend.set_cookie(cookie)

    def setCookie(self, cookie, origin=None) -> None:  # noqa: N802
        """Install a cookie; queue it when the web view does not exist yet."""
        if isinstance(cookie, QNetworkCookie):
            browser_cookie = cookie.toBrowserCookie()
        elif isinstance(cookie, BrowserCookie):
            browser_cookie = cookie
        else:
            raise TypeError("unsupported cookie object")
        if self._backend is None:
            self._pending.append(browser_cookie)
            return
        self._backend.set_cookie(browser_cookie)

    def _on_backend_cookie(self, cookie: BrowserCookie) -> None:
        if cookie.value is None:
            # QtWebView cannot read HttpOnly cookie values. Skip instead of
            # saving an empty secret into the credentials database.
            logger.warning(
                "Ignoring cookie '%s' on %s: value unavailable (HttpOnly)",
                cookie.name,
                cookie.domain,
            )
            return
        self.cookieAdded.emit(QNetworkCookie.fromBrowserCookie(cookie))


class QWebEngineProfile(QObject):
    """Shared profile stub around one ``QWebEngineCookieStore``."""

    _instance: "QWebEngineProfile | None" = None

    class PersistentCookiesPolicy:
        NoPersistentCookies = 0

    @classmethod
    def defaultProfile(cls) -> "QWebEngineProfile":  # noqa: N802
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self, parent=None):
        super().__init__(parent)
        self._store = QWebEngineCookieStore(self)
        self._storage_path = None

    def cookieStore(self) -> QWebEngineCookieStore:  # noqa: N802
        return self._store

    def setPersistentCookiesPolicy(self, policy) -> None:  # noqa: N802
        pass

    def setPersistentStoragePath(self, path) -> None:  # noqa: N802
        self._storage_path = str(path)


class QWebEnginePage(QObject):
    """Page wrapper over ``AndroidBrowserBackend`` for main_1.0.6.py."""

    class NavigationType:
        NavigationTypeBackForward = "back_forward"
        NavigationTypeOther = "other"

    def __init__(self, profile=None, parent=None):
        super().__init__(parent)
        self._profile = profile
        self._backend = AndroidBrowserBackend()
        self.last_main_frame_navigation = None
        self.main_frame_navigation_id = 0

    def backend(self) -> AndroidBrowserBackend:
        return self._backend

    def url(self) -> QUrl:
        return self._backend.url()

    def runJavaScript(self, script, callback=None) -> None:  # noqa: N802
        self._backend.run_javascript(script, callback)

    def toHtml(self, callback) -> None:  # noqa: N802
        self._backend.to_html(callback)

    def setWebChannel(self, channel) -> None:  # noqa: N802
        logger.debug("QWebEnginePage.setWebChannel ignored on Android")

    def profile(self):
        return self._profile

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame) -> bool:  # noqa: N802
        return True


class QWebEngineView(QWidget):
    """QWidget stand-in for QWebEngineView using Qt 6.12 QtWebView."""

    loadFinished = Signal(bool)

    def __init__(self, profile=None, parent=None):
        super().__init__(parent)
        self._profile = profile
        self._page: QWebEnginePage | None = None
        self._container: QWidget | None = None
        self._settings = QWebEngineSettings()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    # The desktop game pages are wider than a phone viewport; start slightly
    # zoomed out so the login form and page fit the screen. Users can zoom
    # with the app's Zoom in/Zoom out buttons.
    ANDROID_DEFAULT_PAGE_ZOOM = 0.75

    def _attach_page(self) -> None:
        if self._page is None:
            self._page = QWebEnginePage(self._profile, self)
        backend = self._page.backend()
        if self._container is None:
            self._container = backend.create_widget(self)
            self._layout.addWidget(self._container)
            backend.load_finished.connect(self._on_backend_load_finished)
            profile = self._profile or QWebEngineProfile.defaultProfile()
            profile.cookieStore().attach(backend)
            backend.set_zoom_factor(self.ANDROID_DEFAULT_PAGE_ZOOM)

    def _ensure_page(self) -> QWebEnginePage:
        if self._page is None:
            self._attach_page()
        return self._page

    def setPage(self, page) -> None:  # noqa: N802
        if self._page is not None:
            try:
                self._page.backend().load_finished.disconnect(
                    self._on_backend_load_finished
                )
            except Exception:
                pass
        self._page = page
        self._attach_page()

    def page(self) -> QWebEnginePage:
        return self._ensure_page()

    def settings(self) -> QWebEngineSettings:
        self._ensure_page()
        return self._settings

    def _on_backend_load_finished(self, ok: bool) -> None:
        page = self._page
        if page is not None:
            backend = page.backend()
            page.main_frame_navigation_id = backend.navigation_id()
            page.last_main_frame_navigation = (
                QWebEnginePage.NavigationType.NavigationTypeBackForward
                if backend.is_history_navigation()
                else QWebEnginePage.NavigationType.NavigationTypeOther
            )
        self.loadFinished.emit(ok)

    def url(self) -> QUrl:
        return self._ensure_page().backend().url()

    def setUrl(self, url) -> None:  # noqa: N802
        self._ensure_page().backend().set_url(url)

    def back(self) -> None:
        self._ensure_page().backend().back()

    def forward(self) -> None:
        self._ensure_page().backend().forward()

    def reload(self) -> None:
        self._ensure_page().backend().reload()

    def setZoomFactor(self, factor: float) -> None:  # noqa: N802
        self._ensure_page().backend().set_zoom_factor(factor)

    def zoomFactor(self) -> float:  # noqa: N802
        return self._ensure_page().backend().zoom_factor()

    def grab(self) -> QPixmap:
        # QtWebView cannot grab its QWindow; return an empty pixmap so
        # callers that save it do not crash with None.save().
        return QPixmap()


# ---------------------------------------------------------------------------
# keyring bridge
# ---------------------------------------------------------------------------


class AndroidKeyringBridge:
    """Expose keyring's password functions over ``AndroidCredentialBackend``."""

    def __init__(self):
        self._backend = None

    def _get_backend(self):
        if self._backend is None:
            from credential_backend import AndroidCredentialBackend

            self._backend = AndroidCredentialBackend()
        return self._backend

    def get_password(self, service: str, username: str):
        return self._get_backend().get_secret(service, username)

    def set_password(self, service: str, username: str, password: str) -> None:
        self._get_backend().set_secret(service, username, password)

    def delete_password(self, service: str, username: str) -> None:
        self._get_backend().delete_secret(service, username)

    def get_keyring(self):
        """Diagnostic helper; the Android vault is the only keyring."""
        return self._get_backend()


def install_keyring_adapter() -> AndroidKeyringBridge:
    return AndroidKeyringBridge()
