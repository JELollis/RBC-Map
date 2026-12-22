"""Regression checks for clearing shop/guild locations at their move time (AUD-057)."""

from __future__ import annotations

from typing import Any
import ast
import logging
import sqlite3
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from entry_point import main_path, module_assignments
from location_name_helpers import (
    load_location_name_helpers,
    load_server_timestamp_helpers,
)

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))
MODULE_FUNCTIONS = {
    "utc_now_text",
    "ensure_mover_learned_at",
    "ensure_mover_schedule_triggers",
    "_mover_default_deadline_sql",
    "_mover_sighting_deadline_sql",
    "expire_moved_locations",
    "next_move_time",
    "ensure_building_revision_triggers",
}
MODULE_CONSTANTS = {
    "MOVER_TABLES",
    "MOVE_TIME_FORMAT",
    "MOVE_EXPIRY_RECHECK_MS",
    "BUILDING_CLASS_MAP",
    "MAP_DATA_LOCK",
}

MOVE = "2026-12-02 03:40:00"
BEFORE = "2026-12-02 03:00:00"
AFTER = "2026-12-02 04:00:00"


def _namespace(**extra) -> dict[str, Any]:
    # noinspection DuplicatedCode
    nodes: list[ast.stmt] = [
        n
        for n in TREE.body
        if isinstance(n, ast.FunctionDef) and n.name in MODULE_FUNCTIONS
    ]
    nodes.extend(module_assignments(TREE, MODULE_CONSTANTS))
    assert len(nodes) == len(MODULE_FUNCTIONS) + len(MODULE_CONSTANTS), (
        "move-time helpers missing"
    )
    namespace: dict[str, Any] = {
        "sqlite3": sqlite3,
        "datetime": datetime,
        "timezone": timezone,
        "logging": logging,
        "Lock": threading.Lock,
    }
    load_location_name_helpers(namespace)
    load_server_timestamp_helpers(namespace)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    namespace.update(
        extra
    )  # test overrides (e.g. a fixed clock) win over the real helpers
    return namespace


def _class_method(name: str) -> ast.FunctionDef:
    cls = next(
        n
            for n in TREE.body
            if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap"
    )
    # noinspection PyTypeChecker
    return next(
        n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name
    )


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        f"""
        CREATE TABLE shops (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE,
                            `Column` TEXT, Row TEXT, next_update TEXT,
                            last_scraped TEXT, learned_at TEXT);
        CREATE TABLE guilds (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE,
                             `Column` TEXT, Row TEXT, next_update TEXT,
                             last_scraped TEXT, learned_at TEXT);
        CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value TEXT);
        INSERT INTO shops (Name, `Column`, Row, next_update, learned_at) VALUES
            ('Feed Shop', 'Vexation', '16th', '{MOVE}', NULL),
            ('Seen Before Move', 'Umbrella', '27th', '{MOVE}', '{BEFORE}'),
            ('Seen After Move', 'Anguish', '71st', '{MOVE}', '{AFTER}'),
            ('Unknown Shop', 'NA', 'NA', '{MOVE}', NULL);
        INSERT INTO guilds (Name, `Column`, Row, next_update, learned_at) VALUES
            ('Thieves Guild 1', 'Vexation', '16th', '2026-12-06 00:00:00', NULL),
            ('Peacekeepers Mission 1', 'Emerald', '67th', '2026-11-01 00:00:00', NULL);
    """
    )
    return conn


def _locations(conn, table):
    return {
        name: (col, row)
        for name, col, row in conn.execute(f"SELECT Name, `Column`, Row FROM {table}")
    }


def check_expiry() -> None:
    """Clear only locations that have reached their move time."""
    ns = _namespace()
    conn = _db()
    assert not ns["expire_moved_locations"](conn, "2026-12-02 03:39:59"), (
        "nothing expires before the move time"
    )
    assert _locations(conn, "shops")["Feed Shop"] == ("Vexation", "16th")

    assert ns["expire_moved_locations"](conn, AFTER)
    shops = _locations(conn, "shops")
    assert shops["Feed Shop"] == ("NA", "NA"), (
        "feed locations from before the move are cleared"
    )
    assert shops["Seen Before Move"] == ("NA", "NA"), (
        "locations seen before the move are cleared"
    )
    assert shops["Seen After Move"] == ("Anguish", "71st"), (
        "locations seen after the move are kept"
    )
    guilds = _locations(conn, "guilds")
    assert guilds["Thieves Guild 1"] == ("Vexation", "16th"), (
        "guilds have their own, later move time"
    )
    assert guilds["Peacekeepers Mission 1"] == ("Emerald", "67th"), (
        "missions never move"
    )
    assert not ns["expire_moved_locations"](conn, AFTER), (
        "running again changes nothing"
    )

    assert ns["next_move_time"](conn, AFTER) == "2026-12-06 00:00:00", (
        "the guild move is next"
    )

    # A sync writing at the same moment: its rows carry the new move time and
    # must not be cleared by the old one (each row is judged on its own deadline).
    conn.execute(
        "UPDATE shops SET `Column` = 'Cobalt', Row = '28th', next_update = '2026-12-02 "
        "09:40:00', "
        "learned_at = NULL WHERE Name = 'Feed Shop'"
    )
    conn.execute(
        "UPDATE shops SET `Column` = 'Cobalt', Row = '29th' WHERE Name = 'Seen Before "
        "Move'"
    )
    ns["expire_moved_locations"](conn, AFTER)
    shops = _locations(conn, "shops")
    assert shops["Feed Shop"] == ("Cobalt", "28th"), (
        "a freshly synced row survives an expiry at the same time"
    )
    assert shops["Seen Before Move"] == ("NA", "NA"), "an old row is still cleared"

    # A row found only in game (no move time of its own) uses the table's.
    conn.execute(
        "INSERT INTO shops (Name, `Column`, Row, learned_at) VALUES ('Found In Game', "
        "'Ivy', '1st', ?)",
        (BEFORE,),
    )
    ns["expire_moved_locations"](conn, "2026-12-02 09:40:01")
    assert _locations(conn, "shops")["Found In Game"] == ("NA", "NA")
    assert ns["next_move_time"](conn, "2026-12-07 00:00:00") is None


