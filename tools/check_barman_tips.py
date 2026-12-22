"""Regression checks for learning shop/guild locations from barman tips (AUD-058),
from standing on a hidden guild (AUD-072), and for location-reporting consent."""

from __future__ import annotations

from typing import Any
import ast
import logging
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from bs4 import BeautifulSoup
from PySide6.QtCore import QUrl
from PySide6.QtWebEngineCore import QWebEnginePage

from entry_point import main_path, module_assignments
from location_name_helpers import load_location_name_helpers

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))
MODULE_NAMES = {
    "fold_quotes",
    "strip_quotes",
    "barman_tip_pattern",
    "canonical_street_label",
    "canonical_street_names_by_coordinate",
    "is_history_navigation",
    "utc_now_text",
}
MODULE_CONSTANTS = {
    "_CURRENT_CHARACTER",
    "_QUOTE_FOLDS",
    "BARMAN_TIP_TABLES",
    "CITY_LIMIT_ALIASES",
    "HIDDEN_GUILD_RE",
    "REPORTING_CONSENT_TEXT",
    "REPORTING_TERMS_VERSION",
    "GUILD_NAMES",
    "MOVE_TIME_FORMAT",
}
METHODS = (
    "_upsert_mover",
    "_known_mover_names",
    "_pick_known_name",
    "_apply_learned_mover",
    "_mark_reported",
    "learn_locations_from_barman_tips",
    "learn_guild_from_arrival",
    "extract_coordinates_from_html",
    "load_location_reporting_setting",
    "on_reporting_action_toggled",
    "toggle_location_reporting",
    "prompt_first_run_reporting_choice",
    "_reporting_off_marker",
)
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hidden_guild.html"
CURLY_SCROLLS = "Scrolls ‘n’ Stuff"

SHOP_TIP = "The closest shop to here is Checkers Pawn Shop, right by Vexation and 16th."
SHOP_TIP_2 = (
    "The closest shop to here is Scrolls R Us, right by Umbrella and 27th. "
    "I do wish those damn magic shops would stay still for a while."
)
GUILD_TIP = (
    "Pssst. Travellers Guild 1 is right next to Anguish and 71st today. "
    "I don't know how much longer it will be there, though."
)


def _class_methods(*names: str) -> list[ast.FunctionDef]:
    # noinspection DuplicatedCode
    cls = next(
        n
            for n in TREE.body
            if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap"
    )
    methods = [
        n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names
    ]
    missing = set(names) - {m.name for m in methods if isinstance(m, ast.FunctionDef)}
    assert len(methods) == len(names), f"missing methods: {missing}"
    # noinspection PyTypeChecker
    return methods


