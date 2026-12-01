"""Regression checks for clearing shop/guild locations at their move time (AUD-057)."""

from __future__ import annotations

import ast
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from entry_point import main_path


MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))
MODULE_FUNCTIONS = {
    "utc_now_text", "ensure_mover_learned_at", "table_move_time", "expire_moved_locations", "next_move_time",
}
MODULE_CONSTANTS = {"MOVER_TABLES", "MOVE_TIME_FORMAT", "BUILDING_CLASS_MAP"}

MOVE = "2026-12-02 03:40:00"
BEFORE = "2026-12-02 03:00:00"
AFTER = "2026-12-02 04:00:00"


def _namespace(**extra) -> dict:
    nodes = [n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name in MODULE_FUNCTIONS]
    nodes += [
        n for n in TREE.body
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in MODULE_CONSTANTS
    ]
    assert len(nodes) == len(MODULE_FUNCTIONS) + len(MODULE_CONSTANTS), "move-time helpers missing"
    namespace = {"sqlite3": sqlite3, "datetime": datetime, "timezone": timezone, "logging": logging}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    namespace.update(extra)  # test overrides (e.g. a fixed clock) win over the real helpers
    return namespace


def _class_method(name: str) -> ast.FunctionDef:
    cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap")
    return next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(f"""
        CREATE TABLE shops (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE, `Column` TEXT, Row TEXT,
                            next_update TEXT, last_scraped TEXT, learned_at TEXT);
        CREATE TABLE guilds (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE, `Column` TEXT, Row TEXT,
                             next_update TEXT, last_scraped TEXT, learned_at TEXT);
        CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value TEXT);
        INSERT INTO shops (Name, `Column`, Row, next_update, learned_at) VALUES
            ('Feed Shop', 'Vexation', '16th', '{MOVE}', NULL),
            ('Seen Before Move', 'Umbrella', '27th', '{MOVE}', '{BEFORE}'),
            ('Seen After Move', 'Anguish', '71st', '{MOVE}', '{AFTER}'),
            ('Unknown Shop', 'NA', 'NA', '{MOVE}', NULL);
        INSERT INTO guilds (Name, `Column`, Row, next_update, learned_at) VALUES
            ('Thieves Guild 1', 'Vexation', '16th', '2026-12-06 00:00:00', NULL),
            ('Peacekeepers Mission 1', 'Emerald', '67th', '2026-11-01 00:00:00', NULL);
    """)
    return conn


def _locations(conn, table):
    return {name: (col, row) for name, col, row in conn.execute(f"SELECT Name, `Column`, Row FROM {table}")}


def check_expiry() -> None:
    ns = _namespace()
    conn = _db()
    assert not ns["expire_moved_locations"](conn, "2026-12-02 03:39:59"), "nothing expires before the move time"
    assert _locations(conn, "shops")["Feed Shop"] == ("Vexation", "16th")

    assert ns["expire_moved_locations"](conn, AFTER)
    shops = _locations(conn, "shops")
    assert shops["Feed Shop"] == ("NA", "NA"), "feed locations from before the move are cleared"
    assert shops["Seen Before Move"] == ("NA", "NA"), "locations seen before the move are cleared"
    assert shops["Seen After Move"] == ("Anguish", "71st"), "locations seen after the move are kept"
    guilds = _locations(conn, "guilds")
    assert guilds["Thieves Guild 1"] == ("Vexation", "16th"), "guilds have their own, later move time"
    assert guilds["Peacekeepers Mission 1"] == ("Emerald", "67th"), "missions never move"
    assert not ns["expire_moved_locations"](conn, AFTER), "running again changes nothing"

    assert ns["next_move_time"](conn, AFTER) == "2026-12-06 00:00:00", "the guild move is next"
    assert ns["next_move_time"](conn, "2026-12-07 00:00:00") is None