def check_relearned_mover_expires_at_next_move() -> None:
    """Expire a rediscovered location at its next scheduled move."""
    ns: dict[str, Any] = _namespace(utc_now_text=lambda: AFTER)
    method = _class_method("_upsert_mover")
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    later = "2026-12-02 09:40:00"
    for table, name in (("shops", "Feed Shop"), ("guilds", "Thieves Guild 1")):
        with _db() as conn:
            ns["ensure_mover_schedule_triggers"](conn)
            conn.execute(
                f"UPDATE {table} SET next_update = ? WHERE Name = ?", (MOVE, name)
            )
            conn.execute(
                "INSERT INTO settings VALUES (?, ?)", (f"{table}_move_deadline", later)
            )
            ns["expire_moved_locations"](conn, MOVE)
            assert _locations(conn, table)[name] == ("NA", "NA")
            assert upsert(conn.cursor(), table, name, "Ivy", "1st") == "updated"
            ns["expire_moved_locations"](conn, "2026-12-02 09:39:59")
            assert _locations(conn, table)[name] == ("Ivy", "1st")
            ns["expire_moved_locations"](conn, later)
            assert _locations(conn, table)[name] == ("NA", "NA"), table
            assert conn.execute(
                "SELECT setting_value FROM settings WHERE setting_name = ?",
                (f"{table}_move_deadline",),
            ).fetchone() == (later,)


def check_learned_at_column() -> None:
    """Verify the schema records the observation time for learned locations."""
    ns = _namespace()
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE shops (Name TEXT, `Column` TEXT, Row TEXT, next_update TEXT)"
    )
    conn.execute(
        "CREATE TABLE guilds (Name TEXT, `Column` TEXT, Row TEXT, next_update TEXT)"
    )
    ns["ensure_mover_learned_at"](conn)
    ns["ensure_mover_learned_at"](conn)  # idempotent
    for table in ("shops", "guilds"):
        assert "learned_at" in {
            r[1] for r in conn.execute(f"PRAGMA table_info({table})")
        }


