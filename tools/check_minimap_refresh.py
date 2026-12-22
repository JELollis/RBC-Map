"""Regression checks for in-session learned-location minimap refreshes."""

from __future__ import annotations

from typing import Any
import ast
import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import MethodType, SimpleNamespace
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from entry_point import main_path
from location_name_helpers import load_location_name_helpers

ROOT = Path(__file__).resolve().parent.parent
MAIN = main_path()


def _load_methods(names):
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    cls = next(
        node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "RBCCommunityMap"
    )
    wanted = [
        node
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    # noinspection PyUnresolvedReferences
    assert {node.name for node in wanted} == set(names)
    building_map = next(
        # noinspection PyUnresolvedReferences
        ast.literal_eval(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
               and any(
            isinstance(target, ast.Name) and target.id == "BUILDING_CLASS_MAP"
                for target in node.targets
        )
    )
    helper_nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
           and node.name
           in {"canonical_street_label", "canonical_street_names_by_coordinate"}
    ]
    aliases_node = next(
        node
            for node in tree.body
            if isinstance(node, ast.Assign)
               and any(
            isinstance(target, ast.Name) and target.id == "CITY_LIMIT_ALIASES"
                for target in node.targets
        )
    )
    namespace: dict[str, Any] = {
        "CITY_LIMIT_ALIASES": ast.literal_eval(aliases_node.value),
        "BeautifulSoup": BeautifulSoup,
        "BUILDING_CLASS_MAP": building_map,
        "datetime": datetime,
        "utc_now_text": lambda: "2026-01-01 00:00:00",
        "logging": logging,
        "re": re,
        "sqlite3": sqlite3,
        "timezone": timezone,
    }
    load_location_name_helpers(namespace)
    exec(
        compile(ast.Module(body=helper_nodes, type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )
    exec(
        compile(ast.Module(body=wanted, type_ignores=[]), str(MAIN), "exec"), namespace
    )
    return namespace


def _load_function(name):
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    node = next(
        item
            for item in tree.body
            if isinstance(item, ast.FunctionDef) and item.name == name
    )
    namespace: dict[str, Any] = {
        "logging": logging,
        "sqlite3": sqlite3,
        "SimpleNamespace": SimpleNamespace,
    }
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), namespace
    )
    return namespace


def _make_db(conn) -> None:
    conn.execute(
        "CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value BLOB)"
    )
    conn.execute(
        'CREATE TABLE shops (Name TEXT PRIMARY KEY, "Column" TEXT, Row TEXT, learned_at'
        ' TEXT, next_update TEXT)'
    )
    conn.commit()


CLOSED = []  # connections the learner closed


class _KeepOpen:
    """The test's shared in-memory connection; records close() instead of closing."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)

    # noinspection PyMissingOrEmptyDocstring
    def close(self):
        CLOSED.append(self)


class _FailFirstCommit(_KeepOpen):
    """Rolls back and raises on the first transaction exit, like a failed commit.

    The flag is class-level because ``connect`` builds a fresh wrapper per call.
    """

    failed = False

    def __exit__(self, *exc):
        if not _FailFirstCommit.failed:
            _FailFirstCommit.failed = True
            self._conn.rollback()
            raise sqlite3.OperationalError("simulated commit failure")
        return self._conn.__exit__(*exc)


def _learner_app(conn, refresh_error=None, keep_open=_KeepOpen):
    namespace = _load_methods({
        "_building_display_name",
        "_building_game_coord",
        "_is_curated_poi",
        "_upsert_building",
        "_upsert_mover",
        "_mark_reported",
        "learn_buildings_from_html",
        "normalize_building_name",
    })
    namespace["sqlite3"] = SimpleNamespace(
        Cursor=sqlite3.Cursor, connect=lambda _path: keep_open(conn)
    )
    namespace["DB_PATH"] = ":memory:"
    reports = []
    refreshes = []
    app = SimpleNamespace(
        _BUILDING_NAME_OVERRIDES={},
        _CURATED_POI_NAME_MARKERS=(
            "kindred hospital",
            "cloister of secrets",
            "requiem of hades",
        ),
        _seen_buildings=set(),
        character_x=0,
        character_y=0,
        columns={"Vexation": 1},
        rows={"16th": 2},
    )
    for name in (
            "_building_display_name",
            "_building_game_coord",
            "_is_curated_poi",
            "_upsert_building",
            "_mark_reported",
            "learn_buildings_from_html",
            "normalize_building_name",
    ):
        setattr(app, name, MethodType(namespace[name], app))
    app._upsert_mover = namespace["_upsert_mover"].__func__  # staticmethod
    app._flush_reports = reports.extend

    # noinspection PyMissingOrEmptyDocstring
    def refresh():
        refreshes.append(True)
        if refresh_error:
            raise refresh_error

    app.refresh_map_data_from_db = refresh
    app.owed_reloads = []
    app._owe_map_reload = lambda: app.owed_reloads.append(True)
    return app, reports, refreshes


def _shop_html() -> str:
    return (
        '<table><tr><td><input name="x" value="1"><input name="y" value="2"><span '
        'class="shop">Checkers Pawn Shop</span></td></tr></table>'
    )


# noinspection PyMissingOrEmptyDocstring
def learned_shop_refreshes_once_and_reports_once() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        _make_db(conn)
        app, reports, refreshes = _learner_app(conn)
        app.learn_buildings_from_html(_shop_html())
        assert len(reports) == 1
        assert len(refreshes) == 1
        assert app.owed_reloads == [], "a successful reload owes nothing"
        assert conn.execute('SELECT "Column", Row FROM shops').fetchone() == (
            "Vexation",
            "16th",
        )
        assert CLOSED, "the learner closes its connection after each page"

        app.learn_buildings_from_html(_shop_html())
        assert len(reports) == 1, "repeat sightings must not be reported"
        assert len(refreshes) == 1, "repeat sightings must not redraw"
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def refresh_failure_does_not_drop_report() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        _make_db(conn)
        app, reports, _refreshes = _learner_app(
            conn, RuntimeError("simulated refresh failure")
        )
        app.learn_buildings_from_html(_shop_html())
        assert len(reports) == 1, "map refresh failure must not suppress reporting"
        assert app.owed_reloads == [True], (
            "a failed reload after a committed discovery is owed and retried"
        )
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def failed_commit_retries_report_on_resight() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        _make_db(conn)
        app, reports, _refreshes = _learner_app(conn, keep_open=_FailFirstCommit)
        app.learn_buildings_from_html(_shop_html())
        assert reports == [], "a rolled-back write must not be reported"
        assert conn.execute("SELECT COUNT(*) FROM shops").fetchone() == (0,)
        # noinspection PyProtectedMember
        assert app._seen_buildings == set(), (
            "signatures stay unmarked so the resighting reports"
        )

        app.learn_buildings_from_html(_shop_html())
        assert len(reports) == 1, "the resighting after a failed commit reports once"
        assert conn.execute('SELECT "Column", Row FROM shops').fetchone() == (
            "Vexation",
            "16th",
        )
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def map_refresh_uses_map_only_load() -> None:
    map_namespace = _load_methods({"refresh_map_data_from_db"})
    load_namespace = _load_function("load_data")

    # noinspection PyMissingOrEmptyDocstring
    class FakeColor:
        def __init__(self, value):
            self.value = value

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring,PyPep8Naming
        def isValid(self):
            return True

    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(
            """
            CREATE TABLE columns (ID INTEGER, Name TEXT, Coordinate INTEGER);
            CREATE TABLE rows (ID INTEGER, Name TEXT, Coordinate INTEGER);
            CREATE TABLE banks ("Column" TEXT, Row TEXT);
            CREATE TABLE taverns (Name TEXT, "Column" TEXT, Row TEXT);
            CREATE TABLE transits (Name TEXT, "Column" TEXT, Row TEXT);
            CREATE TABLE userbuildings (Name TEXT, "Column" TEXT, Row TEXT);
            CREATE TABLE color_mappings (type TEXT, color TEXT);
            CREATE TABLE shops (Name TEXT, "Column" TEXT, Row TEXT);
            CREATE TABLE guilds (Name TEXT, "Column" TEXT, Row TEXT);
            CREATE TABLE placesofinterest (Name TEXT, "Column" TEXT, Row TEXT);
            CREATE TABLE settings (setting_name TEXT, setting_value TEXT);
            """
        )
        conn.executemany("INSERT INTO columns VALUES (?, ?, ?)", [(1, "Vexation", 1)])
        conn.executemany("INSERT INTO rows VALUES (?, ?, ?)", [(1, "16th", 2)])
        conn.executemany(
            "INSERT INTO shops VALUES (?, ?, ?)",
            [("Checkers Pawn Shop", "Vexation", "16th")],
        )
        conn.executemany(
            "INSERT INTO settings VALUES (?, ?)",
            [("keybind_config", "1"), ("css_profile", "Default")],
        )
        conn.commit()

        # noinspection PyMissingOrEmptyDocstring
        class SQLiteProxy:
            Cursor = sqlite3.Cursor
            Error = sqlite3.Error

            @staticmethod
            def connect(_path):
                """Give each reload its own connection to the seeded snapshot."""
                reader = sqlite3.connect(":memory:")
                conn.backup(reader)
                return reader

        load_namespace.update(
            closing=closing,
            DB_PATH=":memory:",
            sqlite3=SQLiteProxy,
            PySide6=SimpleNamespace(QtGui=SimpleNamespace(QColor=FakeColor)),
            load_character_secret=lambda *_args: (_ for _ in ()).throw(
                AssertionError("secret loader called")
            ),
        )
        load_data = load_namespace["load_data"]
        map_namespace["load_data"] = load_data
        map_namespace["sqlite3"] = sqlite3
        method = map_namespace["refresh_map_data_from_db"]
        method.__globals__.update(map_namespace)
        css_calls = []
        redraws = []
        app = SimpleNamespace(
            character_x=1,
            character_y=1,
            apply_minimap_colors_from_css=lambda **kwargs: css_calls.append(kwargs),
            update_minimap=lambda: redraws.append(True),
        )
        assert method(app) is True
        assert app.shops_coordinates == {"Checkers Pawn Shop": (2, 3)}
        assert css_calls == [{"textures": False}], (
            "discovery refresh must not re-download theme textures"
        )
        assert redraws == [True], "discovery refresh must redraw the minimap"

        # noinspection PyMissingOrEmptyDocstring
        def failed_redraw():
            raise RuntimeError("redraw failed")

        app.update_minimap = failed_redraw
        assert method(app) is False, (
            "a failed redraw must leave the discovery reload owed"
        )
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def minimap_textures_reused_until_theme_changes() -> None:
    namespace = _load_methods({"_update_minimap_texture", "_download_minimap_texture"})
    fetches = []
    bodies = {}
    redirects = set()
    lengths = {}

    # noinspection PyMissingOrEmptyDocstring
    class FakeRequestException(Exception):
        pass

    # noinspection PyMissingOrEmptyDocstring
    class FakeResponse:
        # noinspection PyShadowingNames
        def __init__(self, url):
            self.ok = True
            self.is_redirect = url in redirects
            body, content_type = bodies.get(url, ([b"png"], "image/png"))
            self._body = body
            self.headers = {"Content-Type": content_type}
            if url in lengths:
                self.headers["Content-Length"] = lengths[url]

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        # noinspection PyMissingOrEmptyDocstring
        def iter_content(self, chunk_size):
            assert chunk_size > 0
            yield from self._body

    # noinspection PyMissingOrEmptyDocstring
    class FakePixmap:
        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring,PyPep8Naming
        def loadFromData(self, _data):
            return True

    closed = []

    # noinspection PyMissingOrEmptyDocstring,PyShadowingNames
    def fake_get(url, timeout, stream, allow_redirects, hooks):
        assert stream is True
        assert allow_redirects is False, "a redirect could drop to http"
        fetches.append((url, timeout))
        response = FakeResponse(url)
        # noinspection PyUnresolvedReferences
        response.close = lambda: closed.append(url)
        # Like requests: the response hook runs before redirect handling,
        # which would otherwise read the whole redirect body.
        return hooks["response"](response)

    fake_requests = SimpleNamespace(RequestException=FakeRequestException, get=fake_get)
    fake_py_side6 = SimpleNamespace(QtGui=SimpleNamespace(QPixmap=FakePixmap))
    namespace.update(
        requests=fake_requests,
        PySide6=fake_py_side6,
        urlparse=urlparse,
        MINIMAP_TEXTURE_MAX_BYTES=8,
    )
    update_texture = namespace["_update_minimap_texture"]

    cached = object()
    app = SimpleNamespace(
        minimap_texture_pixmaps={"shop": cached},
        minimap_texture_urls={"shop": "https://example.test/a.png"},
        _download_minimap_texture=namespace["_download_minimap_texture"],
    )

    # Map-data refresh with an unchanged theme: reuse, no download.
    update_texture(app, "shop", "https://example.test/a.png", False)
    assert app.minimap_texture_pixmaps["shop"] is cached
    assert fetches == []

    # Theme changed without a reload (e.g. active profile deleted): drop the
    # stale pixmap rather than pairing it with the new colors.
    update_texture(app, "shop", None, False)
    assert "shop" not in app.minimap_texture_pixmaps
    assert app.minimap_texture_urls["shop"] is None
    assert fetches == []

    # A real theme change downloads once and stores the new pixmap.
    update_texture(app, "shop", "https://example.test/b.png", True)
    assert fetches == [("https://example.test/b.png", 5)]
    assert isinstance(app.minimap_texture_pixmaps["shop"], FakePixmap)
    assert app.minimap_texture_urls["shop"] == "https://example.test/b.png"

    # A theme URL that is not https is never fetched (CWE-918).
    fetches.clear()
    for url in (
            "http://example.test/c.png",
            "file:///etc/passwd",
            "ftp://x/y.png",
            "https://[bad/x.png",
    ):
        update_texture(app, "bank", url, True)
    assert fetches == []
    assert "bank" not in app.minimap_texture_pixmaps

    # An oversized or non-image body is dropped, not loaded (CWE-400).
    bodies["https://example.test/big.png"] = ([b"12345", b"67890"], "image/png")
    bodies["https://example.test/page.png"] = ([b"<html>"], "text/html")
    update_texture(app, "tavern", "https://example.test/big.png", True)
    update_texture(app, "transit", "https://example.test/page.png", True)
    assert "tavern" not in app.minimap_texture_pixmaps
    assert "transit" not in app.minimap_texture_pixmaps

    # An absurd Content-Length can't raise; the streamed cap still applies.
    lengths["https://example.test/huge-header.png"] = "9" * 5000
    lengths["https://example.test/declared-big.png"] = "999"
    update_texture(app, "alley", "https://example.test/huge-header.png", True)
    update_texture(app, "lair", "https://example.test/declared-big.png", True)
    assert isinstance(app.minimap_texture_pixmaps["alley"], FakePixmap)
    assert "lair" not in app.minimap_texture_pixmaps

    # A redirect is refused in the response hook, before its body is read,
    # and gives no texture.
    redirects.add("https://example.test/moved.png")
    update_texture(app, "guild", "https://example.test/moved.png", True)
    assert "guild" not in app.minimap_texture_pixmaps
    assert closed == ["https://example.test/moved.png"]


# noinspection PyMissingOrEmptyDocstring
def failed_redraw_releases_update_guard() -> None:
    update_minimap = _load_methods({"update_minimap"})["update_minimap"]
    draws = []

    def draw_minimap():
        """Record redraws requested by the login handler."""
        draws.append(True)
        if len(draws) == 1:
            raise RuntimeError("simulated redraw failure")

    app = SimpleNamespace(
        is_updating_minimap=False,
        selected_route_path=None,
        refresh_compass_state=lambda: None,
        draw_minimap=draw_minimap,
        update_info_frame=lambda: None,
    )
    try:
        update_minimap(app)
    except RuntimeError:
        pass
    else:
        raise AssertionError("the simulated redraw failure should propagate")
    assert app.is_updating_minimap is False, (
        "a failed redraw must release the update guard"
    )
    update_minimap(app)
    assert len(draws) == 2, "the next redraw must run after a failure"


def check_theme_colors() -> None:
    """Keep bundled modern RGB syntax compatible with existing user profiles."""
    namespace = _load_methods({"_css_color"})
    namespace["PySide6"] = SimpleNamespace(
        QtGui=SimpleNamespace(QColor=lambda *args: args)
    )
    color = namespace["_css_color"]
    assert color("rgb(179 117 255)") == (179, 117, 255, 255)
    assert color("rgb(0 255 21 / 25%)") == (0, 255, 21, 64)
    assert color("rgba(0, 255, 21, 0.25)") == (0, 255, 21, 64)
    assert color("rgb(100% 0% 50% / 0)") == (255, 0, 128, 0)
    assert color("rgb(1 2 / 0.5)") == ()
    assert color("#abcd") == ("#abcd",)


def main() -> None:
    """Run the minimap refresh regression checks."""
    check_theme_colors()
    failed_redraw_releases_update_guard()
    learned_shop_refreshes_once_and_reports_once()
    refresh_failure_does_not_drop_report()
    failed_commit_retries_report_on_resight()
    map_refresh_uses_map_only_load()
    minimap_textures_reused_until_theme_changes()
    print("all minimap-refresh checks passed")


if __name__ == "__main__":
    main()