def check_learned_at_column() -> None:
    ns = _namespace()
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE shops (Name TEXT, `Column` TEXT, Row TEXT, next_update TEXT)")
    conn.execute("CREATE TABLE guilds (Name TEXT, `Column` TEXT, Row TEXT, next_update TEXT)")
    ns["ensure_mover_learned_at"](conn)
    ns["ensure_mover_learned_at"](conn)  # idempotent
    for table in ("shops", "guilds"):
        assert "learned_at" in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def check_sightings_are_stamped() -> None:
    ns = _namespace(utc_now_text=lambda: AFTER)
    exec(compile(ast.Module(body=[_class_method("_upsert_mover")], type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    conn = _db()
    cur = conn.cursor()
    assert upsert(cur, "shops", "Feed Shop", "Vexation", "16th") is None, "same spot: no move reported"
    assert upsert(cur, "shops", "New Shop", "Anguish", "71st") == "inserted"
    stamped = dict(conn.execute("SELECT Name, learned_at FROM shops"))
    assert stamped["Feed Shop"] == AFTER, "confirming a location re-stamps it"
    assert stamped["New Shop"] == AFTER


def check_sync_keeps_newer_learned_locations() -> None:
    ns = _namespace(DB_PATH=None)
    conn = _db()
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    exec(compile(ast.Module(body=[_class_method("update_database_with_json")], type_ignores=[]), str(MAIN), "exec"), ns)
    # A learned shop the feed doesn't list yet, seen after the snapshot.
    conn.execute(
        "INSERT INTO shops (Name, `Column`, Row, learned_at) VALUES ('Only Learned', 'Chagrin', '29th', ?)", (AFTER,)
    )
    snapshot = {
        "last_updated": "2026-12-02 03:50:00 UTC",
        "shops_next_update": "2026-12-02 09:40:00",
        "guilds_next_update": "2026-12-06 00:00:00",
        "shops": {
            "a": {"display": "Feed Shop", "column": "Cobalt", "row": "28th"},
            "b": {"display": "Seen Before Move", "column": "Cobalt", "row": "29th"},
            "c": {"display": "Seen After Move", "column": "Cobalt", "row": "30th"},
        },
        "guilds": {},
    }
    ns["update_database_with_json"](SimpleNamespace(), snapshot)
    shops = _locations(conn, "shops")
    assert shops["Feed Shop"] == ("Cobalt", "28th"), "the feed wins where nothing newer was seen"
    assert shops["Seen Before Move"] == ("Cobalt", "29th"), "a sighting older than the snapshot loses"
    assert shops["Seen After Move"] == ("Anguish", "71st"), "a sighting newer than the snapshot is kept"
    assert shops["Only Learned"] == ("Chagrin", "29th"), "a newer sighting the feed lacks is kept"
    (kept_next,) = conn.execute("SELECT next_update FROM shops WHERE Name = 'Only Learned'").fetchone()
    assert kept_next == "2026-12-02 09:40:00", "kept rows expire at the new move time"


def check_timer_and_refresh() -> None:
    ns = _namespace(DB_PATH=None)
    conn = _db()
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    timers = []

    class FakeTimer:
        def __init__(self, _parent):
            self.timeout = SimpleNamespace(connect=lambda fn: None)
            self.started = None
            timers.append(self)

        def setSingleShot(self, _flag):
            pass

        def stop(self):
            self.started = None

        def start(self, ms):
            self.started = ms

    ns["QTimer"] = FakeTimer
    ns["utc_now_text"] = lambda: AFTER
    methods = [_class_method("expire_moved_locations_now"), _class_method("_schedule_move_expiry")]
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    window = SimpleNamespace(refresh_map_data_from_db=Mock())
    window._schedule_move_expiry = lambda upcoming: ns["_schedule_move_expiry"](window, upcoming)
    window.expire_moved_locations_now = lambda: ns["expire_moved_locations_now"](window)
    ns["expire_moved_locations_now"](window)
    window.refresh_map_data_from_db.assert_called_once()
    assert timers and timers[0].started is not None, "the timer is armed for the next (guild) move"

    soon = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    ns["_schedule_move_expiry"](window, soon)
    assert 290_000 <= timers[0].started <= 302_000, timers[0].started
    far = (datetime.now(timezone.utc) + timedelta(days=60)).strftime("%Y-%m-%d %H:%M:%S")
    ns["_schedule_move_expiry"](window, far)
    assert timers[0].started == 2_000_000_000, "long waits are capped and re-armed when they fire"
    ns["_schedule_move_expiry"](window, None)
    assert timers[0].started is None


def check_wiring() -> None:
    init = ast.unparse(_class_method("__init__"))
    assert init.index("expire_moved_locations_now") < init.index("_start_startup_update"), (
        "launch clears expired locations before the background fetch"
    )
    for method in ("_on_startup_update_finished", "update_data"):
        assert "expire_moved_locations_now" in ast.unparse(_class_method(method)), f"{method} must re-arm expiry"
    initialize = ast.unparse(next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "initialize_database"))
    assert "ensure_mover_learned_at" in initialize and "expire_moved_locations" in initialize


def main() -> None:
    check_expiry()
    check_learned_at_column()
    check_sightings_are_stamped()
    check_sync_keeps_newer_learned_locations()
    check_timer_and_refresh()
    check_wiring()
    print("move-expiry checks passed")


if __name__ == "__main__":
    main()