def check_sightings_are_stamped() -> None:
    """Record when each location was observed."""
    ns: dict[str, Any] = _namespace(utc_now_text=lambda: AFTER)
    exec(
        compile(
            ast.Module(body=[_class_method("_upsert_mover")], type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        ns,
    )
    upsert = ns["_upsert_mover"].__func__
    conn = _db()
    cur = conn.cursor()
    assert upsert(cur, "shops", "Feed Shop", "Vexation", "16th") is None, (
        "same spot: no move reported"
    )
    assert upsert(cur, "shops", "New Shop", "Anguish", "71st") == "inserted"
    stamped = dict(conn.execute("SELECT Name, learned_at FROM shops"))
    assert stamped["Feed Shop"] == AFTER, "confirming a location re-stamps it"
    assert stamped["New Shop"] == AFTER


def check_sync_keeps_newer_learned_locations() -> None:
    """Prevent an older snapshot from replacing a fresh local sighting."""
    ns: dict[str, Any] = _namespace(DB_PATH=None)

    class _FrozenDatetime(datetime):
        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # The sync expires rows against its own clock; this fixture is
            # built for 03:50, before the 03:40 move time is reached.
            # noinspection PyArgumentEqualDefault
            moment = datetime(2026, 12, 2, 3, 50, 0, tzinfo=timezone.utc)
            # noinspection PyTypeChecker
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    ns["datetime"] = _FrozenDatetime
    conn = _db()
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    exec(
        compile(
            ast.Module(
                body=[_class_method("update_database_with_json")], type_ignores=[]
            ),
            str(MAIN),
            "exec",
        ),
        ns,
    )
    # A learned shop the feed doesn't list yet, seen after the snapshot.
    conn.execute(
        "INSERT INTO shops (Name, `Column`, Row, learned_at) VALUES ('Only Learned', "
        "'Chagrin', '29th', ?)",
        (AFTER,),
    )
    conn.execute(
        "INSERT INTO shops (Name, `Column`, Row, learned_at) "
        "VALUES ('Same Second', 'Ivy', '1st', '2026-12-02 03:50:00')"
    )
    conn.commit()  # the app's sync always starts on a fresh connection
    snapshot = {
        "last_updated": "2026-12-02 03:50:00 UTC",
        "shops_next_update": "2026-12-02 09:40:00",
        "guilds_next_update": "2026-12-06 00:00:00",
        "shops": {
            "a": {"display": "Feed Shop", "column": "Cobalt", "row": "28th"},
            "b": {"display": "Seen Before Move", "column": "Cobalt", "row": "29th"},
            "c": {"display": "Seen After Move", "column": "Cobalt", "row": "30th"},
            # The tie disagrees with the local sighting, which must still win.
            "d": {"display": "Same Second", "column": "Cobalt", "row": "31st"},
        },
        "guilds": {},
    }
    window = SimpleNamespace(_move_expiry_refresh_owed=False, _map_data_generation=0)
    ns["update_database_with_json"](window, snapshot)
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is True, (
        "a committed sync owes a map reload at once, so a save before the reload "
        "refreshes first"
    )
    # noinspection PyProtectedMember
    assert window._map_data_generation == 2, (
        "the sync bumps the generation before and after its commit"
    )

    # A UI reload that reads the old rows while the sync commits must not settle
    # the debt anywhere between the sync's two generation bumps; otherwise a save
    # (Set Destination) that runs after the commit and before the second bump
    # would see no debt and use the old map. The sync holds MAP_DATA_LOCK across
    # the commit, so the reload's settle step waits until both bumps are done.
    exec(
        compile(
            ast.Module(body=[_class_method("_reload_owed_map")], type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        ns,
    )
    reload_read = threading.Event()
    racing = SimpleNamespace(_move_expiry_refresh_owed=False, _map_data_generation=0)

    # noinspection PyMissingOrEmptyDocstring
    def read_old_rows():
        reload_read.set()
        return True

    racing.refresh_map_data_from_db = Mock(side_effect=read_old_rows)
    racing._reload_owed_map = lambda: ns["_reload_owed_map"](racing)
    reloader: list[threading.Thread] = []

    # noinspection PyMissingOrEmptyDocstring
    class CommitRace:
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

        # noinspection PyMissingOrEmptyDocstring
        def commit(self):
            # The sync must already owe the reload here, or a save in this window
            # (which reloads only when owed, like expire_moved_locations_now) would
            # use the old map once the commit lands.
            # noinspection PyProtectedMember
            assert racing._move_expiry_refresh_owed is True, (
                "the reload is owed before the commit"
            )
            assert ns["MAP_DATA_LOCK"].locked(), (
                "the sync holds MAP_DATA_LOCK across its commit"
            )
            # noinspection PyProtectedMember
            thread = threading.Thread(target=racing._reload_owed_map)
            reloader.append(thread)
            thread.start()
            assert reload_read.wait(5), (
                "the racing reload reads the old rows during the commit"
            )
            # noinspection PyProtectedMember
            assert racing._move_expiry_refresh_owed is True, (
                "the racing reload cannot settle mid-commit"
            )
            self.inner.commit()

    ns["sqlite3"] = SimpleNamespace(
        connect=lambda _: CommitRace(conn), Error=sqlite3.Error
    )
    ns["update_database_with_json"](racing, snapshot)
    reloader[0].join(5)
    assert not reloader[0].is_alive(), (
        "the reload finishes once the sync releases the lock"
    )
    racing.refresh_map_data_from_db.assert_called_once()
    # noinspection PyProtectedMember
    assert racing._move_expiry_refresh_owed is True, (
        "a reload that read just before the commit leaves it owed"
    )
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    shops = _locations(conn, "shops")
    assert shops["Feed Shop"] == ("Cobalt", "28th"), (
        "the feed wins where nothing newer was seen"
    )
    assert shops["Seen Before Move"] == ("Cobalt", "29th"), (
        "a sighting older than the snapshot loses"
    )
    assert shops["Seen After Move"] == ("Anguish", "71st"), (
        "a sighting newer than the snapshot is kept"
    )
    assert shops["Only Learned"] == ("Chagrin", "29th"), (
        "a newer sighting the feed lacks is kept"
    )
    assert shops["Same Second"] == ("Ivy", "1st"), (
        "local sightings win second-precision ties"
    )
    (kept_next,) = (
        conn.execute(
            "SELECT next_update FROM shops WHERE Name = 'Only Learned'"
        ).fetchone()
    )
    assert kept_next == "2026-12-02 09:40:00", "kept rows expire at the new move time"


def check_sync_keeps_local_only_deadline() -> None:
    """Retain the deadline associated with a location missing from the feed."""

    # noinspection DuplicatedCode
    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return datetime.fromisoformat(BEFORE).replace(tzinfo=tz)

    ns: dict[str, Any] = _namespace(
        DB_PATH=None, datetime=FrozenDatetime, utc_now_text=lambda: BEFORE
    )
    methods = [
        _class_method("_upsert_mover"),
        _class_method("update_database_with_json"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    trusted = "2026-12-02 02:50:00 UTC"
    later_move = "2026-12-02 09:40:00"
    for timestamp, supplied, expected in (
            (None, None, MOVE),
            (trusted, None, MOVE),
            (None, later_move, MOVE),
            (trusted, later_move, later_move),
    ):
        conn = _db()
        try:
            # The feed row supplies the deadline that the local-only row
            # inherits. Use the real sighting path, which leaves next_update null.
            conn.execute("DELETE FROM shops WHERE Name <> 'Feed Shop'")
            assert (
                    upsert(
                        conn.cursor(),
                        "shops",
                        "New Shop",
                        "Ivy",
                        "1st"
                    ) == "inserted"
            )
            conn.commit()
            ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
            snapshot = {"shops": {"Feed Shop": {"column": "Cobalt", "row": "28th"}}}
            if timestamp is not None:
                snapshot["last_updated"] = timestamp
            if supplied is not None:
                snapshot["shops_next_update"] = supplied
            window = SimpleNamespace(
                _move_expiry_refresh_owed=False, _map_data_generation=0
            )
            ns["update_database_with_json"](window, snapshot)

            kept = conn.execute(
                "SELECT `Column`, Row, next_update FROM shops WHERE Name = 'New Shop'"
            ).fetchone()
            assert kept == ("Ivy", "1st", expected), (timestamp, supplied, kept)
            if supplied is None:
                assert (
                        upsert(
                            conn.cursor(),
                            "shops",
                            "Unrelated Shop",
                            "Anguish",
                            "71st"
                        )
                        == "inserted"
                )
            ns["expire_moved_locations"](conn, expected)
            assert _locations(conn, "shops")["New Shop"] == ("NA", "NA")
            if supplied is None:
                assert _locations(conn, "shops")["Unrelated Shop"] == (
                    "Anguish",
                    "71st",
                )
        finally:
            conn.close()


def check_passed_deadline_is_not_retained() -> None:
    """A sighting learned after its inherited move time must not keep that deadline.

    Expiry keeps a row whose ``learned_at`` is later than its own deadline, so
    restoring a deadline that has already passed would leave the sighting on the
    map for good: nothing later than that deadline could ever clear it.
    """
    sync_clock = "2026-12-02 09:00:00"
    later_move = "2026-12-02 09:40:00"

    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return datetime.fromisoformat(sync_clock).replace(tzinfo=tz)

    ns: dict[str, Any] = _namespace(
        DB_PATH=None, datetime=FrozenDatetime, utc_now_text=lambda: sync_clock
    )
    methods = [_class_method("update_database_with_json")]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    conn = _db()
    try:
        # The shop was found at 04:00, after the 03:40 move, so the only
        # deadline it could inherit has already passed when the sync runs.
        conn.execute("DELETE FROM shops WHERE Name <> 'Feed Shop'")
        conn.execute(
            "UPDATE shops SET next_update = ? WHERE Name = 'Feed Shop'", (MOVE,)
        )
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, learned_at) "
            "VALUES ('Late Shop', 'Ivy', '1st', NULL, ?)",
            (AFTER,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings VALUES ('shops_move_deadline', ?)", (MOVE,)
        )
        conn.commit()
        ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
        window = SimpleNamespace(
            _move_expiry_refresh_owed=False, _map_data_generation=0
        )
        ns["update_database_with_json"](
            window,
            {
                "shops": {"Feed Shop": {"column": "Vexation", "row": "16th"}},
                "shops_next_update": later_move,
                "last_updated": "not a timestamp",
            },
        )

        kept = conn.execute(
            "SELECT `Column`, Row, next_update FROM shops WHERE Name = 'Late Shop'"
        ).fetchone()
        assert kept == ("Ivy", "1st", later_move), kept
        assert ns["expire_moved_locations"](conn, "2026-12-02 09:41:00"), (
            "the 09:40 move expires rows"
        )
        assert _locations(conn, "shops")["Late Shop"] == ("NA", "NA"), (
            "a passed inherited deadline must not keep the sighting"
        )
    finally:
        conn.close()


def check_retained_deadline_does_not_become_the_default() -> None:
    """Keep a retained row deadline separate from the feed schedule."""

    # noinspection DuplicatedCode
    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return datetime.fromisoformat(BEFORE).replace(tzinfo=tz)

    ns: dict[str, Any] = _namespace(
        DB_PATH=None, datetime=FrozenDatetime, utc_now_text=lambda: BEFORE
    )
    methods = [
        _class_method("_upsert_mover"),
        _class_method("update_database_with_json"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    later_move = "2026-12-02 09:40:00"
    conn = _db()
    try:
        conn.execute("DELETE FROM shops")
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, learned_at) VALUES "
            "(?, ?, ?, ?, ?)",
            ("Retained Shop", "Ivy", "1st", later_move, BEFORE),
        )
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, learned_at) VALUES "
            "(?, ?, ?, ?, ?)",
            ("Re-observed Shop", "Ivy", "1st", later_move, BEFORE),
        )
        ns["ensure_mover_schedule_triggers"](conn)
        conn.commit()
        ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
        window = SimpleNamespace(
            _move_expiry_refresh_owed=False, _map_data_generation=0
        )
        ns["update_database_with_json"](
            window,
            {
                "shops": {"Feed Shop": {"column": "Cobalt", "row": "28th"}},
                "shops_next_update": MOVE,
            },
        )
        assert (
                upsert(
                    conn.cursor(),
                    "shops",
                    "New Shop",
                    "Anguish",
                    "71st"
                ) == "inserted"
        )
        ns["utc_now_text"] = lambda: "2026-12-02 03:20:00"
        assert upsert(conn.cursor(), "shops", "Re-observed Shop", "Ivy", "1st") is None
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'shops_move_deadline'"
        ).fetchone() == (MOVE,)
        assert ns["expire_moved_locations"](conn, MOVE)
        shops = _locations(conn, "shops")
        assert shops["New Shop"] == ("NA", "NA"), (
            "the feed deadline applies to new sightings"
        )
        assert shops["Re-observed Shop"] == ("NA", "NA"), (
            "a fresh sighting takes the feed deadline"
        )
        assert shops["Retained Shop"] == ("Ivy", "1st"), (
            "the retained deadline applies only to its own row"
        )
        assert ns["next_move_time"](conn, BEFORE) == MOVE, (
            "arm the timer for the earlier feed deadline"
        )
        assert ns["next_move_time"](conn, MOVE) == later_move, (
            "then arm the timer for the retained deadline"
        )
        assert ns["expire_moved_locations"](conn, later_move)
        assert _locations(conn, "shops")["Retained Shop"] == ("NA", "NA")
    finally:
        conn.close()


def check_reobserved_mover_keeps_known_deadline_without_feed_schedule() -> None:
    """Preserve the known move time when a sighting lacks schedule data."""

    # noinspection DuplicatedCode
    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return datetime.fromisoformat(BEFORE).replace(tzinfo=tz)

    ns: dict[str, Any] = _namespace(
        DB_PATH=None,
        datetime=FrozenDatetime,
        utc_now_text=lambda: "2026-12-02 03:20:00",
    )
    methods = [
        _class_method("_upsert_mover"),
        _class_method("update_database_with_json"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    for table, name in (("shops", "Feed Shop"), ("guilds", "Thieves Guild 1")):
        conn = _db()
        try:
            conn.execute(
                f"UPDATE {table} SET next_update = ?, learned_at = ? WHERE Name = ?",
                (MOVE, BEFORE, name),
            )
            ns["ensure_mover_schedule_triggers"](conn)
            conn.commit()
            ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
            window = SimpleNamespace(
                _move_expiry_refresh_owed=False, _map_data_generation=0
            )
            snapshot = {
                table: {name: {"column": "NA", "row": "NA"}},
                "last_updated": "invalid",
            }
            ns["update_database_with_json"](window, snapshot)
            assert conn.execute(
                f"SELECT next_update FROM {table} WHERE Name = ?", (name,)
            ).fetchone() == (MOVE,)
            assert conn.execute(
                "SELECT setting_value FROM settings WHERE setting_name = ?",
                (f"{table}_move_deadline",),
            ).fetchone() == ("",)
            upsert(conn.cursor(), table, name, "Ivy", "1st")
            assert conn.execute(
                f"SELECT next_update FROM {table} WHERE Name = ?", (name,)
            ).fetchone() == (MOVE,)
            assert conn.execute(
                "SELECT setting_value FROM settings WHERE setting_name = ?",
                (f"{table}_move_deadline",),
            ).fetchone() == ("",)
            ns["expire_moved_locations"](conn, MOVE)
            assert _locations(conn, table)[name] == ("NA", "NA"), table
        finally:
            conn.close()


def check_na_schedule_preserves_known_deadline() -> None:
    """Treat an unavailable feed time as missing data."""

    # noinspection DuplicatedCode
    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return datetime.fromisoformat(BEFORE).replace(tzinfo=tz)

    ns: dict[str, Any] = _namespace(
        DB_PATH=None,
        datetime=FrozenDatetime,
        utc_now_text=lambda: "2026-12-02 03:20:00",
    )
    methods = [
        _class_method("_upsert_mover"),
        _class_method("update_database_with_json"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    for table, name in (("shops", "Feed Shop"), ("guilds", "Thieves Guild 1")):
        for timestamp in ("invalid", BEFORE + " UTC"):
            conn = _db()
            try:
                conn.execute(
                    f"UPDATE {table} SET next_update = "
                    "?, learned_at = ? WHERE Name = ?",
                    (MOVE, BEFORE, name),
                )
                ns["ensure_mover_schedule_triggers"](conn)
                conn.commit()
                ns["sqlite3"] = SimpleNamespace(
                    connect=lambda _: conn, Error=sqlite3.Error
                )
                window = SimpleNamespace(
                    _move_expiry_refresh_owed=False, _map_data_generation=0
                )
                ns["update_database_with_json"](
                    window,
                    {
                        table: {name: {"column": "NA", "row": "NA"}},
                        f"{table}_next_update": "NA",
                        "last_updated": timestamp,
                    },
                )
                assert conn.execute(
                    f"SELECT next_update FROM {table} WHERE Name = ?", (name,)
                ).fetchone() == (MOVE,)
                assert conn.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = ?",
                    (f"{table}_move_deadline",),
                ).fetchone() == ("",)
                upsert(conn.cursor(), table, name, "Ivy", "1st")
                ns["expire_moved_locations"](conn, MOVE)
                assert _locations(conn, table)[name] == ("NA", "NA"), (table, timestamp)
            finally:
                conn.close()

        # A marker persisted by an earlier version must also preserve the deadline.
        conn = _db()
        try:
            ns["ensure_mover_schedule_triggers"](conn)
            conn.execute(
                f"UPDATE {table} SET next_update = ?, learned_at = ? WHERE Name = ?",
                (MOVE, BEFORE, name),
            )
            conn.execute(
                "INSERT INTO settings VALUES (?, 'NA')", (f"{table}_move_deadline",)
            )
            upsert(conn.cursor(), table, name, "Ivy", "1st")
            ns["expire_moved_locations"](conn, MOVE)
            assert _locations(conn, table)[name] == ("NA", "NA"), table
        finally:
            conn.close()

        # An old row carrying NA uses a valid feed schedule for expiry.
        conn = _db()
        try:
            conn.execute(
                f"UPDATE {table} SET next_update = 'NA', learned_at = ? WHERE Name = ?",
                (BEFORE, name),
            )
            conn.execute(
                "INSERT INTO settings VALUES (?, ?)", (f"{table}_move_deadline", MOVE)
            )
            ns["expire_moved_locations"](conn, MOVE)
            assert _locations(conn, table)[name] == ("NA", "NA"), table
        finally:
            conn.close()

    # Markers are not scheduled moves and cannot arm a timer.
    conn = _db()
    try:
        conn.execute("UPDATE shops SET next_update = 'NA'")
        conn.execute("UPDATE guilds SET next_update = 'NA'")
        conn.executemany(
            "INSERT INTO settings VALUES (?, 'NA')",
            [("shops_move_deadline",), ("guilds_move_deadline",)],
        )
        assert ns["next_move_time"](conn, BEFORE) is None
    finally:
        conn.close()


def check_legacy_writer_invalidates_default() -> None:
    """Discard the previous default deadline after a legacy update."""

    # noinspection DuplicatedCode
    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return datetime.fromisoformat(BEFORE).replace(tzinfo=tz)

    ns: dict[str, Any] = _namespace(
        DB_PATH=None, datetime=FrozenDatetime, utc_now_text=lambda: BEFORE
    )
    methods = [
        _class_method("_upsert_mover"),
        _class_method("update_database_with_json"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    upsert = ns["_upsert_mover"].__func__
    later = "2026-12-02 09:40:00"
    for table in ("shops", "guilds"):
        for old_default, legacy_deadline in (
                (MOVE, later),
                (later, MOVE),
                (MOVE, None),
        ):
            conn = _db()
            try:
                conn.execute(
                    "UPDATE guilds SET next_update = NULL WHERE Name LIKE 'Peacekeepers"
                    " Mission%'"
                )
                ns["ensure_mover_schedule_triggers"](conn)
                ns["ensure_mover_schedule_triggers"](conn)  # reopening is safe
                conn.commit()
                ns["sqlite3"] = SimpleNamespace(
                    connect=lambda _: conn, Error=sqlite3.Error
                )
                window = SimpleNamespace(
                    _move_expiry_refresh_owed=False, _map_data_generation=0
                )
                ns["update_database_with_json"](
                    window,
                    {
                        table: {"Feed Place": {"column": "Cobalt", "row": "28th"}},
                        f"{table}_next_update": old_default,
                    },
                )
                assert conn.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = ?",
                    (f"{table}_move_deadline",),
                ).fetchone() == (old_default,)
                # A legacy refresh resets all non-mission rows, then inserts feed rows.
                where = (
                    " WHERE Name NOT LIKE 'Peacekeepers Mission%'"
                    if table == "guilds"
                    else ""
                )
                conn.execute(
                    f"UPDATE {table} SET `Column` = 'NA', Row = 'NA', next_update = ?, "
                    f"last_scraped = ?{where}",
                    (legacy_deadline, BEFORE),
                )
                assert (
                        conn.execute(
                            "SELECT setting_value FROM settings WHERE setting_name = ?",
                            (f"{table}_move_deadline",),
                        ).fetchone()
                        is None
                )
                # Also cover a legacy insert when there were no rows to reset.
                conn.execute(
                    "INSERT INTO settings VALUES (?, ?)",
                    (f"{table}_move_deadline", old_default),
                )
                conn.execute(
                    f"INSERT OR REPLACE INTO {table} (Name, "
                    "`Column`, Row, next_update, last_scraped) "
                    "VALUES ('Feed Place', 'Cobalt', '28th', ?, ?)",
                    (legacy_deadline, BEFORE),
                )
                assert (
                        conn.execute(
                            "SELECT setting_value FROM settings WHERE setting_name = ?",
                            (f"{table}_move_deadline",),
                        ).fetchone()
                        is None
                )
                upsert(conn.cursor(), table, "Local Place", "Ivy", "1st")
                ns["expire_moved_locations"](conn, MOVE)
                expected = ("NA", "NA") if legacy_deadline == MOVE else ("Ivy", "1st")
                assert _locations(conn, table)["Local Place"] == expected, (
                    table,
                    legacy_deadline,
                )
                if legacy_deadline == later:
                    ns["expire_moved_locations"](conn, later)
                    assert _locations(conn, table)["Local Place"] == ("NA", "NA")
            finally:
                conn.close()


def check_countdown_uses_feed_schedule() -> None:
    """Derive the visible countdown from the published move schedule."""
    ns: dict[str, Any] = _namespace(DB_PATH=None)
    methods = []
    for class_name, method_name in (
            ("SetDestinationDialog", "load_next_move_times"),
            ("ShoppingListTool", "load_shop_move_time"),
            ("PowersDialog", "_load_guild_move_time"),
    ):
        cls = next(
            n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == class_name
        )
        methods.append(
            next(
                n
                    for n in cls.body
                    if isinstance(n, ast.FunctionDef) and n.name == method_name
            )
        )
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    conn = _db()
    conn.execute("UPDATE guilds SET next_update = ?", (MOVE,))
    later = "2026-12-02 09:40:00"
    conn.executemany(
        "INSERT INTO settings VALUES (?, ?)",
        [("shops_move_deadline", later), ("guilds_move_deadline", later)],
    )
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    dialog = SimpleNamespace(
        db_path=None, next_shop_update=None, next_guild_update=None
    )

    # noinspection PyMissingOrEmptyDocstring
    def check(expected):
        ns["load_next_move_times"](dialog)
        assert dialog.next_shop_update == dialog.next_guild_update == expected
        ns["load_shop_move_time"](dialog)
        ns["_load_guild_move_time"](dialog)
        assert dialog.next_shop_update == dialog.next_guild_update == expected

    check(datetime.strptime(later, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc))
    conn.execute("UPDATE settings SET setting_value = ''")
    check(None)  # no schedule; stale row deadlines are not the feed schedule
    conn.execute("DELETE FROM settings")
    check(datetime.strptime(MOVE, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc))
    conn.close()


def check_timer_and_refresh() -> None:
    """Check the expiry timer and recovery after a failed map reload."""
    ns: dict[str, Any] = _namespace(DB_PATH=None)
    conn = _db()
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    timers = []

    # noinspection PyMissingOrEmptyDocstring
    class FakeTimer:
        def __init__(self, _parent):
            self.callbacks = []
            self.timeout = SimpleNamespace(connect=self.callbacks.append)
            self.started = None
            timers.append(self)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def setSingleShot(self, _flag):
            pass

        # noinspection PyMissingOrEmptyDocstring
        def stop(self):
            self.started = None

        # noinspection PyMissingOrEmptyDocstring
        def start(self, ms):
            self.started = ms

    ns["QTimer"] = FakeTimer
    ns["utc_now_text"] = lambda: AFTER
    methods = [
        _class_method("expire_moved_locations_now"),
        _class_method("_schedule_move_expiry"),
        _class_method("_reload_owed_map"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    window = SimpleNamespace(refresh_map_data_from_db=Mock())
    window._reload_owed_map = lambda: ns["_reload_owed_map"](window)
    window._schedule_move_expiry = lambda *a, **k: ns["_schedule_move_expiry"](
        window, *a, **k
    )
    window.expire_moved_locations_now = lambda: ns["expire_moved_locations_now"](window)
    ns["expire_moved_locations_now"](window)
    window.refresh_map_data_from_db.assert_called_once()
    assert timers and timers[0].started is not None, (
        "the timer is armed for the next (guild) move"
    )

    # One fixed instant drives both the scheduler's clock and the deadlines,
    # so a slow runner can't shift the expected delay.
    # noinspection PyArgumentEqualDefault
    fixed_now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)

    # noinspection PyMissingOrEmptyDocstring
    class FixedClock(datetime):
        @classmethod
        # noinspection PyMissingOrEmptyDocstring
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return fixed_now if tz is not None else fixed_now.replace(tzinfo=None)

    ns["datetime"] = FixedClock
    soon = (fixed_now + timedelta(seconds=20)).strftime("%Y-%m-%d %H:%M:%S")
    ns["_schedule_move_expiry"](window, soon)
    assert timers[0].started == 21_000, timers[0].started  # 20 s to the move, plus 1 s
    later = (fixed_now + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M:%S")
    ns["_schedule_move_expiry"](window, later)
    assert timers[0].started == 60_000, (
        "waits re-check the wall clock every minute (sleep-safe)"
    )
    ns["datetime"] = datetime
    ns["_schedule_move_expiry"](window, None)
    assert timers[0].started is None

    # A database error (e.g. a long lock) re-arms a retry instead of stopping.
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.OperationalError("locked")),
        Error=sqlite3.Error,
    )
    ns["expire_moved_locations_now"](window)
    assert timers[0].started == 60_000, "a failed expiry check retries in a minute"

    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is True, (
        "after a DB error the clear may have committed"
    )

    # The real map reload swallows database errors; it must report the failure
    # so the reload stays owed and is retried, even if nothing new is cleared.
    conn2 = _db()
    # No future move remains after this pass, so only the reload retry can
    # arm the timer; a missing retry would leave the map stale for good.
    conn2.execute("UPDATE guilds SET next_update = '2026-11-01 00:00:00'")
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn2, Error=sqlite3.Error)
    window._move_expiry_refresh_owed = False
    reads = Mock(
        side_effect=[sqlite3.OperationalError("database is locked"), (None,) * 14]
    )
    refresh_ns: dict[str, Any] = dict(ns, load_data=reads)
    exec(
        compile(
            ast.Module(
                body=[_class_method("refresh_map_data_from_db")], type_ignores=[]
            ),
            str(MAIN),
            "exec",
        ),
        refresh_ns,
    )
    window.apply_minimap_colors_from_css = Mock()
    window.update_minimap = Mock()
    window.character_x = window.character_y = None
    window.refresh_map_data_from_db = lambda: refresh_ns["refresh_map_data_from_db"](
        window
    )
    ns["expire_moved_locations_now"](window)  # clears; the real reload hits a locked DB
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is True, "a failed reload stays owed"
    assert timers[0].started == 60_000, (
        "with no move left, the failed reload arms the retry interval"
    )
    timers[0].started = None
    for fire in timers[
        0
    ].callbacks:  # the timer fires: nothing new to clear; the owed reload runs
        fire()
    assert reads.call_count == 2, "the owed reload is retried"
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is False, (
        "only a successful reload clears the debt"
    )

    # A sync that commits while the reload reads (startup worker) may leave the
    # reload holding old rows: it must stay owed, and the next pass reloads.
    # noinspection PyMissingOrEmptyDocstring
    def reload_overlapping_sync():
        window._move_expiry_refresh_owed = True  # the sync marks before committing
        window._map_data_generation = getattr(window, "_map_data_generation", 0) + 1
        # noinspection PyProtectedMember
        window._map_data_generation += 1  # ... and commits after this read
        return True

    window.refresh_map_data_from_db = reload_overlapping_sync
    window._move_expiry_refresh_owed = True
    ns["expire_moved_locations_now"](window)
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is True, (
        "a reload that overlapped a sync commit stays owed"
    )
    window.refresh_map_data_from_db = Mock(return_value=True)
    ns["expire_moved_locations_now"](window)
    window.refresh_map_data_from_db.assert_called_once()
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is False, (
        "the next reload after the sync settles it"
    )

    # A retry waits less than a minute when a move is due sooner.
    soon = (datetime.now(timezone.utc) + timedelta(seconds=20)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    ns["_schedule_move_expiry"](window, soon, retry=True)
    assert timers[0].started <= 22_000, timers[0].started


def check_first_pass_with_nothing_to_clear() -> None:
    """The normal launch: initialize_database already cleared old spots, so the
    window's first expiry pass clears nothing. It must not need any state that
    only a clear or an error would have set."""
    ns: dict[str, Any] = _namespace(DB_PATH=None)
    conn = _db()
    ns["expire_moved_locations"](conn, AFTER)  # as initialize_database does at startup
    ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    ns["utc_now_text"] = lambda: AFTER
    started = []
    ns["QTimer"] = lambda _parent: SimpleNamespace(
        timeout=SimpleNamespace(connect=lambda fn: None),
        setSingleShot=lambda flag: None,
        stop=lambda: None,
        start=started.append,
    )
    methods = [
        _class_method("expire_moved_locations_now"),
        _class_method("_schedule_move_expiry"),
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)

    # noinspection PyMissingOrEmptyDocstring
    class FreshWindow:  # no expiry attributes set yet
        refresh_map_data_from_db = Mock()

    window = FreshWindow()
    # noinspection PyUnresolvedReferences
    window._schedule_move_expiry = lambda *a, **k: ns["_schedule_move_expiry"](
        window, *a, **k
    )
    # noinspection PyUnresolvedReferences
    window.expire_moved_locations_now = lambda: ns["expire_moved_locations_now"](window)
    ns["expire_moved_locations_now"](window)  # must not raise
    window.refresh_map_data_from_db.assert_not_called()
    assert started, "the timer is still armed for the next move"

    init = ast.unparse(_class_method("__init__"))
    assert init.index("self._move_expiry_refresh_owed = False") < init.index(
        "expire_moved_locations_now"
    ), "the constructor sets the flag before the first expiry pass"


def check_sync_takes_write_lock() -> None:
    """Ensure a competing sighting waits until synchronization commits."""
    sync = ast.unparse(_class_method("update_database_with_json"))
    lock = sync.index("BEGIN IMMEDIATE")
    assert lock < sync.index("learned_at >= ?"), (
        "the write lock is taken before sightings are read"
    )
    assert lock < sync.index("SET `Column` = 'NA'"), "and before the reset"


def check_sync_preserves_concurrent_sighting() -> None:
    """Run the sync and an in-game sighting on two real connections at once.

    The sync is paused just after it takes its write lock. A second connection
    then saves a sighting, which must wait for the sync and land afterward,
    so it is neither read too early nor wiped by the reset.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db_path = str(Path(tmp) / "race.db")
        setup = sqlite3.connect(db_path)
        setup.executescript(
            f"""
            CREATE TABLE shops (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE,
                                `Column` TEXT, Row TEXT, next_update TEXT,
                                last_scraped TEXT, learned_at TEXT);
            CREATE TABLE guilds (ID INTEGER PRIMARY KEY, Name TEXT UNIQUE,
                                 `Column` TEXT, Row TEXT, next_update TEXT,
                                 last_scraped TEXT, learned_at TEXT);
            CREATE TABLE settings (setting_name TEXT PRIMARY KEY,
                                   setting_value TEXT);
            INSERT INTO shops (Name, `Column`, Row, next_update) VALUES
                ('Raced Shop', 'Vexation', '16th', '{MOVE}');
        """
        )
        setup.commit()
        setup.close()

        locked, proceed = threading.Event(), threading.Event()

        # noinspection PyMissingOrEmptyDocstring
        class PausingCursor:
            def __init__(self, cursor):
                self._cursor = cursor

            # noinspection PyMissingOrEmptyDocstring
            def execute(self, sql, *args):
                self._cursor.execute(sql, *args)
                if sql.strip() == "BEGIN IMMEDIATE":
                    locked.set()
                    assert proceed.wait(10), "test timed out"
                return self

            def __getattr__(self, name):
                return getattr(self._cursor, name)

        # noinspection PyMissingOrEmptyDocstring
        class PausingConnection:
            def __init__(self, conn):
                self._conn = conn

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                result = self._conn.__exit__(*exc)
                self._conn.close()
                return result

            # noinspection PyMissingOrEmptyDocstring
            def cursor(self):
                return PausingCursor(self._conn.cursor())

            def __getattr__(self, name):
                return getattr(self._conn, name)

        ns = _namespace(DB_PATH=db_path)
        ns["sqlite3"] = SimpleNamespace(
            connect=lambda path: PausingConnection(sqlite3.connect(path)),
            Error=sqlite3.Error,
        )
        exec(
            compile(
                ast.Module(
                    body=[_class_method("update_database_with_json")], type_ignores=[]
                ),
                str(MAIN),
                "exec",
            ),
            ns,
        )
        snapshot = {
            "last_updated": "2026-12-02 03:50:00 UTC",
            "shops_next_update": "2026-12-02 09:40:00",
            "guilds_next_update": "2026-12-06 00:00:00",
            "shops": {
                "a": {"display": "Raced Shop", "column": "Cobalt", "row": "28th"}
            },
            "guilds": {},
        }
        errors = []

        # noinspection PyMissingOrEmptyDocstring
        def run_sync():
            try:
                ns["update_database_with_json"](SimpleNamespace(), snapshot)
            except Exception as exc:  # surfaced by the assertions below
                errors.append(exc)

        # noinspection PyMissingOrEmptyDocstring
        def save_sighting():  # what _upsert_mover does from the UI thread
            try:
                with sqlite3.connect(db_path, timeout=10) as conn:
                    conn.execute(
                        "UPDATE shops SET `Column` = 'Anguish', Row = '71st', "
                        "learned_at = ? WHERE Name = 'Raced Shop'",
                        (AFTER,),
                    )
            except Exception as exc:
                errors.append(exc)

        sync = threading.Thread(target=run_sync)
        sync.start()
        assert locked.wait(10), (
            "the sync must take its write lock before reading sightings"
        )
        # Observe the contention directly: with no busy timeout, the sighting's
        # write is refused while the sync holds its write lock.
        probe = sqlite3.connect(db_path, timeout=0)
        try:
            probe.execute(
                "UPDATE shops SET `Column` = 'Anguish', Row = '71st', learned_at = ? "
                "WHERE Name = 'Raced Shop'",
                (AFTER,),
            )
        except sqlite3.OperationalError as e:
            busy = e
        else:
            busy = None
        finally:
            probe.rollback()
            probe.close()
        assert busy is not None and "locked" in str(busy), (
            "a sighting hits SQLITE_BUSY while the sync holds the lock"
        )
        proceed.set()
        sync.join(10)
        assert not sync.is_alive() and not errors, errors
        save_sighting()  # the retry after the sync lands
        assert not errors, errors

        check = sqlite3.connect(db_path)
        ((col, row),) = (
            check.execute(
                "SELECT `Column`, Row FROM shops WHERE Name = 'Raced Shop'"
            ).fetchall()
        )
        check.close()
        assert (col, row) == ("Anguish", "71st"), (
            "the concurrent sighting lands after the sync and survives"
        )


class _Button:
    def __init__(self, **props):
        self.props, self.enabled = dict(props), True

    # noinspection PyMissingOrEmptyDocstring
    def property(self, name):
        return self.props.get(name)

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setProperty(self, name, value):
        self.props[name] = value

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def isEnabled(self):
        return self.enabled

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setEnabled(self, flag):
        self.enabled = flag


def check_power_reference_uses_current_location() -> None:
    """Choose the current guild position when navigating from a power."""
    cls = next(
        n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "PowersDialog"
    )
    methods = [
        n
        for n in cls.body
        if isinstance(n, ast.FunctionDef)
           and n.name in {"set_destination", "_configure_destination_button"}
    ]
    ns: dict[str, Any] = {
        "QMessageBox": Mock(),
        "sqlite3": sqlite3,
        "logging": logging,
        "MAP_DATA_LOCK": threading.Lock(),
    }
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)

    # noinspection PyMissingOrEmptyDocstring
    def dialog(guilds):
        parent = SimpleNamespace(
            guilds_coordinates=guilds,
            selected_character={"id": 1},
            set_map_destination=Mock(),
            expire_moved_locations_now=Mock(),
        )
        d = SimpleNamespace(
            parent=parent,
            set_destination_button=_Button(guild="Thieves Guild 1", Column=111, Row=51),
        )
        d._configure_destination_button = lambda guild, col, row: ns[
            "_configure_destination_button"
        ](d, guild, col, row)
        return d

    moved = dialog({"Thieves Guild 1": (120, 60)})
    ns["set_destination"](moved)
    (
        moved.parent.set_map_destination.assert_called_once_with(
            1, (120, 60), expected_map_generation=0
        ),
        "saves the guild's current spot",
    )
    # Every guild save applies any passed move first, even with no reload owed
    # (the timer may not have fired yet, e.g. right after resume).
    moved.parent.expire_moved_locations_now.assert_called_once_with()

    # Expiry must run before the save decision: if it clears the guild (its move
    # time passed before the timer fired), the old square is not saved.
    ns["QMessageBox"].reset_mock()
    lapsed = dialog({"Thieves Guild 1": (111, 51)})
    lapsed.parent.expire_moved_locations_now.side_effect = lambda: (
        lapsed.parent.guilds_coordinates.clear()
    )
    ns["set_destination"](lapsed)
    lapsed.parent.set_map_destination.assert_not_called()
    assert ns["QMessageBox"].warning.called, (
        "a guild cleared by the save-time expiry is not saved"
    )

    ns["QMessageBox"].reset_mock()
    expired = dialog({})
    ns["set_destination"](expired)
    expired.parent.set_map_destination.assert_not_called()
    assert ns["QMessageBox"].warning.called, "an expired guild location is not saved"

    unchanged = dialog({"Thieves Guild 1": (111, 51)})
    ns["set_destination"](unchanged)
    unchanged.parent.set_map_destination.assert_called_once_with(
        1, (111, 51), expected_map_generation=0
    )

    pending = dialog({"Thieves Guild 1": (111, 51)})
    pending.parent._move_expiry_refresh_owed = True
    pending.parent.expire_moved_locations_now = Mock()
    ns["set_destination"](pending)
    pending.parent.expire_moved_locations_now.assert_called_once()
    pending.parent.set_map_destination.assert_not_called()

    # noinspection PyMissingOrEmptyDocstring
    def refresh_successfully():
        pending.parent._move_expiry_refresh_owed = False
        pending.parent.guilds_coordinates = {"Thieves Guild 1": (120, 60)}

    pending.parent.expire_moved_locations_now.side_effect = refresh_successfully
    ns["set_destination"](pending)
    pending.parent.set_map_destination.assert_called_once_with(
        1, (120, 60), expected_map_generation=0
    )

    expired_after_retry = dialog({"Thieves Guild 1": (111, 51)})
    expired_after_retry.parent._move_expiry_refresh_owed = True

    # noinspection PyMissingOrEmptyDocstring
    def refresh_expired():
        expired_after_retry.parent._move_expiry_refresh_owed = False
        expired_after_retry.parent.guilds_coordinates = {}

    expired_after_retry.parent.expire_moved_locations_now = refresh_expired
    ns["set_destination"](expired_after_retry)
    expired_after_retry.parent.set_map_destination.assert_not_called()


# noinspection PyMissingOrEmptyDocstring
def check_wiring() -> None:
    expire_now = ast.unparse(_class_method("expire_moved_locations_now"))
    assert expire_now.index("BEGIN IMMEDIATE") < expire_now.index("utc_now_text()"), (
        "the expiry clock is read after the write lock, so a long lock wait across a "
        "move counts"
    )
    init = ast.unparse(_class_method("__init__"))
    assert init.index("expire_moved_locations_now") < init.index(
        "_start_startup_update"
    ), "launch clears expired locations before the background fetch"
    for method in ("_on_startup_update_finished", "update_data"):
        source = ast.unparse(_class_method(method))
        assert "expire_moved_locations_now" in source, f"{method} must re-arm expiry"
        # The reload owed by the sync stays owed unless it is current, so the next save
        # or pass retries it.
        assert "self._reload_owed_map()" in source, (
            f"{method} must settle the post-sync reload via _reload_owed_map"
        )
    sync = ast.unparse(_class_method("update_database_with_json"))
    settle = ast.unparse(_class_method("_reload_owed_map"))
    assert "with MAP_DATA_LOCK:" in settle, (
        "the generation compare and the flag update are one locked step"
    )
    commit = sync.index("conn.commit()")
    assert sync.index("self._move_expiry_refresh_owed = True") < commit, (
        "the reload is owed before the sync commits, so no save can see new data with "
        "an old map"
    )
    after = sync[commit:]
    assert (
            "self._map_data_generation += 1" in after
            and "self._move_expiry_refresh_owed = True" in after
    ), "the sync bumps the generation and re-marks the reload after committing"
    # A failing dropdown refresh must not skip the reload or the expiry re-arm.
    ns: dict[str, Any] = {"logging": Mock()}
    exec(
        compile(
            ast.Module(
                body=[_class_method("_on_startup_update_finished")], type_ignores=[]
            ),
            str(MAIN),
            "exec",
        ),
        ns,
    )
    window = SimpleNamespace(
        refresh_all_dropdowns=Mock(side_effect=RuntimeError("combo gone")),
        _reload_owed_map=Mock(),
        expire_moved_locations_now=Mock(),
        _set_status=Mock(),
    )
    ns["_on_startup_update_finished"](window, True, "done")
    # noinspection PyProtectedMember
    window._reload_owed_map.assert_called_once()
    window.expire_moved_locations_now.assert_called_once()
    # A refused locations update can still commit independent community buildings.
    # noinspection PyProtectedMember
    window._reload_owed_map.reset_mock()
    ns["_on_startup_update_finished"](window, False, "kept newer locations")
    # noinspection PyProtectedMember
    window._reload_owed_map.assert_called_once()
    # noinspection PyProtectedMember
    assert "kept newer locations" in window._set_status.call_args.args[0]
    initialize = ast.unparse(
        next(
            n
                for n in TREE.body
                if isinstance(n, ast.FunctionDef) and n.name == "initialize_database"
        )
    )
    assert (
            "ensure_mover_learned_at" in initialize
            and "expire_moved_locations" in initialize
    )


def check_discovery_reload_debt() -> None:
    """A failed reload after a committed discovery stays owed and arms a retry."""
    ns: dict[str, Any] = _namespace()
    exec(
        compile(
            ast.Module(body=[_class_method("_owe_map_reload")], type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        ns,
    )
    window = SimpleNamespace(
        _move_expiry_refresh_owed=False, _schedule_move_expiry=Mock()
    )
    ns["_owe_map_reload"](window)
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is True, (
        "the reload is owed until one succeeds"
    )
    # noinspection PyProtectedMember
    window._schedule_move_expiry.assert_called_once_with(None, retry=True)

    # A running timer (due within a minute) is left alone: restarting it as a
    # one-minute retry would push back a move expiry that is due sooner.
    timer = Mock(isActive=Mock(return_value=True))
    window = SimpleNamespace(
        _move_expiry_refresh_owed=False,
        _schedule_move_expiry=Mock(),
        _move_expiry_timer=timer,
    )
    ns["_owe_map_reload"](window)
    # noinspection PyProtectedMember
    assert window._move_expiry_refresh_owed is True
    # noinspection PyProtectedMember
    window._schedule_move_expiry.assert_not_called()


def main() -> None:
    """Run the move expiry regression checks."""
    check_expiry()
    check_learned_at_column()
    check_sightings_are_stamped()
    check_relearned_mover_expires_at_next_move()
    check_sync_keeps_newer_learned_locations()
    check_sync_keeps_local_only_deadline()
    check_passed_deadline_is_not_retained()
    check_retained_deadline_does_not_become_the_default()
    check_reobserved_mover_keeps_known_deadline_without_feed_schedule()
    check_na_schedule_preserves_known_deadline()
    check_legacy_writer_invalidates_default()
    check_countdown_uses_feed_schedule()
    check_timer_and_refresh()
    check_first_pass_with_nothing_to_clear()
    check_sync_takes_write_lock()
    check_sync_preserves_concurrent_sighting()
    check_power_reference_uses_current_location()
    check_wiring()
    check_discovery_reload_debt()
    print("move-expiry checks passed")


if __name__ == "__main__":
    main()
