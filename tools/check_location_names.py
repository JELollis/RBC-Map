"""Regression checks: locations are stored under their real names (AUD-059).

Each data source spells some locations its own way; every one resolves to the
real name, spelling duplicates are merged at startup, the map reads names with
the page's own spacing, and dropdowns sort alphabetically (streets excepted).
"""

from __future__ import annotations

from typing import Any
import ast
import logging
import re
import sqlite3
from types import MethodType, SimpleNamespace

from bs4 import BeautifulSoup

from entry_point import main_path
from location_name_helpers import (
    load_location_name_helpers,
    load_server_timestamp_helpers,
)

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))


def _module_nodes(*names: str) -> list[ast.stmt]:
    nodes = []
    for node in TREE.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            nodes.append(node)
        elif isinstance(node, ast.Assign):
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in names:
                nodes.append(node)
    return nodes


def _class_method(cls_name: str, name: str) -> ast.FunctionDef:
    cls = next(
        n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == cls_name
    )
    # noinspection PyTypeChecker
    return next(
        n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name
    )


def _namespace() -> dict[str, Any]:
    ns: dict[str, Any] = load_location_name_helpers({
        "logging": logging,
        "BeautifulSoup": BeautifulSoup
    })
    nodes = _module_nodes(
        "CITY_LIMIT_ALIASES",
        "canonical_street_label",
        "street_aliases",
        "BUILDING_CLASS_MAP",
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), ns)
    ns["utc_now_text"] = lambda: "2026-12-02 12:00:00"
    return ns


def check_real_names(ns: dict) -> None:
    """Verify canonical spellings against known game locations."""
    real = ns["real_location_name"]
    cases = [
        ("shops", "Scrolls ‘n’ Stuff", "Scrolls 'n' Stuff"),  # Discord / the game
        ("shop", "Scrolls n Stuff", "Scrolls 'n' Stuff"),  # old seed
        ("shop", "Hermans Scrolls", "Herman's Scrolls"),
        ("shop", "Ace Porn", "Ace Pawn"),  # AViewInTheDark
        ("shop", "Checkers Porn Shop", "Checkers Pawn Shop"),
        ("shop", "Spinners Porn", "Spinners Pawn"),
        (
            "shop",
            "Brand New Shop",
            "Brand New Shop",
        ),  # unknown names keep their spelling
        ("guilds", "thieves guild 2", "Thieves Guild 2"),
        ("guild", "Peacekeepers Mission 1", "Peacekeepers Mission 1"),
        ("pub", "Bakers Tavern", "Baker's Tavern"),
        ("taverns", "The Ferrymans Arms", "The Ferryman's Arms"),
        (
            "pub",
            "Fishermans Tavern",
            "Fishermans Tavern",
        ),  # the game spells it this way
        ("lair", "D 'dary Manor", "D'dary Manor"),
        (
            "userbuildings",
            "Deaths embrace's Shadow Keep",
            "deaths embrace's Shadow Keep",
        ),
        ("shop", "", ""),
    ]
    for kind, given, expected in cases:
        assert real(kind, given) == expected, (kind, given, real(kind, given), expected)
    assert real("lair", "Bakers Tavern") == "Bakers Tavern", (
        "one kind's names never rename another's"
    )
    for kind, names in ns["LOCATION_REAL_NAMES"].items():
        for name in names:
            assert real(kind, name) == name and ns["is_listed_real_name"](kind, name), (
                kind,
                name,
            )
    assert not ns["is_listed_real_name"]("pub", "Bakers Tavern")