def _namespace(conn: sqlite3.Connection, connect=None) -> dict[str, Any]:
    # noinspection DuplicatedCode
    nodes: list[ast.stmt] = [
        n
        for n in TREE.body
        if isinstance(n, ast.FunctionDef) and n.name in MODULE_NAMES
    ]
    nodes.extend(module_assignments(TREE, MODULE_CONSTANTS))
    assert len(nodes) == len(MODULE_NAMES) + len(MODULE_CONSTANTS), (
        "barman tip helpers missing"
    )
    namespace: dict[str, Any] = {
        "re": re,
        "logging": logging,
        "datetime": datetime,
        "timezone": timezone,
        "QWebEnginePage": QWebEnginePage,
        "BeautifulSoup": BeautifulSoup,
        "DB_PATH": None,
        "QMessageBox": Mock(),
        "sqlite3": SimpleNamespace(
            connect=connect or (lambda _: conn), Error=sqlite3.Error
        ),
        "os": os,
    }
    load_location_name_helpers(namespace)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    exec(
        compile(
            ast.Module(body=_class_methods(*METHODS), type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        namespace,
    )
    return namespace


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
                CREATE TABLE shops (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE, `Column`
                TEXT, Row TEXT, learned_at TEXT, next_update TEXT);
                CREATE TABLE guilds (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE, `Column`
                TEXT, Row TEXT, learned_at TEXT, next_update TEXT);
                CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value
                BLOB);
                INSERT INTO shops (Name, `Column`, Row) VALUES
                    ('Checkers Pawn Shop', 'NA', 'NA'),
                    ('Scrolls R Us', 'Steel', '2nd'),
                    ('Scrolls ''n'' Stuff', 'NA', 'NA'),
                    ('Herman''s Scrolls', 'NA', 'NA');
                INSERT INTO guilds (Name, `Column`, Row) VALUES ('Travellers Guild 1',
                'NA', 'NA'), ('Allurists Guild 1', 'NA', 'NA');
            """
    )
    return conn


def _window(namespace: dict):
    window_cls = type("Window", (), {name: namespace[name] for name in METHODS})
    window = window_cls()
    # Real coordinates for the streets the fixtures use (from the seed tables).
    window.columns = {
        "WCL": 0,
        "Western City Limits": 0,
        "Anguish": 1,
        "Umbrella": 2,
        "Vexation": 3,
        "Cobalt": 110,
        "Chagrin": 112,
    }
    window.rows = {
        "NCL": 0,
        "Northern City Limits": 0,
        "16th": 1,
        "27th": 2,
        "71st": 3,
        "28th": 56,
        "29th": 58,
    }
    window.character_x = window.character_y = None
    window.zoom_level = 3
    window._seen_buildings = set()
    window._flush_reports = Mock()
    window.refresh_map_data_from_db = Mock()
    window._owe_map_reload = Mock()
    return window


def _locations(conn, table):
    return {
        name: (col, row)
        for name, col, row in conn.execute(f"SELECT Name, `Column`, Row FROM {table}")
    }


def _tip(name: str, col: str, row: str) -> str:
    return f"<p>The closest shop to here is {name}, right by {col} and {row}.</p>"


def check_pattern() -> None:
    """Exercise the tip matcher against representative game text."""
    conn = _db()
    ns = _namespace(conn)
    pattern, strip = ns["barman_tip_pattern"], ns["strip_quotes"]
    m = pattern("Checkers Pawn Shop").search(strip(SHOP_TIP))
    assert (m["col"], m["row"]) == ("Vexation", "16th")
    m = pattern("Travellers Guild 1").search(strip(GUILD_TIP))
    assert (m["col"], m["row"]) == ("Anguish", "71st"), "guild wording with 'today'"
    m = pattern("Scrolls R Us").search(strip(SHOP_TIP_2))
    assert (m["col"], m["row"]) == ("Umbrella", "27th"), (
        "flavour sentence must not be captured"
    )
    assert not pattern("Travellers Guild 1").search(
        "Travellers Guild 10 is right next to Anguish and 71st today."
    )


def check_learning() -> None:
    """Persist recognized locations under their canonical names."""
    conn = _db()
    window = _window(_namespace(conn))
    html = (
        f"<html><body><p>{SHOP_TIP}</p>"
        f"<p>{GUILD_TIP}</p>"
        f"<p>{SHOP_TIP_2}</p></body></html>"
    )
    window.learn_locations_from_barman_tips(html)
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Vexation", "16th")
    assert _locations(conn, "shops")["Scrolls R Us"] == ("Umbrella", "27th"), (
        "a moved shop is updated"
    )
    assert _locations(conn, "guilds")["Travellers Guild 1"] == ("Anguish", "71st")
    # noinspection PyProtectedMember
    reported = window._flush_reports.call_args.args[0]
    assert sorted((r["cls"], r["name"]) for r in reported) == [
        ("guild", "Travellers Guild 1"),
        ("shop", "Checkers Pawn Shop"),
        ("shop", "Scrolls R Us"),
    ]
    window.refresh_map_data_from_db.assert_called_once()

    # Page replay or Back: no second report and no map refresh.
    # noinspection PyProtectedMember
    window._flush_reports.reset_mock()
    window.refresh_map_data_from_db.reset_mock()
    window.learn_locations_from_barman_tips(html)
    # noinspection PyProtectedMember
    window._flush_reports.assert_not_called()
    window.refresh_map_data_from_db.assert_not_called()


def check_uppercase_tip() -> None:
    """Accept tips written in uppercase."""
    conn = _db()
    window = _window(_namespace(conn))
    window.learn_locations_from_barman_tips(
        "<p>THE CLOSEST SHOP TO HERE IS CHECKERS PAWN SHOP, RIGHT BY Vexation AND "
        "16th.</p>"
    )
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Vexation", "16th"), (
        "the phrase check is case-insensitive"
    )


class _FlakyCommit:
    """sqlite3 connection whose first commit fails, like a locked database."""

    def __init__(self, conn):
        self.conn, self.failures = conn, 1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type:
            self.conn.rollback()

    # noinspection PyMissingOrEmptyDocstring
    def cursor(self):
        return self.conn.cursor()

    # noinspection PyMissingOrEmptyDocstring
    def commit(self):
        if self.failures:
            self.failures -= 1
            raise sqlite3.OperationalError("database is locked")
        self.conn.commit()


def check_failed_commit_is_reported_later() -> None:
    """Ensure a failed local write does not prevent later reporting."""
    conn = _db()
    conn.commit()
    flaky = _FlakyCommit(conn)
    window = _window(_namespace(conn, connect=lambda _: flaky))
    tip = _tip("Checkers Pawn Shop", "Vexation", "16th")
    window.learn_locations_from_barman_tips(tip)  # commit fails and rolls back
    # noinspection PyProtectedMember
    window._flush_reports.assert_not_called()
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("NA", "NA")
    window.learn_locations_from_barman_tips(tip)  # next sighting succeeds
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Vexation", "16th")
    # noinspection PyProtectedMember
    window._flush_reports.assert_called_once()


def check_safeguards() -> None:
    """Reject malformed or untrusted location hints."""
    conn = _db()
    window = _window(_namespace(conn))
    before = (_locations(conn, "shops"), _locations(conn, "guilds"))
    for html in (
            _tip("Imaginary Emporium", "Vexation", "16th"),  # unknown name
            _tip("Checkers Pawn Shop", "Nowhere", "16th"),  # unknown street
            _tip("Checkers Pawn Shop", "16th", "Vexation"),  # swapped axes
            "<p>Nothing to see here.</p>",
    ):
        window.learn_locations_from_barman_tips(html)
    assert (_locations(conn, "shops"), _locations(conn, "guilds")) == before
    # noinspection PyProtectedMember
    window._flush_reports.assert_not_called()


def check_quotes_and_city_limits() -> None:
    """Parse quoted names and intersections on the edge of the city."""
    conn = _db()
    window = _window(_namespace(conn))
    window.learn_locations_from_barman_tips(
        _tip("SCROLLS 'N' STUFF", "Western City Limits", "Northern City Limits")
    )
    assert _locations(conn, "shops")["Scrolls 'n' Stuff"] == ("WCL", "NCL"), (
        "the spelling with quotes matches, and city limits are stored canonically"
    )
    # The game prints curly quotes; the location lands on the real name (AUD-059).
    conn = _db()
    window = _window(_namespace(conn))
    window.learn_locations_from_barman_tips(_tip(CURLY_SCROLLS, "Umbrella", "27th"))
    shops = _locations(conn, "shops")
    assert (
            shops["Scrolls 'n' Stuff"] == ("Umbrella", "27th")
            and CURLY_SCROLLS not in shops
    ), shops

    # A tip without the apostrophe still finds the real name.
    window.learn_locations_from_barman_tips(_tip("Hermans Scrolls", "Umbrella", "27th"))
    shops = _locations(conn, "shops")
    assert (
            shops["Herman's Scrolls"] == ("Umbrella", "27th")
            and "Hermans Scrolls" not in shops
    ), shops


def check_seeded_guild_names_before_sync() -> None:
    """Run the real create_tables + initialize_database, then learn a guild."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db_path = str(Path(tmp) / "fresh.db")
        # noinspection PyTypeChecker
        ns = _namespace(None, connect=lambda _: sqlite3.connect(db_path))
        names = ns["GUILD_NAMES"]
        # Exact spellings used by the game and the location feed (not the Powers
        # catalog's "Thievery Guild" or "Empaths Guild (ALL)").
        assert (
                len(names) == 15
                and "Thieves Guild 2" in names
                and "Allurists Guild 1" in names
        )
        assert not any("Peacekeepers" in name for name in names)

        startup = [
            n
            for n in TREE.body
            if isinstance(n, ast.FunctionDef)
               and n.name in {"create_tables", "initialize_database"}
        ]
        init_ns = dict(
            sqlite3=sqlite3,
            logging=logging,
            DB_PATH=db_path,
            GUILD_NAMES=names,
            ensure_credential_namespace=lambda _conn: None,
            migrate_schema=lambda _conn: None,
            ensure_location_indexes=lambda _conn: None,
            insert_initial_data=lambda _conn: None,
            seed_packaged_css_profiles=lambda _conn: None,
            ensure_mover_learned_at=lambda _conn: None,
            ensure_mover_schedule_triggers=lambda _conn: None,
            ensure_building_revision_triggers=lambda _conn: None,
            expire_moved_locations=lambda _conn, _now: False,
            merge_location_name_variants=lambda _conn: 0,
            utc_now_text=lambda: "2026-01-01 00:00:00",
        )
        exec(
            compile(ast.Module(body=startup, type_ignores=[]), str(MAIN), "exec"),
            init_ns,
        )
        # noinspection PyCallingNonCallable
        assert init_ns["initialize_database"](db_path), "a fresh database initializes"
        with sqlite3.connect(db_path) as check:
            seeded = {name for (name,) in check.execute("SELECT Name FROM guilds")}
        assert set(names) <= seeded, (
            "startup seeds every guild name before the first data sync"
        )

        window = _window(ns)
        window.learn_locations_from_barman_tips(
            "<p>Pssst. Thieves Guild 2 is right next to Vexation and 16th today.</p>"
        )
        with sqlite3.connect(db_path) as check:
            assert _locations(check, "guilds")["Thieves Guild 2"] == (
                "Vexation",
                "16th",
            ), "a seeded guild is learned before the first data sync"


NAV = QWebEnginePage.NavigationType


def check_history_navigation() -> None:
    """Keep historical pages from changing the live location."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns)
    is_history = ns["is_history_navigation"]
    assert is_history(NAV.NavigationTypeBackForward)
    for fresh in (
            NAV.NavigationTypeReload,
            NAV.NavigationTypeLinkClicked,
            NAV.NavigationTypeFormSubmitted,
            NAV.NavigationTypeTyped,
            None,
    ):
        assert not is_history(fresh), fresh

    # noinspection PyMissingOrEmptyDocstring
    def load(
        html: str, navigation
    ) -> None:  # what on_webview_load_finished + process_html do
        if not is_history(navigation):
            window.learn_locations_from_barman_tips(html)

    at_a = _tip("Checkers Pawn Shop", "Vexation", "16th")
    at_b = _tip("Checkers Pawn Shop", "Umbrella", "27th")
    load(at_a, NAV.NavigationTypeFormSubmitted)
    load(at_b, NAV.NavigationTypeFormSubmitted)
    load(at_a, NAV.NavigationTypeBackForward)  # Back to the older tip page
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Umbrella", "27th"), (
        "Back must not restore A"
    )

    # Reloading after Back fetches the page again and shows current data.
    load(_tip("Checkers Pawn Shop", "Anguish", "71st"), NAV.NavigationTypeReload)
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Anguish", "71st"), (
        "a reload after Back is fresh"
    )

    # A fresh tip at an earlier spot (identical HTML) is followed.
    load(at_a, NAV.NavigationTypeFormSubmitted)
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Vexation", "16th"), (
        "a fresh sighting at A wins"
    )


def check_learning_wiring() -> None:
    """Loads learn unless they came from history; zoom re-reads never learn."""
    page_cls = next(
        n
            for n in TREE.body
            if isinstance(n, ast.ClassDef) and n.name == "NavigationTrackingPage"
    )
    accept = ast.unparse(
        next(
            n
                for n in page_cls.body
                if getattr(n, "name", "") == "acceptNavigationRequest"
        )
    )
    assert "if is_main_frame" in accept and "last_main_frame_navigation" in accept

    window_cls = next(
        n
            for n in TREE.body
            if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap"
    )
    assert "setPage(NavigationTrackingPage(" in ast.unparse(window_cls), (
        "the web view must use NavigationTrackingPage"
    )

    loaded = ast.unparse(_class_methods("on_webview_load_finished")[0])
    assert (
            "last_main_frame_navigation" in loaded
            and "is_history_navigation" in loaded
            and "learn=learn" in loaded
    )
    for zoom in ("zoom_in", "zoom_out"):
        source = ast.unparse(_class_methods(zoom)[0])
        assert "learn=False" in source, f"{zoom} must not learn locations"

    check_process_html_learning_gate()


def check_learning_origin_and_navigation() -> None:
    """Only the game document may teach locations; old callbacks are ignored."""

    # noinspection PyMissingOrEmptyDocstring
    class BasePage:
        def __init__(self, *_args):
            pass

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring,PyPep8Naming
        def acceptNavigationRequest(self, *_args):
            return True

    page_cls = next(
        n
            for n in TREE.body
            if isinstance(n, ast.ClassDef) and n.name == "NavigationTrackingPage"
    )
    navigation_ns: dict[str, Any] = {"QWebEnginePage": BasePage}
    exec(
        compile(ast.Module(body=[page_cls], type_ignores=[]), str(MAIN), "exec"),
        navigation_ns,
    )
    tracking = navigation_ns["NavigationTrackingPage"](None)
    tracking.acceptNavigationRequest(
        QUrl("https://example.org"), NAV.NavigationTypeLinkClicked, False
    )
    assert tracking.main_frame_navigation_id == 0, (
        "subframe navigation must not change the main document"
    )
    tracking.acceptNavigationRequest(
        QUrl("https://quiz.ravenblack.net"), NAV.NavigationTypeReload, True
    )
    assert tracking.main_frame_navigation_id == 1, (
        "main-frame navigation invalidates old callbacks"
    )

    ns: dict[str, Any] = {
        "logging": logging,
        "is_history_navigation": lambda nav: nav == NAV.NavigationTypeBackForward,
    }
    exec(
        compile(
            ast.Module(
                body=_class_methods("on_webview_load_finished"), type_ignores=[]
            ),
            str(MAIN),
            "exec",
        ),
        ns,
    )

    # noinspection PyMissingOrEmptyDocstring
    class Page:
        # noinspection PyShadowingNames
        def __init__(self, url, navigation=None):
            self.current_url = QUrl(url)
            self.main_frame_navigation_id = 1
            self.last_main_frame_navigation = navigation
            self.callback = None

        # noinspection PyMissingOrEmptyDocstring
        def url(self):
            return self.current_url

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def toHtml(self, callback):
            self.callback = callback

    # noinspection PyMissingOrEmptyDocstring,PyShadowingNames
    def load(url, navigation=None):
        # noinspection PyShadowingNames
        page = Page(url, navigation)
        # noinspection PyShadowingNames
        window = SimpleNamespace(
            website_frame=SimpleNamespace(page=lambda: page),
            selected_character={"id": 7},
            process_html=Mock(),
            load_current_css=Mock(),
            apply_custom_css=Mock(),
            _pending_cookie_character=None,
            pending_login=False,
            pending_character_id_for_map=None,
        )
        ns["on_webview_load_finished"](window, True)
        return page, window

    for url in (
            "https://quiz.ravenblack.net/blood.pl",
            "https://quiz.ravenblack.net:443/blood.pl",
    ):
        page, window = load(url)
        page.callback("game page")
        window.process_html.assert_called_once_with(
            "game page", learn=True, character_id=7
        )

    # noinspection HttpUrlsUsage
    for url in (
            "http://quiz.ravenblack.net/blood.pl",
            "https://quiz.ravenblack.net:444/blood.pl",
            "https://quiz.ravenblack.net.example.org/blood.pl",
            "https://example.org/blood.pl",
    ):
        page, window = load(url)
        page.callback("other page")
        window.process_html.assert_called_once_with(
            "other page", learn=False, character_id=7
        )

    page, window = load(
        "https://quiz.ravenblack.net/blood.pl", NAV.NavigationTypeBackForward
    )
    page.callback("history page")
    window.process_html.assert_called_once_with(
        "history page", learn=False, character_id=7
    )

    page, window = load("https://quiz.ravenblack.net/blood.pl")
    page.main_frame_navigation_id += 1  # a reload to the same URL
    page.callback("stale page")
    window.process_html.assert_not_called()

    page, window = load("https://quiz.ravenblack.net/blood.pl")
    page.current_url = QUrl("https://example.org/blood.pl")
    page.callback("stale page")
    window.process_html.assert_not_called()


LEARNERS = (
    "learn_buildings_from_html",
    "learn_locations_from_barman_tips",
    "learn_guild_from_arrival",
)


def check_process_html_learning_gate() -> None:
    """
    Run the real process_html: learn=False calls no learner, learn=True calls all three.
    """
    ns: dict[str, Any] = {"logging": logging, "_CURRENT_CHARACTER": object()}
    exec(
        compile(
            ast.Module(body=_class_methods("process_html"), type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        ns,
    )

    # noinspection PyMissingOrEmptyDocstring
    def window():
        w = SimpleNamespace(
            extract_coordinates_from_html=Mock(return_value=(None, None)),
            extract_coins_from_html=Mock(),
        )
        # noinspection PyShadowingNames
        for name in LEARNERS:
            setattr(w, name, Mock())
        return w

    page = "<p>page</p>"
    history = window()
    ns["process_html"](history, page, learn=False, character_id=1)
    for name in LEARNERS:
        getattr(history, name).assert_not_called()
    history.extract_coins_from_html.assert_not_called()

    fresh = window()
    ns["process_html"](fresh, page, learn=True, character_id=1)
    for name in LEARNERS:
        getattr(fresh, name).assert_called_once_with(page)
    fresh.extract_coins_from_html.assert_called_once_with(page, character_id=1)

    # A failing learner or coin parse doesn't stop the others.
    failing = window()
    failing.extract_coins_from_html.side_effect = RuntimeError("coins")
    failing.learn_buildings_from_html.side_effect = RuntimeError("buildings")
    ns["process_html"](failing, page, learn=True)
    failing.learn_locations_from_barman_tips.assert_called_once_with(page)
    failing.learn_guild_from_arrival.assert_called_once_with(page)


def check_missions_not_moved_by_tips() -> None:
    """Reject location tips for fixed missions."""
    conn = _db()
    conn.execute(
        "INSERT INTO guilds (Name, `Column`, Row) VALUES ('Peacekeepers Mission 1', "
        "'Emerald', '67th')"
    )
    window = _window(_namespace(conn))
    window.learn_locations_from_barman_tips(
        "<p>Pssst. Peacekeepers Mission 1 is right next to Vexation and 16th today.</p>"
    )
    assert _locations(conn, "guilds")["Peacekeepers Mission 1"] == (
        "Emerald",
        "67th",
    ), "missions are fixed"


def check_theft_message_and_coin_isolation() -> None:
    """'<name> stole N coins from you' deducts N and can't skip location learning."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE coins (character_id INTEGER, pocket INTEGER, bank INTEGER)"
    )
    conn.execute("INSERT INTO coins VALUES (1, 100, 0)")
    ns: dict[str, Any] = {
        "re": re,
        "logging": logging,
        "DB_PATH": None,
        "_CURRENT_CHARACTER": object(),
        "sqlite3": SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error),
    }
    exec(
        compile(
            ast.Module(body=_class_methods("extract_coins_from_html"), type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        ns,
    )
    window = SimpleNamespace(selected_character={"id": 1})
    for message, pocket in (
            ("Alice stole 5 coins from you.", 95),
            ("Map Thrall 1 stole 7 coins from you.", 88),
    ):
        ns["extract_coins_from_html"](window, f"<p>{message}</p>")
        assert conn.execute("SELECT pocket FROM coins").fetchone() == (pocket,), message
    ns["extract_coins_from_html"](window, "<p>Bob gave you 10 coins.</p>")
    assert conn.execute("SELECT pocket FROM coins").fetchone() == (98,)

    # Idle and robbed several times: every rob line on the page counts,
    # including a repeat by the same vampire.
    conn.execute("UPDATE coins SET pocket = 100")
    ns["extract_coins_from_html"](
        window,
        "<p>Alice stole 5 coins from you.</p><p>Map Thrall 1 stole 7 coins from "
        "you.</p>"
        "<p>Alice stole 5 coins from you.</p><p>Bob gave you 2 coins.</p>",
    )
    assert conn.execute("SELECT pocket FROM coins").fetchone() == (85,), (
        "all rob lines (and the gift) count"
    )
    conn.execute("UPDATE coins SET pocket = 98")

    # A pocket balance shown on the page wins; the theft is already in it.
    ns["extract_coins_from_html"](
        window, "<p>Alice stole 5 coins from you.</p><p>You have 93 coins.</p>"
    )
    assert conn.execute("SELECT pocket FROM coins").fetchone() == (93,), (
        "no double count"
    )

    # Coins belong to the character the page was loaded for: after a switch,
    # an earlier character's page writes nothing to the new one.
    conn.execute("INSERT INTO coins VALUES (2, 40, 0)")
    ns["extract_coins_from_html"](window, "<p>You have 500 coins.</p>", character_id=2)
    assert conn.execute(
        "SELECT character_id, pocket FROM coins ORDER BY character_id"
    ).fetchall() == [(1, 93), (2, 40)], (
        "a page requested for character 2 can't credit character 1"
    )
    ns["extract_coins_from_html"](window, "<p>You have 90 coins.</p>", character_id=1)
    assert conn.execute(
        "SELECT pocket FROM coins WHERE character_id = 1"
    ).fetchone() == (90,)
    # A page loaded before any character was selected belongs to nobody.
    ns["extract_coins_from_html"](window, "<p>You have 7 coins.</p>", character_id=None)
    assert conn.execute(
        "SELECT pocket FROM coins WHERE character_id = 1"
    ).fetchone() == (90,), (
        "a page captured with no character can't credit the one selected later"
    )

    # process_html: only fresh pages update coins (Back/Forward pages are old,
    # zoom re-reads were already counted), in an error boundary of their own.
    process = ast.unparse(_class_methods("process_html")[0])
    coins = process.index(
        "self.extract_coins_from_html(html, character_id=character_id)"
    )
    gate = process.rfind("if learn:", 0, coins)
    assert gate != -1 and process.rfind("try:", gate, coins) != -1, (
        "coins parse only for fresh pages, guarded"
    )
    assert process.index("except", coins) < process.index(
        "learn_buildings_from_html"
    ), "a coin failure can't skip the learners"


def check_hidden_guild_arrival() -> None:
    """Locate a hidden guild from the captured arrival page."""
    conn = _db()
    window = _window(_namespace(conn))
    html = FIXTURE.read_text(encoding="utf-8")
    # The app's own parser reads the player's position from this real page.
    # Missing/malformed anchors must never shift the map to the next square.
    for zoom in (5, 7):
        for x_field in (
                "",
                '<input name="x">',
                '<input name="x" value="bad"><input name="x" value="3">',
        ):
            page = (
                '<table><tr><td class="cityblock"></td></tr></table>'
                + x_field
                + '<input name="y" value="7">'
            )
            assert window.extract_coordinates_from_html(page, zoom_level=zoom) == (
                None,
                None,
            )
    assert window.extract_coordinates_from_html(html) == (109, 55)
    # A stale stored position must not be used.
    window.character_x, window.character_y = 3, 3
    window.learn_guild_from_arrival(html)
    assert _locations(conn, "guilds")["Allurists Guild 1"] == ("Cobalt", "28th")
    # noinspection PyProtectedMember
    window._flush_reports.assert_called_once_with([
        {"cls": "guild", "name": "Allurists Guild 1", "col": "Cobalt", "row": "28th"}
    ])
    window.refresh_map_data_from_db.assert_called_once()

    # Replay: nothing new.
    # noinspection PyProtectedMember
    window._flush_reports.reset_mock()
    window.learn_guild_from_arrival(html)
    # noinspection PyProtectedMember
    window._flush_reports.assert_not_called()

    # Unknown guild names, pages without the arrival text, and pages whose own
    # position can't be read (even with a stored one) learn nothing.
    before = _locations(conn, "guilds")
    window.learn_guild_from_arrival(
        html.replace("Allurists Guild 1", "Imaginary Guild 9")
    )
    window.learn_guild_from_arrival("<p>Nothing here.</p>")
    window.learn_guild_from_arrival(
        "<p>You have come upon a hidden guild!<BR /><B>Travellers Guild 1</B></p>"
    )
    assert _locations(conn, "guilds") == before

    # A failed map reload after the commit is owed and retried.
    conn.execute(
        "UPDATE guilds SET `Column` = 'NA', Row = 'NA' WHERE Name = 'Allurists Guild 1'"
    )
    # noinspection PyProtectedMember
    window._seen_buildings.clear()
    window.refresh_map_data_from_db = Mock(return_value=False)
    window.learn_guild_from_arrival(html)
    # noinspection PyProtectedMember
    window._owe_map_reload.assert_called_once()


def check_hidden_guild_arrival_zoom_independent() -> None:
    """At the northern city limit the arrival square is the same at every zoom."""
    row = lambda y: "".join(
        f'<td><input name="x" value="{x}"><input name="y" value="{y}"></td>'
            for x in (109, 111)
    )
    html = (
        "<p>You have come upon a hidden guild!<BR /><B>Allurists Guild 1</B></p><table>"
        '<tr><td class="cityblock"></td><td class="cityblock"></td><td '
        'class="cityblock"></td></tr>'
        f"<tr>{row(0)}</tr><tr>{row(1)}</tr></table>"
    )
    learned = {}
    for zoom in (3, 5, 7):
        conn = _db()
        window = _window(_namespace(conn))
        window.zoom_level = zoom
        window.learn_guild_from_arrival(html)
        learned[zoom] = _locations(conn, "guilds")["Allurists Guild 1"]
    assert learned[3] != ("NA", "NA") and learned[3][0] == "Cobalt", learned
    assert learned[5] == learned[3] and learned[7] == learned[3], (
        "the same page gives one square",
        learned,
    )


def check_failed_opt_out_survives_restart() -> None:
    """Turning reporting off must hold after a restart even if the save fails."""
    with tempfile.TemporaryDirectory() as tmp:
        db = sqlite3.connect(":memory:")
        db.execute(
            "CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value BLOB)"
        )
        db.execute("INSERT INTO settings VALUES ('locations_reporting_enabled', 1)")
        ns = _namespace(db)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        db.execute(
            "INSERT INTO settings VALUES ('locations_reporting_terms', ?)",
            (ns["REPORTING_TERMS_VERSION"],),
        )
        marker = Path(tmp) / "reporting_off"

        locked = _namespace(
            db, connect=Mock(side_effect=sqlite3.Error("database is locked"))
        )
        locked["DB_PATH"] = ns["DB_PATH"]
        window = _window(locked)
        window.location_reporting_enabled = True
        window.toggle_location_reporting(False)
        assert window.location_reporting_enabled is False
        assert marker.exists(), "a failed opt-out save is recorded beside the database"

        restarted = _window(ns)  # the database still says on
        restarted.load_location_reporting_setting()
        assert restarted.location_reporting_enabled is False, (
            "the opt-out holds after a restart"
        )
        # noinspection PyProtectedMember
        assert restarted._reporting_pref_was_unset is False, (
            "and the user is not prompted again"
        )

        locked["QMessageBox"] = Mock()
        window.toggle_location_reporting(True)  # opting in can't be saved either
        assert marker.exists(), "the opt-out marker stays until an opt-in is saved"
        locked["QMessageBox"].warning.assert_called_once()
        assert "off again" in locked["QMessageBox"].warning.call_args.args[2]

        marker.unlink()
        # Removing this path as a file fails even when SQLite is writable.
        marker.mkdir()
        restarted.toggle_location_reporting(True)
        assert restarted.location_reporting_enabled is True
        assert "this session only" in ns["QMessageBox"].warning.call_args.args[2]
        after_restart = _window(ns)
        after_restart.load_location_reporting_setting()
        assert after_restart.location_reporting_enabled is False
        marker.rmdir()
        marker.touch()

        restarted.toggle_location_reporting(
            True
        )  # opting in again (saved) clears the marker
        assert not marker.exists()
        again = _window(ns)
        again.load_location_reporting_setting()
        assert again.location_reporting_enabled is True

        # Neither the database nor the marker can be written: the user is warned.
        locked["DB_PATH"] = Path(tmp) / "missing" / "rbc_map_data.db"
        locked["QMessageBox"] = Mock()
        window.toggle_location_reporting(False)
        locked["QMessageBox"].warning.assert_called_once()


def check_reporting_consent() -> None:
    """Verify that only opted-in location reports are sent."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value BLOB)"
    )
    ns = _namespace(conn)
    text = ns["REPORTING_CONSENT_TEXT"]
    assert (
            "roughly where your character was" in text
            and "Nothing is sent unless you turn this on" in text
    )

    window = _window(ns)
    window.load_location_reporting_setting()
    # noinspection PyProtectedMember
    assert (
            window.location_reporting_enabled is False
            and window._reporting_pref_was_unset is True
    ), "nothing is reported before the user opts in"

    # noinspection PyMissingOrEmptyDocstring
    def stored(enabled, terms=None):
        conn.execute("DELETE FROM settings")
        conn.execute(
            "INSERT INTO settings VALUES ('locations_reporting_enabled', ?)", (enabled,)
        )
        if terms is not None:
            conn.execute(
                "INSERT INTO settings VALUES ('locations_reporting_terms', ?)", (terms,)
            )
        w = _window(ns)
        w.load_location_reporting_setting()
        return w

    # Opted in under the old terms (no version stored): paused and asked again.
    old = stored(1)
    # noinspection PyProtectedMember
    assert (
            old.location_reporting_enabled is False
            and old._reporting_pref_was_unset is True
    )
    # noinspection PyProtectedMember
    assert old._reporting_terms_outdated is True, (
        "existing opt-ins must see the new terms"
    )
    # Agreed to the current terms: keeps reporting, no prompt.
    current = stored(1, ns["REPORTING_TERMS_VERSION"])
    # noinspection PyProtectedMember
    assert (
            current.location_reporting_enabled is True
            and current._reporting_pref_was_unset is False
    )
    # Opted out: stays off and is not asked again.
    off = stored(0)
    # noinspection PyProtectedMember
    assert (
            off.location_reporting_enabled is False
            and off._reporting_pref_was_unset is False
    )
    # The startup re-consent prompt, end to end, for both answers.
    for agree in (False, True):
        old = stored(1)  # opted in under the earlier terms
        old._ask_reporting_consent = Mock(return_value=(agree, True, "Main Vamp"))
        order = []
        old._apply_consent_credit = Mock(
            side_effect=lambda *a: (order.append("credit"), True)[1]
        )
        real_toggle = old.toggle_location_reporting
        old.toggle_location_reporting = lambda on: (
            order.append("reporting"),
            real_toggle(on),
        )
        old.reporting_action = Mock()
        old.prompt_first_run_reporting_choice()
        # noinspection PyProtectedMember
        assert "terms have changed" in old._ask_reporting_consent.call_args.args[1], (
            "re-consent uses its own headline"
        )
        # noinspection PyProtectedMember
        assert old._ask_reporting_consent.call_args.kwargs["agree_is_default"] is True
        assert old.location_reporting_enabled is agree
        if agree:
            # noinspection PyProtectedMember
            old._apply_consent_credit.assert_called_once_with(True, "Main Vamp")
            assert order == ["credit", "reporting"], (
                "credit applies before reporting resumes"
            )
        else:
            # Declining leaves credit alone.
            # noinspection PyProtectedMember
            old._apply_consent_credit.assert_not_called()
        old.reporting_action.setChecked.assert_called_once_with(agree)
        restarted = _window(ns)  # next launch reads what the prompt saved
        restarted.load_location_reporting_setting()
        assert restarted.location_reporting_enabled is agree, "the answer persists"
        # noinspection PyProtectedMember
        assert restarted._reporting_pref_was_unset is False, (
            "no prompt again after either answer"
        )

    # CodeRabbit on #71: an opt-out that could be stored nowhere keeps sharing
    # off, from both the startup prompt and the Settings toggle.
    ns["QMessageBox"] = Mock()
    gated = stored(1)  # opted in under the earlier terms, so the prompt asks again
    gated._ask_reporting_consent = Mock(return_value=(True, False, "Main Vamp"))
    gated._apply_consent_credit = Mock(return_value=False)
    seen = []
    real_toggle = gated.toggle_location_reporting
    gated.toggle_location_reporting = lambda on: (seen.append(on), real_toggle(on))[1]
    gated.reporting_action = Mock()
    gated.prompt_first_run_reporting_choice()
    assert seen == [False], "no sharing when the credit opt-out is not durable"
    gated.reporting_action.setChecked.assert_called_once_with(False)
    ns["QMessageBox"].warning.assert_called_once()

    ns["QMessageBox"] = Mock()
    settings_gated = _window(ns)
    settings_gated._ask_reporting_consent = Mock(
        return_value=(True, False, "Main Vamp")
    )
    settings_gated._apply_consent_credit = Mock(return_value=False)
    settings_gated.toggle_location_reporting = Mock()
    settings_gated.reporting_action = Mock()
    settings_gated.on_reporting_action_toggled(True)
    settings_gated.toggle_location_reporting.assert_not_called()
    settings_gated.reporting_action.setChecked.assert_called_once_with(False)
    ns["QMessageBox"].warning.assert_called_once()

    # Agreeing records the terms version with the opt-in.
    conn.execute("DELETE FROM settings")
    ns["toggle_location_reporting"](_window(ns), True)
    assert dict(conn.execute("SELECT setting_name, setting_value FROM settings")) == {
        "locations_reporting_enabled": 1,
        "locations_reporting_terms": ns["REPORTING_TERMS_VERSION"],
    }

    check_failed_opt_out_survives_restart()

    broken_ns = _namespace(conn, connect=Mock(side_effect=sqlite3.Error("unreadable")))
    broken = _window(broken_ns)
    broken.load_location_reporting_setting()
    assert broken.location_reporting_enabled is False, (
        "an unreadable preference must default to off"
    )

    # Opting in from Settings requires agreeing to the same terms.
    for agreed in (True, False):
        window._ask_reporting_consent = Mock(return_value=(agreed, False, "Main Vamp"))
        order = []
        window._apply_consent_credit = Mock(
            side_effect=lambda *a: (order.append("credit"), True)[1]
        )
        window.toggle_location_reporting = Mock(
            side_effect=lambda *a: order.append("reporting")
        )
        window.reporting_action = Mock()
        window.on_reporting_action_toggled(True)
        # noinspection PyProtectedMember
        assert window._ask_reporting_consent.call_args.args[2:4] == (
            "I Agree",
            "Cancel",
        )
        # noinspection PyProtectedMember
        assert (
                window._ask_reporting_consent.call_args.kwargs[
                    "agree_is_default"
                ] is False
        )
        if agreed:
            window.toggle_location_reporting.assert_called_once_with(True)
            # noinspection PyProtectedMember
            window._apply_consent_credit.assert_called_once_with(False, "Main Vamp")
            assert order == ["credit", "reporting"], (
                "a credit opt-out applies before reporting resumes"
            )
        else:
            window.toggle_location_reporting.assert_not_called()
            # noinspection PyProtectedMember
            window._apply_consent_credit.assert_not_called()
            window.reporting_action.setChecked.assert_called_once_with(False)

    # Turning it off needs no agreement.
    window.toggle_location_reporting = Mock()
    window._ask_reporting_consent = Mock(
        side_effect=AssertionError("no dialog when opting out")
    )
    window.on_reporting_action_toggled(False)
    window.toggle_location_reporting.assert_called_once_with(False)


def main() -> None:
    """Run the barman tips regression checks."""
    check_pattern()
    check_learning()
    check_uppercase_tip()
    check_failed_commit_is_reported_later()
    check_safeguards()
    check_quotes_and_city_limits()
    check_seeded_guild_names_before_sync()
    check_history_navigation()
    check_learning_wiring()
    check_learning_origin_and_navigation()
    check_missions_not_moved_by_tips()
    check_theft_message_and_coin_isolation()
    check_hidden_guild_arrival()
    check_hidden_guild_arrival_zoom_independent()
    check_reporting_consent()
    print("barman-tip, guild-arrival and reporting-consent checks passed")


if __name__ == "__main__":
    main()
