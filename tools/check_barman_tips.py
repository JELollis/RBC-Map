"""Regression checks for learning shop/guild locations from barman tips (AUD-058)
and from standing on a hidden guild (AUD-072)."""

from __future__ import annotations

import ast
import logging
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from bs4 import BeautifulSoup

from entry_point import main_path


MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))
MODULE_NAMES = {"fold_quotes", "barman_tip_pattern", "canonical_street_label", "canonical_street_names_by_coordinate"}
MODULE_CONSTANTS = {"_QUOTE_FOLDS", "BARMAN_TIP_TABLES", "CITY_LIMIT_ALIASES", "HIDDEN_GUILD_RE"}
METHODS = ("_upsert_mover", "learn_locations_from_barman_tips", "learn_guild_from_arrival", "extract_coordinates_from_html")
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hidden_guild.html"

SHOP_TIP = "The closest shop to here is Checkers Pawn Shop, right by Vexation and 16th."
SHOP_TIP_2 = (
    "The closest shop to here is Scrolls R Us, right by Umbrella and 27th. "
    "I do wish those damn magic shops would stay still for a while."
)
GUILD_TIP = (
    "Pssst. Travellers Guild 1 is right next to Anguish and 71st today. "
    "I don't know how much longer it will be there, though."
)


def _namespace(conn: sqlite3.Connection) -> dict:
    nodes = [n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name in MODULE_NAMES]
    nodes += [
        n for n in TREE.body
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in MODULE_CONSTANTS
    ]
    assert len(nodes) == len(MODULE_NAMES) + len(MODULE_CONSTANTS), "barman tip helpers missing"
    cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap")
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in METHODS]
    assert len(methods) == len(METHODS), "barman tip methods missing"
    namespace = {
        "re": re, "logging": logging, "BeautifulSoup": BeautifulSoup, "DB_PATH": None,
        "sqlite3": SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace)
    return namespace


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE shops (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE, `Column` TEXT, Row TEXT);
        CREATE TABLE guilds (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE, `Column` TEXT, Row TEXT);
        INSERT INTO shops (Name, `Column`, Row) VALUES
            ('Checkers Pawn Shop', 'NA', 'NA'),
            ('Scrolls R Us', 'Steel', '2nd'),
            ('Scrolls ‘n’ Stuff', 'NA', 'NA');
        INSERT INTO guilds (Name, `Column`, Row) VALUES ('Travellers Guild 1', 'NA', 'NA'), ('Allurists Guild 1', 'NA', 'NA');
    """)
    return conn


def _window(namespace: dict):
    window_cls = type("Window", (), {name: namespace[name] for name in METHODS})
    window = window_cls()
    # Real coordinates for the streets the fixtures use (from the seed tables).
    window.columns = {"WCL": 0, "Western City Limits": 0, "Anguish": 1, "Umbrella": 2, "Vexation": 3,
                      "Cobalt": 110, "Chagrin": 112}
    window.rows = {"NCL": 0, "Northern City Limits": 0, "16th": 1, "27th": 2, "71st": 3, "28th": 56, "29th": 58}
    window.character_x = window.character_y = None
    window.zoom_level = 3
    window._seen_buildings = set()
    window._flush_reports = Mock()
    window.refresh_map_data_from_db = Mock()
    return window


def _locations(conn, table):
    return {name: (col, row) for name, col, row in conn.execute(f"SELECT Name, `Column`, Row FROM {table}")}


def check_pattern() -> None:
    conn = _db()
    pattern = _namespace(conn)["barman_tip_pattern"]
    m = pattern("Checkers Pawn Shop").search(SHOP_TIP)
    assert (m["col"], m["row"]) == ("Vexation", "16th")
    m = pattern("Travellers Guild 1").search(GUILD_TIP)
    assert (m["col"], m["row"]) == ("Anguish", "71st"), "guild wording with 'today'"
    m = pattern("Scrolls R Us").search(SHOP_TIP_2)
    assert (m["col"], m["row"]) == ("Umbrella", "27th"), "flavour sentence must not be captured"
    assert not pattern("Travellers Guild 1").search("Travellers Guild 10 is right next to Anguish and 71st today.")


def check_learning() -> None:
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns)
    html = f"<html><body><p>{SHOP_TIP}</p><p>{GUILD_TIP}</p><p>{SHOP_TIP_2}</p></body></html>"
    window.learn_locations_from_barman_tips(html)
    assert _locations(conn, "shops")["Checkers Pawn Shop"] == ("Vexation", "16th")
    assert _locations(conn, "shops")["Scrolls R Us"] == ("Umbrella", "27th"), "a moved shop is updated"
    assert _locations(conn, "guilds")["Travellers Guild 1"] == ("Anguish", "71st")
    reported = window._flush_reports.call_args.args[0]
    assert sorted((r["cls"], r["name"]) for r in reported) == [
        ("guild", "Travellers Guild 1"), ("shop", "Checkers Pawn Shop"), ("shop", "Scrolls R Us"),
    ]
    window.refresh_map_data_from_db.assert_called_once()

    # Page replay or Back: no second report and no map refresh.
    window._flush_reports.reset_mock()
    window.refresh_map_data_from_db.reset_mock()
    window.learn_locations_from_barman_tips(html)
    window._flush_reports.assert_not_called()
    window.refresh_map_data_from_db.assert_not_called()


def check_safeguards() -> None:
    conn = _db()
    window = _window(_namespace(conn))
    before = (_locations(conn, "shops"), _locations(conn, "guilds"))
    for text in (
        "The closest shop to here is Imaginary Emporium, right by Vexation and 16th.",  # unknown name
        "The closest shop to here is Checkers Pawn Shop, right by Nowhere and 16th.",   # unknown street
        "The closest shop to here is Checkers Pawn Shop, right by 16th and Vexation.",  # swapped axes
        "Nothing to see here.",
    ):
        window.learn_locations_from_barman_tips(f"<p>{text}</p>")
    assert (_locations(conn, "shops"), _locations(conn, "guilds")) == before
    window._flush_reports.assert_not_called()


def check_quotes_and_city_limits() -> None:
    conn = _db()
    window = _window(_namespace(conn))
    window.learn_locations_from_barman_tips(
        "<p>The closest shop to here is SCROLLS 'N' STUFF, right by Western City Limits and Northern City Limits.</p>"
    )
    assert _locations(conn, "shops")["Scrolls ‘n’ Stuff"] == ("WCL", "NCL"), (
        "curly-quote DB names match straight quotes, and city limits are stored canonically"
    )


def check_hidden_guild_arrival() -> None:
    conn = _db()
    window = _window(_namespace(conn))
    html = FIXTURE.read_text(encoding="utf-8")
    # Use the app's own parser for the player's position on this real page.
    window.character_x, window.character_y = window.extract_coordinates_from_html(html)
    assert (window.character_x, window.character_y) == (109, 55), (window.character_x, window.character_y)
    window.learn_guild_from_arrival(html)
    assert _locations(conn, "guilds")["Allurists Guild 1"] == ("Cobalt", "28th")
    window._flush_reports.assert_called_once_with(
        [{"cls": "guild", "name": "Allurists Guild 1", "col": "Cobalt", "row": "28th"}]
    )
    window.refresh_map_data_from_db.assert_called_once()

    # Replay: nothing new.
    window._flush_reports.reset_mock()
    window.learn_guild_from_arrival(html)
    window._flush_reports.assert_not_called()

    # Unknown guild names and pages without the arrival text learn nothing.
    before = _locations(conn, "guilds")
    window.learn_guild_from_arrival(html.replace("Allurists Guild 1", "Imaginary Guild 9"))
    window.learn_guild_from_arrival("<p>Nothing here.</p>")
    assert _locations(conn, "guilds") == before


def main() -> None:
    check_pattern()
    check_learning()
    check_safeguards()
    check_quotes_and_city_limits()
    check_hidden_guild_arrival()
    print("barman-tip and guild-arrival checks passed")


if __name__ == "__main__":
    main()