def _cleanup_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
                CREATE TABLE shops (ID INTEGER PRIMARY KEY, Name TEXT NOT NULL UNIQUE,
                `Column` TEXT, Row TEXT,
                                    next_update TEXT, last_scraped TEXT, learned_at
                                    TEXT);
                CREATE TABLE guilds (ID INTEGER PRIMARY KEY, Name TEXT NOT NULL UNIQUE,
                `Column` TEXT, Row TEXT,
                                     next_update TEXT, last_scraped TEXT, learned_at
                                     TEXT);
                CREATE TABLE taverns (ID INTEGER PRIMARY KEY, `Column` TEXT, Row TEXT,
                Name TEXT);
                CREATE TABLE userbuildings (ID INTEGER PRIMARY KEY, Name TEXT, `Column`
                TEXT, Row TEXT);
                CREATE TABLE banks (ID INTEGER PRIMARY KEY, `Column` TEXT, Row TEXT,
                Name TEXT);
                CREATE TABLE transits (ID INTEGER PRIMARY KEY, `Column` TEXT, Row TEXT,
                Name TEXT);
                CREATE TABLE placesofinterest (ID INTEGER PRIMARY KEY, `Column` TEXT,
                Row TEXT, Name TEXT);
                CREATE TABLE shop_items (id INTEGER PRIMARY KEY, shop_name TEXT,
                item_name TEXT);
                CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value
                TEXT);
                CREATE TABLE columns (Name TEXT);
                INSERT INTO columns VALUES ('Cedar'), ('Ash');
                CREATE TABLE rows (Name TEXT);
                INSERT INTO rows VALUES ('1st'), ('2nd');
                -- AUD-059 snapshot plus a pawn shop from AVITD.
                INSERT INTO shops (ID, Name, `Column`, Row, last_scraped, learned_at)
                VALUES
                    (15, 'Hermans Scrolls', 'NA', 'NA', NULL, NULL),
                    (18, 'Scrolls n Stuff', 'NA', 'NA', NULL, NULL),
                    (44, 'Herman''s Scrolls', 'Uranium', '12th', '2026-12-01 00:00:00',
                    NULL),
                    (63, 'Scrolls ‘n’ Stuff', 'Steel', '2nd', '2026-12-01 00:00:00',
                    NULL),
                    (70, 'Ace Porn', 'NA', 'NA', NULL, NULL),
                    (71, 'Ace Pawn', 'Eagle', '8th', '2026-12-01 00:00:00', NULL),
                    (72, 'Potable Potions', 'Mongoose', '24th', NULL, NULL),
                    (73, 'Odd''s Emporium', 'NA', 'NA', NULL, NULL),
                    (74, 'Odds Emporium', 'Larch', '3rd', '2026-12-01 00:00:00', NULL);
                INSERT INTO guilds (Name, `Column`, Row) VALUES ('Thieves Guild 1',
                'NA', 'NA');
                INSERT INTO taverns (Name, `Column`, Row) VALUES
                    ('Bakers Tavern', 'Torment', '16th'), ('Baker''s Tavern', 'Torment',
                    '16th'),
                    ('Fishermans Tavern', 'Ferret', '84th'),
                    ('The Ferryman''s Arms', 'Yak', '30th'), ('The Ferrymans Arms',
                    'Yak', '30th'),
                    ('Bakers Tavern', 'Elsewhere', '1st');
                INSERT INTO userbuildings (Name, `Column`, Row) VALUES
                    ('D ''dary Manor', 'Aardvark', '1st'), ('D''dary Manor', 'Aardvark',
                    '1st'),
                    ('deaths embrace''s Shadow Keep', 'Holly', '81st'), ('Deaths
                    embrace''s Shadow Keep', 'Holly', '81st');
                INSERT INTO banks (Name, `Column`, Row) VALUES ('OmniBank', 'Cedar',
                '1st'), ('OmniBank', 'Ivy', '79th');
                INSERT INTO shop_items (shop_name, item_name) VALUES
                    ('Hermans Scrolls', 'Scroll of Turning'), ('Scrolls n Stuff',
                    'Scroll of Turning'),
                    ('Discount Magic', 'Garlic Spray'), ('Odd''s Emporium', 'Holy
                    Water');
            """
    )
    return conn


def check_cleanup(ns: dict) -> None:
    """Merge duplicate names without losing previously learned coordinates."""
    conn = _cleanup_db()
    merge = ns["merge_location_name_variants"]
    assert merge(conn) > 0
    shops = dict(conn.execute("SELECT Name, `Column` || ' & ' || Row FROM shops"))
    assert (
            shops
            == {
                "Herman's Scrolls": "Uranium & 12th",
                # the row that knows a location wins
                "Scrolls 'n' Stuff": "Steel & 2nd",
                "Ace Pawn": "Eagle & 8th",
                "Potable Potions": "Mongoose & 24th",
                "Odds Emporium": "Larch & 3rd",
                # an unlisted name keeps the located row's spelling
            }
    ), shops
    taverns = sorted(conn.execute("SELECT Name, `Column` FROM taverns"))
    assert taverns == [
        ("Baker's Tavern", "Elsewhere"),
        ("Baker's Tavern", "Torment"),
        ("Fishermans Tavern", "Ferret"),
        ("The Ferryman's Arms", "Yak"),
    ], taverns
    lairs = sorted(r[0] for r in conn.execute("SELECT Name FROM userbuildings"))
    assert lairs == ["D'dary Manor", "deaths embrace's Shadow Keep"], lairs
    assert conn.execute("SELECT COUNT(*) FROM banks").fetchone()[0] == 2, (
        "banks on different squares stay"
    )
    items = sorted(
        r[0] for r in conn.execute("SELECT DISTINCT shop_name FROM shop_items")
    )
    assert items == [
        "Discount Magic",
        "Herman's Scrolls",
        "Odds Emporium",
        "Scrolls 'n' Stuff",
    ], ("the catalog follows the merged shop rows", items)
    assert merge(conn) == 0, "the cleanup is idempotent"

    init = ast.unparse(
        next(
            n
                for n in TREE.body
                if isinstance(n, ast.FunctionDef) and n.name == "initialize_database"
        )
    )
    assert init.index("GUILD_NAMES") < init.index(
        "merge_location_name_variants(conn)"
    ), "the cleanup runs after every seed step"
    assert init.index("expire_moved_locations(conn") < init.index(
        "merge_location_name_variants(conn)"
    ), "expired spellings are cleared first, so the merge keeps a still-valid row"


def check_startup_trigger_upgrade(ns: dict) -> None:
    """Apply the trigger migration to an existing location database."""
    conn = _cleanup_db()
    revision = "2026-01-02 00:00:00 UTC"
    for table in ("banks", "taverns", "transits", "userbuildings", "placesofinterest"):
        conn.execute(
            f"CREATE TRIGGER invalidate_building_revision_{table} "
            f"AFTER DELETE ON {table} "
            "BEGIN DELETE FROM settings WHERE setting_name = "
            "'locations_buildings_last_updated'; END"
        )
    conn.execute(
        "INSERT INTO settings VALUES ('locations_buildings_last_updated', ?)",
        (revision,),
    )
    conn.execute(
        "INSERT INTO banks (Name, `Column`, Row) VALUES ('OmniBank', 'Cedar', '1st')"
    )
    # The startup duplicate merge deletes this row. It must run under the
    # migrated trigger: the old unconditional one would clear the revision on
    # that single delete, and a same-revision refresh would then replace the
    # building tables and drop 'Local Bank'.
    conn.execute(
        "INSERT INTO banks (Name, `Column`, Row) VALUES ('OmniBank', 'Cedar', '1st')"
    )
    conn.execute(
        "INSERT INTO banks (Name, `Column`, Row) VALUES ('Local Bank', 'Ash', '2nd')"
    )
    conn.commit()
    nodes = _module_nodes("ensure_building_revision_triggers", "initialize_database")
    startup: dict[str, Any] = dict(
        ns,
        sqlite3=sqlite3,
        DB_PATH=None,
        create_tables=lambda _: None,
        migrate_schema=lambda _: None,
        ensure_credential_namespace=lambda _: None,
        ensure_location_indexes=lambda _: None,
        ensure_mover_learned_at=lambda _: None,
        ensure_mover_schedule_triggers=lambda _: None,
        insert_initial_data=lambda _: None,
        seed_packaged_css_profiles=lambda _: None,
        expire_moved_locations=lambda *_: False,
        GUILD_NAMES=(),
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), startup)
    startup["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    assert startup["initialize_database"](None)
    assert conn.execute(
        "SELECT COUNT(*) FROM banks WHERE `Column` = 'Cedar' AND Row = '1st'"
    ).fetchone() == (1,), "the duplicate building row is merged during startup"
    assert conn.execute(
        "SELECT setting_value FROM settings WHERE setting_name = "
        "'locations_buildings_last_updated'"
    ).fetchone() == (revision,)
    assert conn.execute(
        "SELECT COUNT(*) FROM banks WHERE Name = 'OmniBank' AND `Column` = 'Cedar'"
    ).fetchone() == (1,)
    assert conn.execute(
        "SELECT COUNT(*) FROM banks WHERE Name = 'Local Bank'"
    ).fetchone() == (1,)
    # Replaying the already applied snapshot after startup must keep the local bank.
    from datetime import datetime, timezone
    import threading

    sync: dict[str, Any] = load_location_name_helpers({
        "sqlite3": sqlite3,
        "logging": logging,
        "datetime": datetime,
        "timezone": timezone,
        "MOVER_TABLES": ("shops", "guilds"),
        "MAP_DATA_LOCK": threading.Lock(),
        "DB_PATH": None,
        "BUILDING_CLASS_MAP": ns["BUILDING_CLASS_MAP"],
    })
    load_server_timestamp_helpers(sync)
    helpers = _module_nodes(
        "_mover_default_deadline_sql",
        "_mover_sighting_deadline_sql",
        "expire_moved_locations",
        "ensure_building_revision_triggers",
    )
    exec(
        compile(
            ast.Module(
                body=[
                    *helpers,
                    _class_method("RBCCommunityMap", "update_database_with_json"),
                ],
                type_ignores=[],
            ),
            str(MAIN),
            "exec",
        ),
        sync,
    )
    sync["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    window = SimpleNamespace(_move_expiry_refresh_owed=False, _map_data_generation=0)
    sync["update_database_with_json"](
        window,
        {
            "last_updated": revision,
            "buildings": {
                "bank": {
                    "kind": "bank",
                    "name": "OmniBank",
                    "column": "Cedar",
                    "row": "1st",
                }
            },
        },
    )
    assert conn.execute(
        "SELECT COUNT(*) FROM banks WHERE Name = 'Local Bank'"
    ).fetchone() == (1,)
    conn.execute("DELETE FROM banks")
    assert (
            conn.execute(
                "SELECT setting_value FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'"
            ).fetchone()
            is None
    )
    conn.close()


# noinspection PyUnusedParameter
def _learner(ns: dict, conn: sqlite3.Connection) -> SimpleNamespace:
    methods = [
        _class_method("RBCCommunityMap", n)
        for n in (
            "_upsert_building",
            "_upsert_mover",
            "_building_display_name",
            "normalize_building_name",
        )
    ]
    # noinspection PyTypeChecker
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), ns)
    app = SimpleNamespace(_BUILDING_NAME_OVERRIDES={"bank": "OmniBank"})
    for name in (
            "_upsert_building",
            "_building_display_name",
            "normalize_building_name",
    ):
        setattr(app, name, MethodType(ns[name], app))
    app._upsert_mover = ns["_upsert_mover"].__func__
    return app


def check_learning(ns: dict) -> None:
    """Persist recognized locations under their canonical names."""
    conn = _cleanup_db()
    ns["merge_location_name_variants"](conn)
    app = _learner(ns, conn)
    cur = conn.cursor()

    # A feed/seed spelling of a known tavern on its square adds nothing.
    # noinspection PyProtectedMember
    assert app._upsert_building(cur, "pub", "Bakers Tavern", "Torment", "16th") is None
    assert (
            conn.execute(
                "SELECT COUNT(*) FROM taverns WHERE `Column` = 'Torment'"
            ).fetchone()[0]
            == 1
    )
    # An unknown spelling variant of an unlisted tavern keeps the stored spelling.
    # noinspection PyProtectedMember
    assert (
            app._upsert_building(
                cur,
                "pub",
                "Fisherman's Tavern",
                "Ferret",
                "84th"
            ) is None
    )
    assert conn.execute(
        "SELECT Name FROM taverns WHERE `Column` = 'Ferret'"
    ).fetchall() == [("Fishermans Tavern",)]
    # The real name replaces an old spelling without counting as a change.
    conn.execute("UPDATE taverns SET Name = 'Bakers Tavern' WHERE `Column` = 'Torment'")
    # noinspection PyProtectedMember
    assert app._upsert_building(cur, "pub", "Baker's Tavern", "Torment", "16th") is None
    assert conn.execute(
        "SELECT Name FROM taverns WHERE `Column` = 'Torment'"
    ).fetchall() == [("Baker's Tavern",)]
    # A new square is still a new building.
    # noinspection PyProtectedMember
    assert (
            app._upsert_building(cur, "pub", "Baker's Tavern", "Nowhere", "2nd")
            == "inserted"
    )

    # Shops: any spelling lands on the real name.
    # noinspection PyProtectedMember
    assert app._upsert_building(cur, "shop", "Ace Porn", "Haddock", "1st") == "updated"
    assert conn.execute(
        "SELECT `Column` FROM shops WHERE Name = 'Ace Pawn'"
    ).fetchone() == ("Haddock",)
    assert (
            conn.execute(
                "SELECT COUNT(*) FROM shops WHERE Name LIKE 'Ace%'"
            ).fetchone()[0]
            == 1
    )

    # The page's own spacing is kept; line breaks separate words.
    # noinspection PyMissingOrEmptyDocstring
    def read(markup: str) -> str:
        el = BeautifulSoup(markup, "html.parser").span
        # noinspection PyProtectedMember,PyUnresolvedReferences
        return app._building_display_name(el.get("class")[0], el)

    assert read('<span class="lair">D\'dary Manor</span>') == "D'dary Manor"
    assert read('<span class="pub">Baker<b>\'s</b> Tavern</span>') == "Baker's Tavern"
    assert (
            read('<span class="lair">deaths embrace\'s<br/>Shadow Keep</span>')
            == "deaths embrace's Shadow Keep"
    )
    assert read('<span class="bank">$ BANK $</span>') == "OmniBank"

    sync_ns: dict[str, Any] = load_location_name_helpers({
        "sqlite3": sqlite3,
        "logging": logging,
        "datetime": __import__("datetime").datetime,
        "timezone": __import__("datetime").timezone,
        "MOVER_TABLES": ("shops", "guilds"),
        "MAP_DATA_LOCK": __import__("threading").Lock(),
        "DB_PATH": None,
        "BUILDING_CLASS_MAP": ns["BUILDING_CLASS_MAP"],
    })
    load_server_timestamp_helpers(sync_ns)
    expiry_helpers = {
        "_mover_default_deadline_sql",
        "_mover_sighting_deadline_sql",
        "expire_moved_locations",
        "ensure_building_revision_triggers",
    }
    expiry_nodes = [
        node
        for node in TREE.body
        if isinstance(node, ast.FunctionDef) and node.name in expiry_helpers
    ]
    assert {node.name for node in expiry_nodes} == expiry_helpers
    exec(
        compile(ast.Module(body=expiry_nodes, type_ignores=[]), str(MAIN), "exec"),
        sync_ns,
    )
    exec(
        compile(
            ast.Module(
                body=[_class_method("RBCCommunityMap", "update_database_with_json")],
                type_ignores=[],
            ),
            str(MAIN),
            "exec",
        ),
        sync_ns,
    )
    feed_db = _cleanup_db()
    ns["merge_location_name_variants"](feed_db)  # as at startup, which commits
    feed_db.commit()
    sync_ns["sqlite3"] = SimpleNamespace(
        connect=lambda _p: feed_db, Error=sqlite3.Error
    )
    window = SimpleNamespace(_move_expiry_refresh_owed=False, _map_data_generation=0)
    sync_ns["update_database_with_json"](
        window,
        {
            "shops": {
                "ace pawn": {"display": "Ace Pawn", "column": "Eagle", "row": "8th"},
                "ace porn": {
                    "display": "Ace Porn",
                    "column": "NA",
                    "row": "NA",
                },  # older bot, AVITD spelling
                "reversi porn": {
                    "display": "Reversi Porn",
                    "column": "NA",
                    "row": "NA",
                },
                "reversi pawn": {
                    "display": "Reversi Pawn",
                    "column": "Haddock",
                    "row": "53rd",
                },
            },
            "guilds": {
                "thieves guild 1": {
                    "display": "thieves guild 1",
                    "column": "NA",
                    "row": "NA",
                }
            },
            "last_updated": "2026-12-02 12:00:00 UTC",
        },
    )
    fed = dict(
        feed_db.execute(
            "SELECT Name, `Column` || ' & ' || Row FROM shops WHERE Name IN "
            "('Ace Pawn', 'Reversi Pawn', 'Ace Porn', 'Reversi Porn')"
        )
    )
    assert fed == {"Ace Pawn": "Eagle & 8th", "Reversi Pawn": "Haddock & 53rd"}, (
        "a feed spelling without a location never erases one with a location",
        fed,
    )
    assert (
            feed_db.execute(
                "SELECT COUNT(*) FROM guilds WHERE Name = 'Thieves Guild 1'"
            ).fetchone()[0]
            == 1
    )

    # An unlisted feed spelling updates the stored row with the same spelling
    # key, so the location stays on the name the shop catalog uses.
    feed_db.execute(
        "INSERT OR IGNORE INTO shops (Name, `Column`, Row) VALUES ('Odds Emporium', "
        "'NA', 'NA')"
    )
    feed_db.commit()
    sync_ns["update_database_with_json"](
        window,
        {
            "shops": {
                "odd's emporium": {
                    "display": "Odd's Emporium",
                    "column": "Eagle",
                    "row": "9th",
                },
                "ace porn": {"display": "Ace Porn", "column": "Haddock", "row": "2nd"},
            },
            "guilds": {},
            "last_updated": "2026-12-02 12:05:00 UTC",
        },
    )
    odds = feed_db.execute(
        "SELECT Name, `Column` FROM shops WHERE Name LIKE 'Odd%Emporium'"
    ).fetchall()
    assert odds == [("Odds Emporium", "Eagle")], (
        "the feed spelling lands on the stored row",
        odds,
    )
    assert feed_db.execute(
        "SELECT `Column` FROM shops WHERE Name = 'Ace Pawn'"
    ).fetchone() == ("Haddock",), "a listed alias still resolves to the real name"
    assert (
            feed_db.execute(
                "SELECT COUNT(*) FROM shops WHERE Name = 'Ace Porn'"
            ).fetchone()[0]
            == 0
    )

    # A page sighting under an equivalent spelling, newer than the next feed,
    # is restored onto the feed's row rather than beside it.
    # Each keeps its own move time; the older one's must not win.
    feed_db.execute(
        "INSERT INTO shops (Name, `Column`, Row, learned_at, next_update) "
        "VALUES ('Odd''s Emporium', 'Larch', '4th', '2026-12-02 12:09:00', '2099-01-01 "
        "15:00:00')"
    )
    feed_db.execute(
        "UPDATE shops SET learned_at = '2026-12-02 12:08:00', `Column` = 'Oak', Row = "
        "'1st', "
        "next_update = '2099-01-01 14:00:00' WHERE Name = 'Odds Emporium'"
    )
    feed_db.commit()
    sync_ns["update_database_with_json"](
        window,
        {
            "shops": {
                "odds emporium": {
                    "display": "Odds Emporium",
                    "column": "Eagle",
                    "row": "9th",
                }
            },
            "guilds": {},
            "last_updated": "2026-12-02 12:07:00 UTC",
        },
    )
    located = feed_db.execute(
        "SELECT Name, `Column`, Row, next_update FROM shops WHERE Name LIKE "
        "'Odd%Emporium' "
        "AND `Column` <> 'NA'"
    ).fetchall()
    assert located == [("Odds Emporium", "Larch", "4th", "2099-01-01 15:00:00")], (
        "one row keeps the newest sighting and its move time",
        located,
    )

    # Two equivalent unlisted spellings in one feed, with neither stored yet,
    # share the first spelling's row.
    sync_ns["update_database_with_json"](
        window,
        {
            "shops": {
                "brand new shop's": {
                    "display": "Brand New Shop's",
                    "column": "Eagle",
                    "row": "3rd",
                },
                "brand new shops": {
                    "display": "Brand New Shops",
                    "column": "NA",
                    "row": "NA",
                },
            },
            "guilds": {},
            "last_updated": "2026-12-02 12:10:00 UTC",
        },
    )
    brand = feed_db.execute(
        "SELECT Name, `Column` FROM shops WHERE Name LIKE 'Brand New Shop%'"
    ).fetchall()
    assert brand == [("Brand New Shop's", "Eagle")], (
        "equivalent spellings share one row",
        brand,
    )


def check_dropdown_order() -> None:
    """Verify the order of normalized names in the location picker."""
    method = _class_method("SetDestinationDialog", "populate_dropdown")
    ns: dict = {"QComboBox": object}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"), ns)

    class Combo:
        """Model the selection state needed by the dialog tests."""

        def __init__(self):
            self.items = []

        # noinspection PyMissingOrEmptyDocstring
        def clear(self):
            self.items = []

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def addItem(self, item):
            self.items.append(item)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def addItems(self, items):
            self.items.extend(items)

    combo = Combo()
    ns["populate_dropdown"](
        combo,
        ["White Light", "deaths embrace's Shadow Keep", "Ace Pawn", "baker"],
        "--",
    )
    assert combo.items == [
        "--",
        "Ace Pawn",
        "baker",
        "deaths embrace's Shadow Keep",
        "White Light",
    ], combo.items
    ns["populate_dropdown"](
        combo, ["NCL", "1st", "2nd", "10th"], "--", sort_items=False
    )
    assert combo.items == ["--", "NCL", "1st", "2nd", "10th"], (
        "streets keep their own order"
    )

    populate_all = ast.unparse(
        _class_method("SetDestinationDialog", "_populate_all_dropdowns")
    )
    for dropdown in ("columns_dropdown", "rows_dropdown"):
        # noinspection PyArgumentEqualDefault
        calls = [
            m.group(0)
            for m in re.finditer(
                rf"populate_dropdown\(self\.{dropdown}, "
                rf"visible_street_names[^)]*\)[^)]*\)",
                populate_all,
            )
        ]
        assert calls and all("sort_items=False" in c for c in calls), (dropdown, calls)
    # Inspect the expression and SQL value regardless of source line wrapping.
    assert "sorted(self.shops.keys(), key=str.casefold)" in ast.unparse(TREE)
    # noinspection PyTypeChecker,PyUnresolvedReferences
    assert any(
        "ORDER BY name COLLATE NOCASE" in node.value
            for node in ast.walk(TREE)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def main() -> int:
    """Run the location names regression checks."""
    ns = _namespace()
    check_real_names(ns)
    check_cleanup(ns)
    check_startup_trigger_upgrade(ns)
    check_learning(_namespace())
    check_dropdown_order()
    print("location name checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
