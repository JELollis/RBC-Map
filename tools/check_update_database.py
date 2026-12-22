"""Regression checks for update-database validation and error propagation."""

from __future__ import annotations

from typing import Any
import ast
import email.utils
import gc
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import FunctionType, SimpleNamespace
from entry_point import main_path
from location_name_helpers import (
    load_location_name_helpers,
    load_server_timestamp_helpers,
)

ROOT = Path(__file__).resolve().parent.parent
MAIN = main_path()
BUILDING_TABLES = ("banks", "taverns", "transits", "userbuildings", "placesofinterest")

_QT_PROVISION_MARKER = Path("/tmp/.rbc-map-qt-native-provisioned")


def _provision_qt_native_libs() -> bool:
    """Install Qt native libraries on CI runners, at most once per runner."""
    if _QT_PROVISION_MARKER.exists():
        return True
    try:
        subprocess.run(["sudo", "apt-get", "update"], check=True)
        subprocess.run(
            [
                "sudo",
                "apt-get",
                "install",
                "-y",
                "libegl1",
                "libgl1",
                "libxkbcommon0",
                "libfontconfig1",
            ],
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Qt native library provisioning failed: {exc}")
        return False
    _QT_PROVISION_MARKER.touch()
    return True


def _bind_qt_widgets():
    try:
        from PySide6.QtWidgets import (
            QApplication,
            QTableWidget,
            QTableWidgetItem,
            QTabWidget,
        )
    except (ImportError, OSError) as exc:
        print(f"Qt import failed: {exc}")
        return None
    return QApplication, QTableWidget, QTableWidgetItem, QTabWidget


_QT_PROBE = (
    "import os; os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen');"
    "from PySide6.QtCore import Qt;"
    "from PySide6.QtWidgets import QApplication;"
    "app = QApplication.instance() or QApplication([])"
)


def _probe_qt() -> bool:
    """Verify Qt imports and the offscreen plugin loads, in a subprocess so
    a platform-plugin abort cannot kill this checker before provisioning."""
    result = subprocess.run(
        [sys.executable, "-c", _QT_PROBE],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(
            "Qt offscreen probe failed (exit "
            f"{result.returncode}): {result.stderr.strip()[-400:]}"
        )
        return False
    return True


def _qt_widgets():
    """Return the Qt widget classes when Qt works; provision and re-verify on CI."""
    widgets = _bind_qt_widgets() if _probe_qt() else None
    if widgets is not None:
        return widgets
    if not os.environ.get("CI") or not _provision_qt_native_libs():
        return None
    widgets = _bind_qt_widgets() if _probe_qt() else None
    return widgets


class FakeRequests:
    """Supply deterministic HTTP responses for database tests."""

    # noinspection PyMissingOrEmptyDocstring
    class RequestException(Exception):
        pass


class FakeRequestExceptions:
    """Provide the exception types expected by the request handler."""

    RequestException = FakeRequests.RequestException


# noinspection PyUnresolvedReferences
FakeRequests.exceptions = FakeRequestExceptions


class FakeMessageBox:
    """Capture application messages without displaying a modal window."""

    critical_calls = []

    # noinspection PyMissingOrEmptyDocstring
    @classmethod
    def critical(cls, *args):
        cls.critical_calls.append(args)


def load_update_method():
    """Load the database writer with replaceable application globals."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    methods = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
           and node.name == "update_database_with_json"
    ]
    assert len(methods) == 1, "expected one update_database_with_json method"
    map_assignments = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
           and any(
            isinstance(target, ast.Name) and target.id == "BUILDING_CLASS_MAP"
                for target in node.targets
        )
    ]
    assert len(map_assignments) == 1, "expected one BUILDING_CLASS_MAP assignment"
    # noinspection PyUnresolvedReferences
    building_map = ast.literal_eval(map_assignments[0].value)
    expiry_helpers = {
        "_mover_default_deadline_sql",
        "_mover_sighting_deadline_sql",
        "expire_moved_locations",
        "ensure_building_revision_triggers",
    }
    expiry = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in expiry_helpers
    ]
    # noinspection PyUnresolvedReferences
    assert {node.name for node in expiry} == expiry_helpers
    namespace: dict[str, Any] = {
        "sqlite3": sqlite3,
        "datetime": datetime,
        "timezone": timezone,
        "logging": logging,
        "requests": FakeRequests,
        "QMessageBox": FakeMessageBox,
        "DB_PATH": None,
        "BUILDING_CLASS_MAP": building_map,
        "MOVER_TABLES": ("shops", "guilds"),
        "MAP_DATA_LOCK": threading.Lock(),
    }
    load_location_name_helpers(namespace)
    load_server_timestamp_helpers(namespace)
    # noinspection PyTypeChecker
    exec(
        compile(
            ast.Module(body=[*expiry, methods[0]], type_ignores=[]), str(MAIN), "exec"
        ),
        namespace,
    )
    return namespace["update_database_with_json"], namespace


def load_function(function_name: str):
    """Extract a top-level function from the application syntax tree."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    methods = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == function_name
    ]
    assert len(methods) == 1, f"expected one {function_name} method"
    node = methods[0]
    node.decorator_list = []
    namespace: dict[str, Any] = {
        "logging": logging,
        "requests": FakeRequests,
        "QMessageBox": FakeMessageBox,
        "fetch_location_update": lambda **kwargs: {},
        "DB_PATH": None,
        "BUILDING_CLASS_MAP": {},
        "QTabWidget": object,
    }
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), namespace
    )
    return namespace[function_name], namespace


def load_startup_run():
    """Isolate the startup worker from its Qt thread."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    classes = [
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "StartupUpdateWorker"
    ]
    assert len(classes) == 1, "expected one StartupUpdateWorker class"
    methods = [
        node
        for node in classes[0].body
        if isinstance(node, ast.FunctionDef) and node.name == "run"
    ]
    assert len(methods) == 1, "expected one StartupUpdateWorker.run method"
    node = methods[0]
    node.decorator_list = []
    namespace: dict[str, Any] = {
        "logging": logging,
        "requests": FakeRequests,
        "fetch_location_update": lambda **kwargs: {"guilds": {}, "shops": {}},
    }
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), namespace
    )
    return namespace["run"], namespace


def load_transit_helpers():
    """Load the transit name helpers used by the database writer."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    cls = next(
        node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "RBCCommunityMap"
    )
    wanted = {"_building_display_name", "normalize_building_name", "_upsert_building"}
    methods = [
        node
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name in wanted
    ]
    # noinspection PyUnresolvedReferences
    assert {node.name for node in methods} == wanted
    # noinspection PyUnresolvedReferences
    building_map = next(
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
           in {
               "canonical_street_label",
               "street_aliases",
               "canonical_intersection_label"
           }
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
        "street_aliases": None,
        "re": __import__("re"),
        "logging": logging,
        "sqlite3": sqlite3,
        "BUILDING_CLASS_MAP": building_map,
        "MOVER_TABLES": ("shops", "guilds"),
    }
    load_location_name_helpers(namespace)
    exec(
        compile(ast.Module(body=helper_nodes, type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )
    exec(
        compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace
    )
    return namespace


class FakeBuildingSpan:
    """Represent a building element returned by the HTML parser."""

    def __init__(self, text: str):
        self.text = text

    # noinspection PyMissingOrEmptyDocstring
    def get_text(self, *_args, **_kwargs):
        return self.text

    # noinspection PyMissingOrEmptyDocstring
    def get(self, name: str):
        return self.text if name == "title" else None

    # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
    def find_all(self, *_args, **_kwargs):
        return []  # no <br> line breaks inside these spans


# noinspection PyMissingOrEmptyDocstring
def transit_names_are_canonical_and_unique(root: Path) -> None:
    namespace = load_transit_helpers()
    display_name = namespace["_building_display_name"]
    normalize_name = namespace["normalize_building_name"]
    upsert = namespace["_upsert_building"]
    fake = SimpleNamespace(_BUILDING_NAME_OVERRIDES={})
    fake.normalize_building_name = normalize_name.__get__(fake)
    assert (
            display_name(fake, "transit", FakeBuildingSpan("Calliope Station"))
            == "Calliope"
    )
    assert (
            display_name(fake, "transit", FakeBuildingSpan("Melpomene station"))
            == "Melpomene"
    )

    db = root / "transits.db"
    connection = sqlite3.connect(db)
    try:
        connection.execute(
            'CREATE TABLE transits (ID INTEGER PRIMARY KEY, "Column" TEXT, Row TEXT, '
            'Name TEXT)'
        )
        connection.executemany(
            'INSERT INTO transits (ID, "Column", Row, Name) VALUES (?, ?, ?, ?)',
            [
                (1, "Mongoose", "25th", "Calliope Station"),
                (2, "Mongoose", "25th", "Calliope"),
            ],
        )
        cursor = connection.cursor()
        assert (
                upsert(
                    fake,
                    cursor,
                    "transit",
                    "Calliope",
                    "Mongoose",
                    "25th"
                ) == "updated"
        )
        rows = connection.execute(
            'SELECT Name FROM transits WHERE "Column"=? AND Row=?', ("Mongoose", "25th")
        ).fetchall()
        assert rows == [("Calliope",)]
        assert upsert(fake, cursor, "transit", "Clio", "Zelkova", "50th") == "inserted"
        assert connection.execute("SELECT COUNT(*) FROM transits").fetchone()[0] == 2

        for names in (
                ("Calliope Station", "Calliope"),
                ("Calliope", "Calliope Station"),
        ):
            cursor.execute("DELETE FROM transits")
            for name in names:
                upsert(fake, cursor, "transit", name, "Mongoose", "25th")
                assert cursor.execute(
                    'SELECT Name, "Column", "Row" FROM transits'
                ).fetchall() == [("Calliope", "Mongoose", "25th")], names
        cursor.execute("DELETE FROM transits")
        cursor.executemany(
            'INSERT INTO transits (ID, "Column", Row, Name) VALUES (?, ?, ?, ?)',
            [
                (1, "Western City Limits", "Northern City Limits", "Calliope"),
                (2, "WCL", "NCL", "Calliope"),
            ],
        )
        assert upsert(fake, cursor, "transit", "Calliope", "WCL", "NCL") == "updated"
        assert connection.execute(
            'SELECT "Column", Row, Name FROM transits'
        ).fetchall() == [("WCL", "NCL", "Calliope")]

        cursor.execute("DELETE FROM transits")
        cursor.execute(
            'INSERT INTO transits (ID, "Column", Row, Name) VALUES (?, ?, ?, ?)',
            (1, "Western City Limits", "Northern City Limits", "Calliope"),
        )
        assert upsert(fake, cursor, "transit", "Calliope", "WCL", "NCL") == "updated"
        assert connection.execute('SELECT "Column", Row FROM transits').fetchone() == (
            "WCL",
            "NCL",
        )
    finally:
        connection.close()


def make_database(path: Path) -> None:
    """Build the schema used by a single update scenario."""
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE guilds (Name TEXT PRIMARY KEY, "Column" TEXT, "Row" TEXT,
                                 next_update TEXT, last_scraped TEXT, learned_at TEXT);
            CREATE TABLE shops (Name TEXT PRIMARY KEY, "Column" TEXT, "Row" TEXT,
                                next_update TEXT, last_scraped TEXT, learned_at TEXT);
            CREATE TABLE shop_items (shop_name TEXT, item_name TEXT, base_price INTEGER,
                                     charisma_level_1 INTEGER, charisma_level_2 INTEGER,
                                     charisma_level_3 INTEGER);
            CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value TEXT);
            CREATE TABLE columns (Name TEXT);
            INSERT INTO columns VALUES ('A'), ('B'), ('C'), ('WCL'),
            ('Western City Limits');
            CREATE TABLE rows (Name TEXT);
            INSERT INTO rows VALUES ('1st'), ('2nd'), ('3rd'), ('4th'), ('NCL'),
            ('Northern City Limits');
            CREATE TABLE banks (Name TEXT, "Column" TEXT, "Row" TEXT);
            CREATE TABLE taverns (Name TEXT, "Column" TEXT, "Row" TEXT);
            CREATE TABLE transits (Name TEXT, "Column" TEXT, "Row" TEXT);
            CREATE TABLE userbuildings (Name TEXT, "Column" TEXT, "Row" TEXT);
            CREATE TABLE placesofinterest (Name TEXT, "Column" TEXT, "Row" TEXT);
            """
        )
        for table in BUILDING_TABLES:
            conn.execute(
                f'INSERT INTO {table} (Name, "Column", "Row") VALUES (?, ?, ?)',
                (f"Existing {table}", "A", "1st"),
            )
        conn.commit()
    finally:
        conn.close()


def frozen_datetime(moment: datetime):
    """A datetime class whose now() returns ``moment`` (UTC)."""

    class FrozenDatetime(datetime):
        """Keep wall time fixed during a simulated update."""

        # noinspection PyMissingOrEmptyDocstring
        @classmethod
        def now(cls, tz=None):
            # noinspection PyTypeChecker
            return moment.replace(tzinfo=timezone.utc).astimezone(tz) if tz else moment

    return FrozenDatetime


class FakeMap:
    """Bind extracted update methods to a temporary database."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.clock = None

    # noinspection PyMissingOrEmptyDocstring
    def update(self, data):
        method, namespace = load_update_method()
        namespace["DB_PATH"] = self.db_path
        if self.clock is not None:
            namespace["datetime"] = frozen_datetime(self.clock)
        return method(self, data)

    # noinspection PyMethodMayBeStatic
    def _upsert_building(self, cursor, kind, name, column, row):
        table = {
            "bank": "banks",
            "pub": "taverns",
            "transit": "transits",
            "arena": "placesofinterest",
            "grave": "placesofinterest",
            "lair": "userbuildings",
            "alchemy": "placesofinterest",
        }[kind]
        cursor.execute(
            f'INSERT INTO {table} (Name, "Column", "Row") VALUES (?, ?, ?)',
            (name, column, row),
        )


# noinspection PyMissingOrEmptyDocstring
def shops_remain_available_without_coordinates(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO shop_items VALUES (?, ?, 100, 95, 90, 85)",
            [
                ("Discount Magic", "Vial of Holy Water"),
                ("Discount Magic", "Garlic Spray"),
                ("Discount Magic", "Wooden Stake"),
                ("Known Shop", "Garlic Spray"),
                ("  ", "Garlic Spray"),
                (None, "Garlic Spray"),
            ],
        )
        conn.execute(
            'INSERT INTO shops (Name, "Column", Row) VALUES (?, ?, ?)',
            ("Known Shop", "B", "2nd"),
        )

    initialize, namespace = load_function("initialize_database")
    namespace.update(
        sqlite3=sqlite3,
        create_tables=lambda _conn: None,
        ensure_credential_namespace=lambda _conn: None,
        ensure_location_indexes=lambda _conn: None,
        migrate_schema=lambda _conn: None,
        insert_initial_data=lambda _conn: None,
        seed_packaged_css_profiles=lambda _conn: None,
        GUILD_NAMES=(),
        ensure_mover_learned_at=lambda _conn: None,
        ensure_mover_schedule_triggers=lambda _conn: None,
        ensure_building_revision_triggers=lambda _conn: None,
        expire_moved_locations=lambda _conn, _now: False,
        merge_location_name_variants=lambda _conn: 0,
        utc_now_text=lambda: "2026-01-01 00:00:00",
    )
    assert initialize(db)
    query = 'SELECT Name, "Column", Row FROM shops ORDER BY Name'
    with sqlite3.connect(db) as conn:
        assert conn.execute(query).fetchall() == [
            ("Discount Magic", "NA", "NA"),
            ("Known Shop", "B", "2nd"),
        ]

    FakeMap(db).update({"shops": {}})
    with sqlite3.connect(db) as conn:
        assert conn.execute(query).fetchall() == [
            ("Discount Magic", "NA", "NA"),
            ("Known Shop", "NA", "NA"),
        ]

        tree = ast.parse(MAIN.read_text(encoding="utf-8"))
        cls = next(
            node
                for node in tree.body
                if isinstance(node, ast.ClassDef) and node.name == "DamageCalculator"
        )
        method_names = {
            "_load_valid_shops",
            "_load_shop_inventory",
            "_inventory_is_valid",
        }
        methods = [
            node
            for node in cls.body
            if isinstance(node, ast.FunctionDef) and node.name in method_names
        ]
        weapons = next(
            node
                for node in tree.body
                if isinstance(node, ast.Assign)
                   and any(
                isinstance(target, ast.Name) and target.id == "REQUIRED_WEAPONS"
                    for target in node.targets
            )
        )
        namespace: dict[str, Any] = {
            "sqlite3": sqlite3, "logging": logging, "Weapon": SimpleNamespace
        }
        exec(
            compile(
                ast.Module(body=[weapons, *methods], type_ignores=[]), str(MAIN), "exec"
            ),
            namespace,
        )
        options = []
        calculator = SimpleNamespace(
            db_connection=conn,
            shop_dropdown=SimpleNamespace(
                addItems=options.extend, setCurrentText=lambda _name: None
            ),
        )
        calculator._load_shop_inventory = namespace["_load_shop_inventory"].__get__(
            calculator
        )
        calculator._inventory_is_valid = namespace["_inventory_is_valid"].__func__
        namespace["_load_valid_shops"](calculator)
        assert options == ["Discount Magic"]

    FakeMap(db).update({"shops": {"Discount Magic": {"column": "C", "row": "3rd"}}})
    with sqlite3.connect(db) as conn:
        assert conn.execute(query).fetchall() == [
            ("Discount Magic", "C", "3rd"),
            ("Known Shop", "NA", "NA"),
        ]


# noinspection PyMissingOrEmptyDocstring
def shop_viewer_displays_unknown_coordinates_as_blank(_root: Path) -> None:
    widgets = _qt_widgets()
    if widgets is None:
        message = (
            "shop_viewer_displays_unknown_coordinates_as_blank skipped: Qt unavailable"
        )
        if os.environ.get("CI"):
            raise SystemExit(f"{message} (CI requires Qt; install native Qt libraries)")
        print(message)
        return
    # noinspection PyPep8Naming
    QApplication, QTableWidget, QTableWidgetItem, QTabWidget = widgets

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    render, namespace = load_function("add_table_tab")
    namespace.update(QTableWidget=QTableWidget, QTableWidgetItem=QTableWidgetItem)
    tabs = QTabWidget()
    # The viewer only needs its secret-column map here; shops has none.
    viewer = SimpleNamespace(SECRET_COLUMNS={}, HIDDEN_VALUE="(hidden)")
    render(
        viewer,
        tabs,
        "shops",
        ["Name", "Column", "Row"],
        [("Discount Magic", "NA", "NA"), ("Known Shop", "B", "2nd")],
    )
    table = tabs.widget(0)
    # noinspection PyUnresolvedReferences
    assert [[table.item(row, col).text() for col in range(3)] for row in range(2)] == [
        ["Discount Magic", "", ""],
        ["Known Shop", "B", "2nd"],
    ]
    tabs.close()
    app.processEvents()


def count_rows(db_path: Path, table: str) -> int:
    """Count persisted rows after the simulated update."""
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def malformed_payload_is_reported(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    try:
        FakeMap(db).update({"guilds": []})
    except ValueError as exc:
        assert "guilds" in str(exc)
        return
    raise AssertionError("malformed guild payload was swallowed")


# noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
def manual_update_reports_database_failure(root: Path) -> None:
    method, namespace = load_function("update_data")
    FakeMessageBox.critical_calls.clear()
    namespace["fetch_location_update"] = lambda **kwargs: {"guilds": [], "shops": {}}

    # noinspection PyMissingOrEmptyDocstring
    class FailingApp:
        # noinspection PyMissingOrEmptyDocstring
        def update_database_with_json(self, data):
            raise sqlite3.DatabaseError("simulated database failure")

        # noinspection PyMissingOrEmptyDocstring
        def fetch_and_merge_community_buildings(self, **kwargs):
            raise AssertionError(
                "community merge should not run after database failure"
            )

        # noinspection PyMissingOrEmptyDocstring
        def refresh_map_data_from_db(self):
            raise AssertionError("map refresh should not run after database failure")

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        def get_locations_last_updated(self):
            return None

    assert method(FailingApp()) is False
    assert FakeMessageBox.critical_calls, "manual failure should show an error"


# noinspection PyMissingOrEmptyDocstring
def refresh_reports_refused_revisions(_root: Path) -> None:
    from unittest.mock import Mock

    manual, manual_ns = load_function("update_data")
    startup, startup_ns = load_startup_run()
    manual_ns["QMessageBox"] = Mock()
    worker = Mock(REQUEST_TIMEOUT=10)
    startup_ns["QThread"] = Mock()
    startup_ns[
        "QThread"
    ].currentThread.return_value.isInterruptionRequested.return_value = False
    for payload, expected in (({}, False), (False, False), (None, True)):
        app = worker.app = Mock()
        app.update_database_with_json.return_value = False
        manual_ns["fetch_location_update"] = startup_ns["fetch_location_update"] = (
            lambda **kwargs: payload
        )
        assert manual(app) is expected
        startup(worker)
        ok, message = worker.finished.emit.call_args.args
        assert ok is expected
        if not expected:
            assert "kept newer" in message
            manual_ns["QMessageBox"].warning.assert_called_once()
        manual_ns["QMessageBox"].reset_mock()
        assert app.update_database_with_json.call_count == (
            2 if isinstance(payload, dict) else 0
        )
        assert app.fetch_and_merge_community_buildings.call_count == 2


def refused_refresh_populates_destination_choices(_root: Path) -> None:
    """A refused feed can still merge independent buildings and mover rows."""
    from unittest.mock import Mock

    update_data, update_ns = load_function("update_data")
    update_ns["fetch_location_update"] = lambda **kwargs: {"shops": {}, "guilds": {}}
    update_ns["QMessageBox"] = Mock()

    class Combo:
        """Model the selection state needed by the dialog tests."""

        def __init__(self):
            self.items = []
            self.text = ""

        # noinspection PyMissingOrEmptyDocstring
        def clear(self):
            self.items.clear()
            self.text = ""

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def addItem(self, item):
            self.items.append(item)
            if len(self.items) == 1:
                self.text = item

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def addItems(self, items):
            self.items.extend(items)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def currentText(self):
            return self.text

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring,PyPep8Naming
        def currentData(self):
            return None

        # noinspection PyMissingOrEmptyDocstring
        def count(self):
            return len(self.items)

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        # noinspection PyPep8Naming,PyUnusedParameter
        def itemData(self, index):
            return None

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def findText(self, text):
            return self.items.index(text) if text in self.items else -1

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def setCurrentIndex(self, index):
            self.text = self.items[index]

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def setEditText(self, text):
            self.text = text

    parent = SimpleNamespace(
        get_locations_last_updated=lambda: None,
        update_database_with_json=Mock(return_value=False),
        fetch_and_merge_community_buildings=Mock(return_value=1),
        expire_moved_locations_now=Mock(),
        taverns_coordinates={},
        transits_coordinates={},
        shops_coordinates={},
        guilds_coordinates={},
        places_of_interest_coordinates={},
        user_buildings_coordinates={},
        columns={},
        rows={},
        update_minimap=Mock(),
    )

    # noinspection PyMissingOrEmptyDocstring
    def reload_map():
        parent.transits_coordinates["New Station"] = (2, 3)
        parent.shops_coordinates["Accepted Shop"] = (4, 5)
        return True

    parent._reload_owed_map = Mock(side_effect=reload_map)
    parent.update_data = lambda: update_data(parent)

    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    cls = next(
        n
            for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "SetDestinationDialog"
    )
    wanted = {
        "update_combo_boxes",
        "_populate_all_dropdowns",
        "populate_dropdown",
        "_setup_timers",
        "_refresh_pending_destination_choices",
        "set_destination",
    }
    nodes = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    # noinspection PyUnresolvedReferences
    assert {n.name for n in nodes} == wanted
    status = Mock()
    status_dialog = Mock()
    ns: dict[str, Any] = {
        "logging": logging,
        "QComboBox": object,
        "MAP_DATA_LOCK": threading.Lock(),
        "QDialog": lambda _parent: status_dialog,
        "QVBoxLayout": Mock(),
        "QLabel": lambda _text: status,
        "QApplication": Mock(),
        "QTimer": Mock(),
        "Qt": SimpleNamespace(
            WindowType=SimpleNamespace(
                Window=1, WindowTitleHint=2, WindowCloseButtonHint=4
            )
        ),
        "visible_street_names": lambda names: list(names),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), ns)
    picker = SimpleNamespace(
        parent=parent,
        DEST_PLACEHOLDER="Select a destination",
        RECENT_PLACEHOLDER="Recent",
        populate_recent_destinations=Mock(),
        _get_bank_display_items=lambda _p: [],
        show_error_dialog=Mock(),
    )
    for name in (
            "recent_destinations",
            "tavern",
            "transit",
            "shop",
            "guild",
            "poi",
            "user_building",
            "bank",
            "columns",
            "rows",
            "directional",
    ):
        setattr(picker, f"{name}_dropdown", Combo())
    picker.populate_dropdown = ns["populate_dropdown"].__get__(picker)
    picker._populate_all_dropdowns = ns["_populate_all_dropdowns"].__get__(picker)
    picker._refresh_pending_destination_choices = ns[
        "_refresh_pending_destination_choices"
    ].__get__(picker)
    picker.update_countdown_labels = Mock()
    picker.update_last_updated_label = Mock()
    picker.load_next_move_times = Mock()
    last_updated_timer, countdown_timer = Mock(), Mock()
    ns["QTimer"].side_effect = [last_updated_timer, countdown_timer]
    ns["_setup_timers"](picker)
    callbacks = [
        call.args[0] for call in countdown_timer.timeout.connect.call_args_list
    ]
    # noinspection PyProtectedMember
    assert picker._refresh_pending_destination_choices in callbacks
    ns["update_combo_boxes"](picker)

    assert picker.transit_dropdown.items == ["Select a destination", "New Station"]
    assert picker.shop_dropdown.items == ["Select a destination", "Accepted Shop"]
    update_ns["QMessageBox"].warning.assert_called_once()
    status.setText.assert_called_with("❌ Update failed.")
    parent.fetch_and_merge_community_buildings.assert_called_once()
    # noinspection PyProtectedMember
    parent._reload_owed_map.assert_called_once()
    parent.update_minimap.assert_not_called()
    picker.show_error_dialog.assert_not_called()

    # Reload may update mappings but report a redraw failure. Publish the
    # loaded choices even though the map reload remains owed.
    # noinspection PyMissingOrEmptyDocstring
    def reload_without_redraw():
        parent.transits_coordinates["Second Station"] = (6, 7)
        parent._move_expiry_refresh_owed = True
        return False

    # noinspection PyProtectedMember
    parent._reload_owed_map.side_effect = reload_without_redraw
    ns["update_combo_boxes"](picker)
    assert picker.transit_dropdown.items == [
        "Select a destination",
        "New Station",
        "Second Station",
    ]
    assert update_ns["QMessageBox"].warning.call_count == 2

    def assert_reload_state(*, pending: bool) -> None:
        """Read the live flag after each simulated timer or reload callback."""
        # noinspection PyProtectedMember
        assert picker._picker_reload_pending is pending

    def assert_generation(expected: int) -> None:
        """Check which map revision supplied the visible choices."""
        # noinspection PyProtectedMember
        assert picker._picker_map_generation == expected

    # noinspection PyProtectedMember
    assert len(parent._reload_owed_map.call_args_list) == 2
    assert_reload_state(pending=True)

    # noinspection PyMissingOrEmptyDocstring
    def failed_database_read():
        parent._move_expiry_refresh_owed = True
        return False

    # noinspection PyProtectedMember
    parent._reload_owed_map.side_effect = failed_database_read
    ns["update_combo_boxes"](picker)
    assert picker.transit_dropdown.items == [
        "Select a destination",
        "New Station",
        "Second Station",
    ]
    # noinspection PyProtectedMember
    assert len(parent._reload_owed_map.call_args_list) == 3
    assert update_ns["QMessageBox"].warning.call_count == 3
    # A later failed read can leave mappings stale; while the reload is owed,
    # polling the dialog must not claim the retry has completed.
    picker.transit_dropdown.setEditText("Current selection")
    callbacks[1]()
    assert_reload_state(pending=True)
    # The existing parent retry eventually publishes fresh maps.
    parent.transits_coordinates["Recovered Station"] = (8, 9)
    parent.shops_coordinates["Recovered Shop"] = (10, 11)
    parent._move_expiry_refresh_owed = False
    callbacks[1]()
    assert picker.transit_dropdown.items == [
        "Select a destination",
        "New Station",
        "Recovered Station",
        "Second Station",
    ]
    assert picker.shop_dropdown.items == [
        "Select a destination",
        "Accepted Shop",
        "Recovered Shop",
    ]
    assert picker.transit_dropdown.currentText() == "Current selection"
    assert_reload_state(pending=False)

    # A network failure before any reload leaves the current selection alone.
    # noinspection PyMissingOrEmptyDocstring
    def network_failure(**_kwargs):
        raise FakeRequests.RequestException("offline")

    update_ns["fetch_location_update"] = network_failure
    ns["update_combo_boxes"](picker)
    assert picker.transit_dropdown.currentText() == "Current selection"
    status.setText.assert_called_with("❌ Update failed.")
    update_ns["QMessageBox"].critical.assert_called_once()
    # noinspection PyProtectedMember
    assert len(parent._reload_owed_map.call_args_list) == 3

    # A successful merge can still leave the parent's map reload owed. The
    # narrower picker read succeeds, but the other mappings remain stale.
    db = _root / "picker-success.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(
            """
                        CREATE TABLE columns (ID INTEGER, Name TEXT, Coordinate
                        INTEGER);
                        CREATE TABLE rows (ID INTEGER, Name TEXT, Coordinate INTEGER);
                        CREATE TABLE shops (Name TEXT, Column TEXT, Row TEXT);
                        CREATE TABLE guilds (Name TEXT, Column TEXT, Row TEXT);
                    """
        )
    ns.update(sqlite3=sqlite3, DB_PATH=db)
    parent.update_data = lambda: True
    parent._move_expiry_refresh_owed = True
    picker._picker_reload_pending = False
    ns["update_combo_boxes"](picker)
    status.setText.assert_called_with("✅ Update complete.")
    assert_reload_state(pending=True)
    picker.transit_dropdown.setEditText("Current selection")
    callbacks[1]()
    assert_reload_state(pending=True)
    parent.transits_coordinates["Later Station"] = (12, 13)
    parent._move_expiry_refresh_owed = False
    callbacks[1]()
    assert "Later Station" in picker.transit_dropdown.items
    assert picker.transit_dropdown.currentText() == "Current selection"
    assert_reload_state(pending=False)
    # A failed recent read still keeps the picker pending even without a
    # parent reload debt; a later successful refresh settles it.
    picker.populate_recent_destinations.return_value = False
    ns["update_combo_boxes"](picker)
    assert_reload_state(pending=True)
    picker.populate_recent_destinations.return_value = True
    ns["update_combo_boxes"](picker)
    assert_reload_state(pending=False)

    # A worker commit after population but before retry completion must not
    # mark the stale picker current or allow a stale destination to be saved.
    # noinspection PyProtectedMember
    populate = picker._populate_all_dropdowns

    # noinspection PyMissingOrEmptyDocstring
    def overlapping_commit():
        complete = populate()
        parent._map_data_generation = 2
        parent._move_expiry_refresh_owed = True
        return complete

    picker._populate_all_dropdowns = overlapping_commit
    picker._picker_reload_pending = True
    callbacks[1]()
    assert_reload_state(pending=True)
    parent.selected_character = {"id": 1}
    parent.set_map_destination = Mock()
    picker.get_selected_destination = lambda: parent.transits_coordinates[
        "Later Station"
    ]
    picker.accept = Mock()
    ns["set_destination"](picker)
    parent.set_map_destination.assert_not_called()
    picker.show_error_dialog.assert_called_with(
        "Location Data Updating", "Location data is still updating. Please try again."
    )
    picker._populate_all_dropdowns = populate
    parent.transits_coordinates["Later Station"] = (20, 21)
    parent._move_expiry_refresh_owed = False
    ns["set_destination"](picker)
    parent.set_map_destination.assert_called_once_with(
        1, (20, 21), expected_map_generation=2
    )
    assert_reload_state(pending=False)
    assert_generation(2)

    # A commit after completion is detected even when the pending flag was
    # clear and the parent has already completed its reload.
    parent._map_data_generation = 4
    parent.transits_coordinates["Newest Station"] = (22, 23)
    callbacks[1]()
    assert "Newest Station" in picker.transit_dropdown.items
    assert_generation(4)

    # Even if the parent clears its debt during the rebuild, a changed
    # generation requires another pass through the picker.
    # noinspection PyMissingOrEmptyDocstring
    def overlapping_completed_reload():
        complete = populate()
        parent._map_data_generation = 6
        parent.transits_coordinates["Last Station"] = (24, 25)
        return complete

    picker._populate_all_dropdowns = overlapping_completed_reload
    picker._picker_reload_pending = True
    callbacks[1]()
    assert_reload_state(pending=True)
    picker._populate_all_dropdowns = populate
    callbacks[1]()
    assert_reload_state(pending=False)
    assert "Last Station" in picker.transit_dropdown.items
    assert_generation(6)


# noinspection PyMissingOrEmptyDocstring
def dialog_stops_before_success_path() -> None:
    source = MAIN.read_text(encoding="utf-8")
    guard = "if not self.parent.update_data():"
    assert guard in source
    guard_start = source.index(guard)
    step_two = source.index("# Step 2: Reload from DB", guard_start)
    assert "return" in source[guard_start:step_two]


def recent_destinations_retry_after_read_failure(root: Path) -> None:
    """Keep recent items and retry when the picker cannot read them."""
    from unittest.mock import Mock

    db = root / "recent.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TABLE recent_destinations (character_id INTEGER, col INTEGER, row "
            "INTEGER, timestamp TEXT)"
        )
        conn.executemany(
            "INSERT INTO recent_destinations VALUES (1, ?, ?, ?)",
            [
                (2, 2, "2026-01-01"),
                (4, 4, "2026-01-02"),
            ],
        )

    class Combo:
        """Model the selection state needed by the dialog tests."""

        def __init__(self):
            self.items = []
            self.index = -1
            self.text = ""

        # noinspection PyMissingOrEmptyDocstring
        def clear(self):
            self.items.clear()
            self.index = -1
            self.text = ""

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def addItem(self, text, data=None):
            self.items.append((text, data))
            if self.index == -1:
                self.setCurrentIndex(0)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def addItems(self, items):
            for item in items:
                self.addItem(item)

        # noinspection PyMissingOrEmptyDocstring
        def count(self):
            return len(self.items)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def currentText(self):
            return self.text

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def currentData(self):
            return self.items[self.index][1] if self.index >= 0 else None

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def itemData(self, index):
            return self.items[index][1]

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def findData(self, data):
            return next((i for i, item in enumerate(self.items) if item[1] == data), -1)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def findText(self, text):
            return next((i for i, item in enumerate(self.items) if item[0] == text), -1)

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def setCurrentIndex(self, index):
            self.index = index
            self.text = self.items[index][0]

        # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
        def setEditText(self, text):
            self.index = -1
            self.text = text

    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    cls = next(
        n
            for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "SetDestinationDialog"
    )
    wanted = {
        "_refresh_pending_destination_choices",
        "_populate_all_dropdowns",
        "populate_dropdown",
        "populate_recent_destinations",
        "_get_building_name",
        "get_selected_destination",
        "set_destination",
        "set_external_destination",
    }
    nodes = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    # noinspection PyUnresolvedReferences
    assert {n.name for n in nodes} == wanted
    locked = [True]
    connections = []

    # noinspection PyMissingOrEmptyDocstring
    def connect(path, **kwargs):
        if locked[0]:
            raise sqlite3.OperationalError("database is locked")
        reader = sqlite3.connect(path, **kwargs)
        connections.append(reader)
        return reader

    ns: dict[str, object] = {
        "closing": closing,
        "logging": logging,
        "DB_PATH": db,
        "QComboBox": object,
        "MAP_DATA_LOCK": threading.Lock(),
        "sqlite3": SimpleNamespace(
            connect=connect,
            Error=sqlite3.Error,
            OperationalError=sqlite3.OperationalError,
            Cursor=sqlite3.Cursor,
        ),
        "canonical_street_names_by_coordinate": lambda mapping: {
            value: key for key, value in mapping.items()
        },
        "canonical_street_label": lambda value: value,
        "street_aliases": lambda value: [value],
        "visible_street_names": lambda names: list(names),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), ns)
    parent = SimpleNamespace(
        selected_character={"id": 1},
        _move_expiry_refresh_owed=False,
        columns={"Old": 2, "New": 4},
        rows={"Old": 2, "New": 4},
        taverns_coordinates={},
        transits_coordinates={"Station": (2, 2)},
        shops_coordinates={},
        guilds_coordinates={},
        places_of_interest_coordinates={},
        user_buildings_coordinates={},
    )
    picker = SimpleNamespace(
        parent=parent,
        _picker_reload_pending=True,
        RECENT_PLACEHOLDER="Recent",
        DEST_PLACEHOLDER="Choose",
        _get_bank_display_items=lambda _p: [],
        show_error_dialog=Mock(),
        accept=Mock(),
    )
    parent.set_map_destination = Mock(return_value=True)
    for name in (
            "recent_destinations",
            "tavern",
            "transit",
            "shop",
            "guild",
            "poi",
            "user_building",
            "bank",
            "columns",
            "rows",
            "directional",
    ):
        setattr(picker, f"{name}_dropdown", Combo())
    for name in wanted:
        method = ns[name]
        assert isinstance(method, (FunctionType, staticmethod)), name
        setattr(picker, name, method.__get__(picker))
    picker.recent_destinations_dropdown.addItem("Recent")
    picker.recent_destinations_dropdown.addItem("Old & Old", (2, 2))
    picker.recent_destinations_dropdown.setCurrentIndex(1)
    # noinspection PyProtectedMember
    picker._refresh_pending_destination_choices()
    # noinspection PyProtectedMember
    assert picker._picker_reload_pending is True
    assert picker.recent_destinations_dropdown.items == [
        ("Recent", None),
        ("Old & Old", (2, 2)),
    ]
    assert picker.recent_destinations_dropdown.currentData() == (2, 2)

    # A history read failure must not block a current named map location.
    picker.recent_destinations_dropdown.setCurrentIndex(0)
    picker.transit_dropdown.setCurrentIndex(1)
    picker.set_destination()
    parent.set_map_destination.assert_called_once_with(
        1, (2, 2), expected_map_generation=0
    )
    # noinspection PyProtectedMember
    assert picker._picker_reload_pending is True
    picker.transit_dropdown.setCurrentIndex(0)
    picker.recent_destinations_dropdown.setCurrentIndex(1)
    parent.set_map_destination.reset_mock()

    # A failed building-name lookup must also retain the previous list.
    locked[0] = False
    # noinspection PyProtectedMember
    original_lookup = picker._get_building_name

    # noinspection PyMissingOrEmptyDocstring
    def fail_lookup(*_args):
        raise sqlite3.OperationalError("database is locked")

    picker._get_building_name = fail_lookup
    # noinspection PyProtectedMember
    picker._refresh_pending_destination_choices()
    # noinspection PyProtectedMember
    assert picker._picker_reload_pending is True
    assert picker.recent_destinations_dropdown.currentData() == (2, 2)
    picker._get_building_name = original_lookup

    # noinspection PyProtectedMember
    picker._refresh_pending_destination_choices()
    # noinspection PyProtectedMember
    assert picker._picker_reload_pending is False
    assert picker.recent_destinations_dropdown.items == [
        ("Recent", None),
        ("New & New", (4, 4)),
        ("Old & Old", (2, 2)),
    ]
    assert picker.recent_destinations_dropdown.currentData() == (2, 2)
    assert picker.transit_dropdown.items == [("Choose", None), ("Station", None)]

    # Fixed recent coordinates can be saved while map-dependent choices are stale.
    parent._move_expiry_refresh_owed = True
    picker.set_destination()
    parent.set_map_destination.assert_called_once_with(
        1, (2, 2), expected_map_generation=None
    )
    parent.set_map_destination.reset_mock()
    parent._move_expiry_refresh_owed = False

    # Supplied coordinates survive a generation-triggered rebuild even when
    # they are absent from recent history.
    parent._map_data_generation = 2
    picker.set_external_destination(24, 25, "External")
    parent.set_map_destination.assert_called_once_with(
        1, (24, 25), expected_map_generation=2
    )
    parent.set_map_destination.reset_mock()
    picker.accept.reset_mock()

    # A pending map reload blocks the save but preserves the explicit item
    # for the next attempt once the parent has caught up.
    parent._move_expiry_refresh_owed = True
    picker.set_external_destination(26, 27, "Later")
    parent.set_map_destination.assert_not_called()
    parent._move_expiry_refresh_owed = False
    parent._map_data_generation = 4
    picker.set_destination()
    parent.set_map_destination.assert_called_once_with(
        1, (26, 27), expected_map_generation=4
    )

    # A generation change found during writing must leave the dialog open.
    parent.set_map_destination.reset_mock(return_value=True)
    parent.set_map_destination.return_value = False
    picker.accept.reset_mock()
    picker.set_destination()
    picker.accept.assert_not_called()
    # noinspection PyProtectedMember
    assert picker._picker_reload_pending is True

    # Missing optional tables are skipped; actual database failures propagate.
    # noinspection PyMissingOrEmptyDocstring
    class LockedCursor:
        # noinspection PyMissingOrEmptyDocstring
        def execute(self, *_args):
            raise sqlite3.OperationalError("database is locked")

    try:
        # noinspection PyProtectedMember
        picker._get_building_name(LockedCursor(), "Old", "Old")
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("building lookup swallowed a database failure")

    assert connections
    for opened_db in connections:
        try:
            opened_db.cursor()
        except sqlite3.ProgrammingError:
            continue
        raise AssertionError("recent destination read left a connection open")


def destination_save_respects_map_generation(root: Path) -> None:
    """A concurrent map commit must not publish a stale destination."""
    from unittest.mock import Mock

    db = root / "destination-generation.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE destinations (character_id INTEGER PRIMARY KEY, col INTEGER, "
            "row INTEGER, timestamp TEXT)"
        )
        conn.execute("INSERT INTO destinations VALUES (1, 1, 1, '')")
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    cls = next(
        n
            for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap"
    )
    method = next(
        n
            for n in cls.body
            if isinstance(n, ast.FunctionDef) and n.name == "set_map_destination"
    )
    lock = threading.Lock()
    writer_begun = threading.Event()

    # noinspection PyMissingOrEmptyDocstring
    def connect(path):
        # noinspection PyShadowingNames
        conn = sqlite3.connect(path)

        def signal_write(sql: str) -> None:
            """Release the waiting reader once the writer requests its lock."""
            if sql == "BEGIN IMMEDIATE":
                writer_begun.set()

        conn.set_trace_callback(signal_write)
        return conn

    ns: dict[str, Any] = {
        "DB_PATH": db,
        "sqlite3": SimpleNamespace(connect=connect),
        "MAP_DATA_LOCK": lock,
        "logging": logging,
    }
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"), ns)
    window = SimpleNamespace(
        _map_data_generation=2,
        _move_expiry_refresh_owed=False,
        save_to_recent_destinations=Mock(),
        update_minimap=Mock(),
    )
    assert (
            ns["set_map_destination"](
                window,
                1,
                (2, 3),
                expected_map_generation=0
            ) is False
    )
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT col, row FROM destinations WHERE character_id=1"
        ).fetchone() == (1, 1)
    window.save_to_recent_destinations.assert_not_called()
    assert (
            ns["set_map_destination"](
                window,
                1,
                (2, 3),
                expected_map_generation=2
            ) is True
    )
    assert window.destination == (2, 3)

    # The background writer holds SQLite before taking MAP_DATA_LOCK. The
    # destination writer must do the same or these two threads deadlock.
    writer_begun.clear()
    db_reserved = threading.Event()
    outcomes = []

    # noinspection PyMissingOrEmptyDocstring
    def map_writer():
        # noinspection PyShadowingNames
        with sqlite3.connect(db) as conn:
            conn.execute("BEGIN IMMEDIATE")
            db_reserved.set()
            assert writer_begun.wait(3), (
                "destination writer did not attempt its SQLite transaction"
            )
            with lock:
                window._map_data_generation = 4
                window._move_expiry_refresh_owed = True
                conn.commit()

    worker = threading.Thread(target=map_writer, daemon=True)
    worker.start()
    assert db_reserved.wait(3)
    saver = threading.Thread(
        target=lambda: outcomes.append(
            ns["set_map_destination"](window, 1, (8, 9), expected_map_generation=2)
        ),
        daemon=True,
    )
    saver.start()
    worker.join(3)
    saver.join(3)
    assert not worker.is_alive() and not saver.is_alive(), (
        "map and destination writes must not deadlock"
    )
    assert outcomes == [False]
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT col, row FROM destinations WHERE character_id=1"
        ).fetchone() == (2, 3)


def recent_destinations_retry_with_qt(_root: Path) -> None:
    """Repeat the retry scenario with Qt's editable combo boxes."""
    # Qt's QVariant comparisons can differ from Python tuple equality. Run
    # the same behavioral regression against real editable combo boxes.
    probe = """
import ast
import sys
import tempfile
from pathlib import Path
from PySide6.QtWidgets import QApplication, QComboBox

app = QApplication([])
class QtCombo(QComboBox):
    def __init__(self):
        super().__init__()
        self.setEditable(True)
    @property
    def items(self):
        return [(self.itemText(i), self.itemData(i)) for i in range(self.count())]

path = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(path.parent))
tree = ast.parse(path.read_text(encoding="utf-8"))
end = next(i for i, node in enumerate(tree.body) if isinstance(node, ast.For))
for node in tree.body[:end]:
    if (
        isinstance(node, ast.FunctionDef)
        and node.name == "recent_destinations_retry_after_read_failure"
    ):
        node.body = [
            ast.copy_location(
                ast.Assign(
                    targets=[ast.Name(id="Combo", ctx=ast.Store())],
                    value=ast.Name(id="QtCombo", ctx=ast.Load()),
                ),
                item,
            )
            if isinstance(item, ast.ClassDef) and item.name == "Combo" else item
            for item in node.body
        ]
module = ast.fix_missing_locations(ast.Module(body=tree.body[:end], type_ignores=[]))
ns = {"__file__": str(path), "QtCombo": QtCombo}
exec(compile(module, str(path), "exec"), ns)
with tempfile.TemporaryDirectory() as directory:
    ns["recent_destinations_retry_after_read_failure"](Path(directory))
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(Path(__file__))],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, (
        f"Qt recent destination check failed: {result.stderr}"
    )


# noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
def startup_worker_reports_database_failure(root: Path) -> None:
    method, namespace = load_startup_run()
    events = []

    # noinspection PyMissingOrEmptyDocstring
    class Signal:
        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        def emit(self, *args):
            events.append(args)

    # noinspection PyMissingOrEmptyDocstring
    class FailingApp:
        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        def get_locations_last_updated(self):
            return None

        # noinspection PyMissingOrEmptyDocstring
        def update_database_with_json(self, data):
            raise sqlite3.DatabaseError("simulated database failure")

        # noinspection PyMissingOrEmptyDocstring
        def fetch_and_merge_community_buildings(self, **kwargs):
            raise AssertionError(
                "community merge should not run after database failure"
            )

    worker = type("Worker", (), {})()
    worker.started = Signal()
    worker.finished = Signal()
    worker.app = FailingApp()
    worker.REQUEST_TIMEOUT = 10
    namespace["QThread"] = SimpleNamespace(
        currentThread=lambda: SimpleNamespace(isInterruptionRequested=lambda: False),
    )
    namespace["fetch_location_update"] = lambda **kwargs: {"guilds": {}, "shops": {}}
    method(worker)
    assert events[-1][0] is False
    assert "Startup update failed" in events[-1][1]


# noinspection PyMissingOrEmptyDocstring
def missing_buildings_preserves_local_data(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    FakeMap(db).update({"guilds": {}, "shops": {}})
    assert count_rows(db, "banks") == 1


# noinspection PyMissingOrEmptyDocstring
def empty_buildings_preserves_local_data(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    FakeMap(db).update({"buildings": {}})
    assert count_rows(db, "taverns") == 1


# noinspection PyMissingOrEmptyDocstring
def shop_only_buildings_preserve_local_data(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    FakeMap(db).update({
        "buildings": {
            "shop": {"kind": "shop", "name": "Shop", "column": "B", "row": "2nd"}
        }
    })
    assert count_rows(db, "transits") == 1


# noinspection PyMissingOrEmptyDocstring
def mixed_valid_and_malformed_preserves_local_data(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    FakeMap(db).update({
        "buildings": {
            "valid": {
                "kind": "bank",
                "name": "New Bank",
                "column": "B",
                "row": "2nd",
            },
            "malformed": {"kind": "pub", "name": "Missing Row", "column": "C"},
        }
    })
    assert_building_snapshot(db)


# noinspection PyMissingOrEmptyDocstring
def unusable_buildings_do_not_advance_watermark(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    revision = "2026-01-02 00:00:00 UTC"
    bank = {
        "kind": "bank",
        "name": "New Bank",
        "column": "Western City Limits",
        "row": "Northern City Limits",
    }
    transit = {"kind": "transit", "name": "Station", "column": "B", "row": "2nd"}
    for invalid in (
            {"column": 1234},
            {"column": "1234"},
            {"row": "B"},
            {"name": ["Station"]},
            {"kind": ""},
            {"kind": "  "},
    ):
        app.update({
            "shops": {},
            "guilds": {},
            "last_updated": revision,
            "buildings": {"bank": bank, "transit": {**transit, **invalid}},
        })
        assert_building_snapshot(db)
        with sqlite3.connect(db) as conn:
            assert (
                    conn.execute(
                        "SELECT setting_value FROM settings WHERE setting_name = "
                        "'locations_last_updated'"
                    ).fetchone()
                    is None
            )

    app.update({
        "shops": {},
        "guilds": {},
        "last_updated": revision,
        "buildings": {"bank": bank, "transit": transit},
    })
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT Name FROM banks").fetchall() == [("New Bank",)]
        assert conn.execute("SELECT Name FROM transits").fetchall() == [("Station",)]
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_last_updated'"
        ).fetchone() == (revision,)


# noinspection PyMissingOrEmptyDocstring
def assert_building_snapshot(db: Path, bank=("Existing banks", "A", "1st")) -> None:
    conn = sqlite3.connect(db)
    try:
        for table in BUILDING_TABLES:
            expected = (
                [bank]
                if table == "banks"
                else (
                    [(f"Existing {table}", "A", "1st")]
                    if bank[0] == "Existing banks"
                    else []
                )
            )
            assert (
                    conn.execute(
                        (
                            'SELECT Name, "Column", '
                            f'"Row" FROM {table}'
                        )
                    ).fetchall()
                    == expected
            ), table
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def snapshot_handles_non_building_entries(root: Path) -> None:
    bank = {"kind": "bank", "name": "New Bank", "column": "B", "row": "2nd"}
    for label, entry, expected in (
            ("non-object", "invalid", ("Existing banks", "A", "1st")),
            ("unknown-kind", {"kind": "unknown"}, ("New Bank", "B", "2nd")),
            (
                    "shop",
                    {"kind": "shop", "name": "Shop", "column": "C", "row": "3rd"},
                    ("New Bank", "B", "2nd"),
            ),
    ):
        db = root / f"{label}.db"
        make_database(db)
        FakeMap(db).update({"buildings": {"bank": bank, "extra": entry}})
        assert_building_snapshot(db, expected)


# noinspection PyMissingOrEmptyDocstring
def valid_buildings_replace_snapshot(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    FakeMap(db).update({
        "buildings": {
            "new": {"kind": "bank", "name": "New Bank", "column": "B", "row": "2nd"}
        }
    })
    assert count_rows(db, "banks") == 1
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT Name FROM banks").fetchone()[0] == "New Bank"
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def partial_mover_snapshot_preserves_missing_data(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    old_timestamp = "2026-01-01 00:00:00 UTC"
    new_timestamp = "2026-01-02 00:00:00 UTC"
    # A move time in the past is legitimately expired by the sync, so the
    # fixture keeps its guild current to test only the omitted-section rule.
    guild_move = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO settings VALUES ('locations_last_updated', ?)",
            (old_timestamp,),
        )
        conn.execute(
            "INSERT INTO settings VALUES ('guilds_move_deadline', ?)", (guild_move,)
        )
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row) VALUES ('Known Shop', 'A', '1st')"
        )
        conn.execute(
            "INSERT INTO guilds (Name, `Column`, Row, next_update) VALUES ('Known "
            "Guild', 'B', '2nd', ?)",
            (guild_move,),
        )

    # noinspection PyMissingOrEmptyDocstring
    def assert_saved_state(shop_location, guild_location, timestamp, schedules):
        # noinspection PyShadowingNames
        conn = sqlite3.connect(db)
        try:
            assert (
                    conn.execute("SELECT `Column`, Row FROM shops").fetchone()
                    == shop_location
            )
            assert (
                    conn.execute(
                        "SELECT `Column`, Row, next_update FROM guilds"
                    ).fetchone()
                    == guild_location
            )
            assert dict(
                conn.execute("SELECT setting_name, setting_value FROM settings")
            ) == {
                       "locations_last_updated": timestamp,
                       **schedules,
                   }
        finally:
            conn.close()

    FakeMap(db).update({"buildings": {}, "last_updated": new_timestamp})
    assert_saved_state(
        ("A", "1st"),
        ("B", "2nd", guild_move),
        old_timestamp,
        {"guilds_move_deadline": guild_move},
    )

    FakeMap(db).update({"shops": {}, "last_updated": new_timestamp})
    partial_settings = {
        "shops_move_deadline": "",
        "guilds_move_deadline": guild_move,
        "locations_shops_revision": new_timestamp,
        "locations_shops_revision_accepted": new_timestamp,
    }
    assert_saved_state(
        ("NA", "NA"), ("B", "2nd", guild_move), old_timestamp, partial_settings
    )

    try:
        FakeMap(db).update({
            "guilds": {},
            "shops": {"Bad entry": []},
            "last_updated": new_timestamp
        })
    except ValueError as exc:
        assert "shops" in str(exc)
    else:
        raise AssertionError("malformed mover entry was accepted")
    assert_saved_state(
        ("NA", "NA"), ("B", "2nd", guild_move), old_timestamp, partial_settings
    )

    # Both mover sections but no buildings section, or a malformed one: the
    # cooldown skip would also skip the buildings, so the watermark waits.
    FakeMap(db).update({"shops": {}, "guilds": {}, "last_updated": new_timestamp})
    complete_settings = {
        "shops_move_deadline": "",
        "guilds_move_deadline": "",
        "locations_shops_revision": new_timestamp,
        "locations_guilds_revision": new_timestamp,
        "locations_shops_revision_accepted": new_timestamp,
        "locations_guilds_revision_accepted": new_timestamp,
    }
    assert_saved_state(
        ("NA", "NA"), ("NA", "NA", None), old_timestamp, complete_settings
    )
    FakeMap(db).update({
        "shops": {},
        "guilds": {},
        "buildings": {"bad": []},
        "last_updated": new_timestamp,
    })
    assert_saved_state(
        ("NA", "NA"), ("NA", "NA", None), old_timestamp, complete_settings
    )

    # A well-formed buildings section, even an empty one, is what the server
    # holds at this timestamp, so the watermark advances.
    FakeMap(db).update({
        "shops": {},
        "guilds": {},
        "buildings": {},
        "last_updated": new_timestamp
    })
    assert_saved_state(
        ("NA", "NA"),
        ("NA", "NA", None),
        new_timestamp,
        {
            **complete_settings,
            "locations_last_updated_accepted": new_timestamp,
        },
    )


# noinspection PyMissingOrEmptyDocstring
def older_mover_snapshot_is_ignored(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    buildings = {
        "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
    }
    newer = "2026-01-02 12:01:00 UTC"
    older = "2026-01-02 12:00:00 UTC"
    FakeMap(db).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "C", "row": "3rd"}},
        "guilds": {"g": {"display": "Fresh Guild", "column": "D", "row": "4th"}},
        "buildings": buildings,
        "last_updated": newer,
    })
    # A delayed worker applies the snapshot scraped a minute earlier.
    FakeMap(db).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "X", "row": "9th"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": older,
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column`, Row FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("C", "3rd")
        assert conn.execute(
            "SELECT `Column`, Row FROM guilds WHERE Name = 'Fresh Guild'"
        ).fetchone() == ("D", "4th")
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_last_updated'"
        ).fetchone() == (newer,), "the watermark never moves back"
    finally:
        conn.close()
    # Movers from a newer snapshot without usable buildings don't advance the
    # complete-snapshot watermark, but a delayed complete snapshot that is
    # older than them still can't overwrite them.
    FakeMap(db).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "F", "row": "6th"}},
        "guilds": {"g": {"display": "Fresh Guild", "column": "G", "row": "7th"}},
        "last_updated": "2026-01-02 12:10:00 UTC",
    })
    FakeMap(db).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "Y", "row": "9th"}},
        "guilds": {"g": {"display": "Fresh Guild", "column": "Y", "row": "9th"}},
        "buildings": buildings,
        "last_updated": "2026-01-02 12:05:00 UTC",
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("F",)
        assert conn.execute(
            "SELECT `Column` FROM guilds WHERE Name = 'Fresh Guild'"
        ).fetchone() == ("G",)
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_last_updated'"
        ).fetchone() == (newer,), (
            "only a complete snapshot moves the cooldown watermark"
        )
    finally:
        conn.close()
    newer = "2026-01-02 12:10:00 UTC"

    # The same revision again (a replay) is still applied.
    FakeMap(db).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "E", "row": "5th"}},
        "guilds": {"g": {"display": "Fresh Guild", "column": "D", "row": "4th"}},
        "buildings": buildings,
        "last_updated": newer,
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("E",)
    finally:
        conn.close()

    # A snapshot with no usable timestamp can't be ordered against an applied
    # revision, so it can't reset the movers either.
    for undated in (None, "not a timestamp"):
        feed = {
            "shops": {"s": {"display": "Fresh Shop", "column": "Z", "row": "9th"}},
            "guilds": {"g": {"display": "Fresh Guild", "column": "Z", "row": "9th"}},
            "buildings": buildings,
        }
        if undated is not None:
            # noinspection PyTypeChecker
            feed["last_updated"] = undated
        FakeMap(db).update(feed)
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("E",)
        assert conn.execute(
            "SELECT `Column` FROM guilds WHERE Name = 'Fresh Guild'"
        ).fetchone() == ("D",)
    finally:
        conn.close()

    # A stored per-table revision stays a fence even if the local clock has
    # since jumped back so that it now looks too far in the future.
    ahead = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )
    earlier = (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "DELETE FROM settings WHERE setting_name = 'locations_last_updated'"
        )
        for setting in ("locations_shops_revision", "locations_guilds_revision"):
            conn.execute(
                "INSERT OR REPLACE INTO settings (setting_name, setting_value) VALUES "
                "(?, ?)",
                (setting, ahead),
            )
        conn.commit()
    finally:
        conn.close()
    FakeMap(db).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "Q", "row": "9th"}},
        "guilds": {"g": {"display": "Fresh Guild", "column": "Q", "row": "9th"}},
        "buildings": buildings,
        "last_updated": earlier,
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("E",), (
            "a revision from before a clock jump still fences older snapshots"
        )
    finally:
        conn.close()

    # With no applied revision yet, an undated snapshot still fills the tables.
    fresh = root / "fresh.db"
    make_database(fresh)
    FakeMap(fresh).update({
        "shops": {"s": {"display": "First Shop", "column": "B", "row": "2nd"}},
        "guilds": {},
        "buildings": buildings,
    })
    conn = sqlite3.connect(fresh)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'First Shop'"
        ).fetchone() == ("B",)
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def stale_mover_snapshots_preserve_coordinates_and_deadlines(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    app.clock = datetime(2026, 1, 2, 4)
    shared = "2026-01-02 03:20:00 UTC"
    newer = "2026-01-02 03:30:00 UTC"

    # noinspection PyMissingOrEmptyDocstring
    def snapshot(revision, col, deadline):
        return {
            "last_updated": revision,
            "shops": {"Known Shop": {"column": col, "row": "1st"}},
            "shops_next_update": deadline,
        }

    # noinspection PyMissingOrEmptyDocstring
    def assert_shop(col, deadline, revision):
        # noinspection PyShadowingNames
        with sqlite3.connect(db) as conn:
            assert conn.execute(
                "SELECT `Column`, Row, next_update FROM shops"
            ).fetchall() == [
                       (col, "1st", deadline),
                   ]
            settings = dict(conn.execute("SELECT * FROM settings"))
            assert settings["shops_move_deadline"] == deadline
            # A shops-only snapshot advances its own table revision and never
            # the shared watermark, which needs a complete snapshot.
            assert settings["locations_shops_revision"] == revision
            assert "locations_last_updated" not in settings

    app.update({**snapshot(shared, "A", "2026-01-02 09:40:00"), "guilds": {}})
    # A delayed snapshot scraped before the applied one keeps its stale
    # coordinates and deadline out of the table.
    app.update({
        **snapshot("2026-01-02 03:10:00 UTC", "B", "2026-01-02 04:40:00"),
        "guilds": {},
    })
    assert_shop("A", "2026-01-02 09:40:00", shared)

    app.update(snapshot(newer, "C", "2026-01-02 10:40:00"))
    assert_shop("C", "2026-01-02 10:40:00", newer)

    between = "2026-01-02 03:25:00 UTC"
    older = snapshot(between, "D", "2026-01-02 05:40:00")
    app.update(older)
    assert_shop("C", "2026-01-02 10:40:00", newer)
    # A stale shops section still can't reset the shops, but a newer guilds
    # section is applied (and fences its own table) on its own.
    app.update({**older, "guilds": {"Known Guild": {"column": "B", "row": "2nd"}}})
    assert_shop("C", "2026-01-02 10:40:00", newer)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT `Column`, Row FROM guilds").fetchall() == [
            ("B", "2nd")
        ]
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_guilds_revision'"
        ).fetchone() == (between,)


# noinspection PyMissingOrEmptyDocstring
def repeated_partial_snapshot_preserves_new_buildings(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    timestamp = "2026-01-02 00:00:00 UTC"
    buildings = {
        "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
    }
    partial = {"shops": {}, "buildings": buildings, "last_updated": timestamp}
    app.update(partial)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")
        conn.execute(
            "INSERT INTO guilds (Name, `Column`, Row) VALUES ('Known Guild', 'B', "
            "'2nd')"
        )

    app.update(partial)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT Name FROM banks ORDER BY Name").fetchall() == [
            ("Local Bank",),
            ("Server Bank",),
        ]
        assert dict(conn.execute("SELECT * FROM settings")) == {
            "locations_buildings_last_updated": timestamp,
            "locations_buildings_last_updated_accepted": timestamp,
            "locations_shops_revision": timestamp,
            "locations_shops_revision_accepted": timestamp,
            "shops_move_deadline": "",
        }

    app.update({**partial, "guilds": {"Known Guild": {"column": "C", "row": "3rd"}}})
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT Name FROM banks ORDER BY Name").fetchall() == [
            ("Local Bank",),
            ("Server Bank",),
        ]
        assert conn.execute(
            "SELECT `Column`, Row FROM guilds WHERE Name = 'Known Guild'"
        ).fetchone() == (
                   "C",
                   "3rd",
               )
        assert dict(conn.execute("SELECT * FROM settings")) == {
            "locations_buildings_last_updated": timestamp,
            "locations_buildings_last_updated_accepted": timestamp,
            "locations_last_updated": timestamp,
            "locations_last_updated_accepted": timestamp,
            "locations_guilds_revision": timestamp,
            "locations_guilds_revision_accepted": timestamp,
            "locations_shops_revision": timestamp,
            "locations_shops_revision_accepted": timestamp,
            "shops_move_deadline": "",
            "guilds_move_deadline": "",
        }


# noinspection PyMissingOrEmptyDocstring
def rollback_writer_invalidates_buildings_revision(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    snapshot = {
        "shops": {},
        "last_updated": "2026-01-02 00:00:00 UTC",
        "buildings": {
            "bank": {
                "kind": "bank",
                "name": "Current Bank",
                "column": "A",
                "row": "1st",
            }
        },
    }
    app.update(snapshot)

    # The older writer replaces the tables and updates the shared timestamp
    # without knowing about the separate revision for buildings.
    with sqlite3.connect(db) as conn:
        for statement in (
                "DELETE FROM banks",
                "DELETE FROM taverns",
                "DELETE FROM transits",
                "DELETE FROM userbuildings",
                "DELETE FROM placesofinterest",
        ):
            conn.execute(statement)
        conn.execute("INSERT INTO banks VALUES ('Rollback Bank', 'B', '2nd')")
        conn.execute(
            "INSERT INTO settings VALUES ('locations_last_updated', '2026-01-01 "
            "00:00:00 UTC')"
        )

    app.update(snapshot)
    assert_building_snapshot(db, ("Current Bank", "A", "1st"))


# noinspection PyMissingOrEmptyDocstring
def single_row_delete_keeps_buildings_revision(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    timestamp = "2026-01-02 00:00:00 UTC"
    snapshot = {
        "shops": {},
        "last_updated": timestamp,
        "buildings": {
            "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
        },
    }
    app.update(snapshot)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")

    # Merging duplicate sightings deletes single rows outside the snapshot
    # replacement. That alone must not invalidate the stored revision, or the
    # next same-revision refresh would replace the tables and drop the bank
    # learned in game since the first apply.
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO banks VALUES ('Duplicate Bank', 'B', '2nd')")
        conn.execute("DELETE FROM banks WHERE Name = 'Duplicate Bank'")

    app.update({
        **snapshot,
        "buildings": {
            "bank": {
                "kind": "bank",
                "name": "Other Bank",
                "column": "C",
                "row": "3rd",
            }
        },
    })
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT Name FROM banks ORDER BY Name").fetchall() == [
            ("Local Bank",),
            ("Server Bank",),
        ]
        assert (
                dict(conn.execute("SELECT * FROM settings"))[
                    "locations_buildings_last_updated"
                ]
                == timestamp
        )

    # Emptying a table is what a replacement, or an older writer, does, so it
    # must still invalidate the revision and let the next apply through.
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM banks")
    app.update(snapshot)
    assert_building_snapshot(db, ("Server Bank", "A", "1st"))


# noinspection PyMissingOrEmptyDocstring
def untrusted_timestamp_keeps_local_sightings(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, last_scraped, "
            "learned_at) "
            "VALUES ('Known Shop', 'C', '3rd', NULL, NULL, '2026-01-01 11:00:00')"
        )

    # The feed's timestamp cannot order the snapshot, so an in-game sighting
    # must survive it instead of being cleared as older than a value that
    # never passed.
    app.update({
        "shops": {"known": {"display": "Known Shop", "column": "NA", "row": "NA"}},
        "last_updated": "9999-01-01 00:00:00 UTC",
    })
    with sqlite3.connect(db) as conn:
        located = conn.execute(
            "SELECT `Column`, Row FROM shops WHERE Name = 'Known Shop'"
        ).fetchone()
    assert located == ("C", "3rd"), located


# noinspection PyMissingOrEmptyDocstring
def trigger_upgrade_keeps_the_applied_revision(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    timestamp = "2026-01-02 00:00:00 UTC"
    # A database from the previous build: the unconditional trigger, the
    # revision it applied, and a building discovered since.
    with sqlite3.connect(db) as conn:
        for statement in (
                "CREATE TRIGGER invalidate_building_revision_banks "
                "AFTER DELETE ON banks "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END",
                "CREATE TRIGGER invalidate_building_revision_taverns AFTER DELETE ON "
                "taverns "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END",
                "CREATE TRIGGER invalidate_building_revision_transits AFTER DELETE ON "
                "transits "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END",
                "CREATE TRIGGER invalidate_building_revision_userbuildings "
                "AFTER DELETE ON "
                "userbuildings "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END",
                "CREATE TRIGGER invalidate_building_revision_placesofinterest "
                "AFTER DELETE "
                "ON placesofinterest "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END",
        ):
            conn.execute(statement)
        conn.execute(
            "INSERT OR REPLACE INTO settings VALUES "
            "('locations_buildings_last_updated', ?)",
            (timestamp,),
        )
        conn.execute("INSERT INTO banks VALUES ('Applied Bank', 'A', '1st')")
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")

    # Migrating the trigger must not discard the revision: the same snapshot
    # has already been applied, so it must not replace the tables.
    app.update({
        "shops": {},
        "last_updated": timestamp,
        "buildings": {
            "bank": {
                "kind": "bank",
                "name": "Server Bank",
                "column": "A",
                "row": "1st",
            }
        },
    })
    with sqlite3.connect(db) as conn:
        names = conn.execute("SELECT Name FROM banks ORDER BY Name").fetchall()
        definition = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'invalidate_building_revision_banks'"
        ).fetchone()[0]
    assert names == [("Applied Bank",), ("Existing banks",), ("Local Bank",)], names
    assert "NOT EXISTS" in definition, definition


# noinspection PyMissingOrEmptyDocstring
def interrupted_trigger_upgrade_preserves_revision(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    timestamp = "2026-01-02 00:00:00 UTC"
    with sqlite3.connect(db) as conn:
        for table in BUILDING_TABLES:
            conn.execute(
                f"CREATE TRIGGER invalidate_building_revision_{table} "
                f"AFTER DELETE ON {table} "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END"
            )
        conn.execute(
            "INSERT INTO settings VALUES ('locations_buildings_last_updated', ?)",
            (timestamp,),
        )
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")

    # Kill the writer exactly when SQLite is about to recreate the first
    # dropped trigger. Reopening the file exercises journal recovery.
    probe = r"""
import ast, os, sqlite3, sys
source, db = sys.argv[1:]
tree = ast.parse(open(source, encoding="utf-8").read())
node = next(
    n
    for n in tree.body
    if isinstance(n, ast.FunctionDef)
    and n.name == "ensure_building_revision_triggers"
)
ns = {"sqlite3": sqlite3}
exec(compile(ast.Module(body=[node], type_ignores=[]), source, "exec"), ns)
conn = sqlite3.connect(db)
def interrupt(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_CREATE_TRIGGER:
        os._exit(73)
    return sqlite3.SQLITE_OK
conn.set_authorizer(interrupt)
ns["ensure_building_revision_triggers"](conn)
os._exit(74)
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(MAIN), str(db)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 73, (result.returncode, result.stderr)
    with sqlite3.connect(db) as conn:
        trigger = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'invalidate_building_revision_banks'"
        ).fetchone()
        assert trigger and "NOT EXISTS" not in trigger[0], trigger
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_buildings_last_updated'"
        ).fetchone() == (timestamp,)

    # Retry the upgrade through a normal sync with the same revision.
    FakeMap(db).update({
        "last_updated": timestamp,
        "buildings": {
            "bank": {
                "kind": "bank",
                "name": "Server Bank",
                "column": "A",
                "row": "1st",
            }
        },
    })
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT Name FROM banks WHERE Name = 'Local Bank'"
        ).fetchone() == ("Local Bank",)
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_buildings_last_updated'"
        ).fetchone() == (timestamp,)


# noinspection PyMissingOrEmptyDocstring
def trigger_upgrade_respects_outer_transaction(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    _, ns = load_update_method()
    migrate = ns["ensure_building_revision_triggers"]
    with sqlite3.connect(db) as conn:
        for table in BUILDING_TABLES:
            conn.execute(
                f"CREATE TRIGGER invalidate_building_revision_{table} "
                f"AFTER DELETE ON {table} "
                "BEGIN DELETE FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'; END"
            )
        conn.execute(
            "INSERT INTO settings VALUES ('locations_buildings_last_updated', 'known')"
        )
    with sqlite3.connect(db) as conn:
        conn.execute("BEGIN")
        conn.execute("INSERT INTO settings VALUES ('outer_write', 'pending')")
        conn.set_authorizer(
            lambda action, *_: (
                sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_CREATE_TRIGGER
                else sqlite3.SQLITE_OK
            )
        )
        try:
            migrate(conn)
            raise AssertionError("trigger creation should have been denied")
        except sqlite3.DatabaseError:
            pass
        finally:
            conn.set_authorizer(None)
        assert conn.in_transaction
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = 'outer_write'"
        ).fetchone() == ("pending",)
        assert (
                "NOT EXISTS"
                not in conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = "
            "'invalidate_building_revision_banks'"
        ).fetchone()[0]
        )
        conn.rollback()
    with sqlite3.connect(db) as conn:
        conn.execute("BEGIN")
        conn.execute("INSERT INTO settings VALUES ('outer_write', 'pending')")
        migrate(conn)
        assert conn.in_transaction
        assert (
                "NOT EXISTS"
                in conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = "
            "'invalidate_building_revision_banks'"
        ).fetchone()[0]
        )
        conn.rollback()
        assert (
                conn.execute(
                    "SELECT 1 FROM settings WHERE setting_name = 'outer_write'"
                ).fetchone()
                is None
        )
        assert (
                "NOT EXISTS"
                not in conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = "
            "'invalidate_building_revision_banks'"
        ).fetchone()[0]
        )
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_buildings_last_updated'"
        ).fetchone() == ("known",)


# noinspection PyMissingOrEmptyDocstring
def existing_trigger_is_migrated(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    timestamp = "2026-01-02 00:00:00 UTC"
    snapshot = {
        "shops": {},
        "last_updated": timestamp,
        "buildings": {
            "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
        },
    }
    # The previous build created this trigger with the unconditional body.
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TRIGGER invalidate_building_revision_banks AFTER DELETE ON banks "
            "BEGIN DELETE FROM settings "
            "WHERE setting_name = 'locations_buildings_last_updated'; END"
        )

    app.update(snapshot)
    with sqlite3.connect(db) as conn:
        definition = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'invalidate_building_revision_banks'"
        ).fetchone()[0]
        assert "NOT EXISTS" in definition, definition
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")
        conn.execute("INSERT INTO banks VALUES ('Duplicate Bank', 'B', '2nd')")
        conn.execute("DELETE FROM banks WHERE Name = 'Duplicate Bank'")

    app.update({
        **snapshot,
        "buildings": {
            "bank": {
                "kind": "bank",
                "name": "Other Bank",
                "column": "C",
                "row": "3rd",
            }
        },
    })
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT Name FROM banks ORDER BY Name").fetchall() == [
            ("Local Bank",),
            ("Server Bank",),
        ]


# noinspection PyMissingOrEmptyDocstring
def missing_timestamp_still_keeps_local_sightings(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, last_scraped, "
            "learned_at) "
            "VALUES ('Known Shop', 'C', '3rd', NULL, NULL, '2026-01-01 11:00:00')"
        )

    # No last_updated at all: the feed cannot be proven newer, so the sighting
    # must survive instead of being cleared by the NA entry.
    app.update({
        "shops": {"known": {"display": "Known Shop", "column": "NA", "row": "NA"}}
    })
    with sqlite3.connect(db) as conn:
        located = conn.execute(
            "SELECT `Column`, Row FROM shops WHERE Name = 'Known Shop'"
        ).fetchone()
    assert located == ("C", "3rd"), located


# noinspection PyMissingOrEmptyDocstring
def untrusted_timestamp_keeps_the_known_deadline(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    # A sighting whose move time is still ahead of this clock, with no feed
    # schedule to replace it.
    deadline = (datetime.now(timezone.utc) + timedelta(minutes=30)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, last_scraped, "
            "learned_at) "
            "VALUES ('Known Shop', 'C', '3rd', ?, NULL, '2026-01-01 11:00:00')",
            (deadline,),
        )

    # Restoring the coordinates must also restore the deadline it knows;
    # otherwise the sighting can never expire.
    app.update({
        "shops": {"known": {"display": "Known Shop", "column": "NA", "row": "NA"}}
    })
    with sqlite3.connect(db) as conn:
        kept = conn.execute(
            "SELECT `Column`, Row, next_update FROM shops WHERE Name = 'Known Shop'"
        ).fetchone()
    assert kept == ("C", "3rd", deadline), kept


# noinspection PyMissingOrEmptyDocstring
def untrusted_snapshot_does_not_replace_the_known_deadline(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    deadline = (datetime.now(timezone.utc) + timedelta(minutes=30)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, last_scraped, "
            "learned_at) "
            "VALUES ('Known Shop', 'C', '3rd', ?, NULL, '2026-01-01 11:00:00')",
            (deadline,),
        )

    # The snapshot cannot be ordered, so it is not authoritative about this
    # sighting - neither its coordinates nor its schedule.
    app.update({
        "shops": {"known": {"display": "Known Shop", "column": "NA", "row": "NA"}},
        "shops_next_update": "2099-01-01 00:00:00",
    })
    with sqlite3.connect(db) as conn:
        kept = conn.execute(
            "SELECT `Column`, Row, next_update FROM shops WHERE Name = 'Known Shop'"
        ).fetchone()
    assert kept == ("C", "3rd", deadline), kept


# noinspection PyMissingOrEmptyDocstring
def feed_only_row_is_not_restored(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    # No learned_at: this row came from an earlier feed, not an in-game sighting.
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row) VALUES ('Feed Shop', 'C', '3rd')"
        )

    app.update({
        "shops": {"feed": {"display": "Feed Shop", "column": "NA", "row": "NA"}},
        "last_updated": "9999-01-01 00:00:00 UTC",
    })
    with sqlite3.connect(db) as conn:
        located = conn.execute(
            "SELECT `Column`, Row FROM shops WHERE Name = 'Feed Shop'"
        ).fetchone()
    assert located == ("NA", "NA"), located


# noinspection PyMissingOrEmptyDocstring
def stale_sighting_is_expired_before_retention(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row, next_update, last_scraped, "
            "learned_at) "
            "VALUES ('Stale Shop', 'C', '3rd', '2026-01-01 00:00:00', NULL, '2025-12-31"
            " 00:00:00')"
        )

    # The move time has passed, so the pre-move coordinates are stale even
    # though the row carries a learned_at stamp.
    app.update({
        "shops": {"stale": {"display": "Stale Shop", "column": "NA", "row": "NA"}},
        "last_updated": "9999-01-01 00:00:00 UTC",
    })
    with sqlite3.connect(db) as conn:
        located = conn.execute(
            "SELECT `Column`, Row FROM shops WHERE Name = 'Stale Shop'"
        ).fetchone()
    assert located == ("NA", "NA"), located


# noinspection PyMissingOrEmptyDocstring
def corrected_building_revision_recovers_from_future_timestamp(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)

    # noinspection PyMissingOrEmptyDocstring
    def apply_bank(name, revision, **clock):
        app.update({
            "shops": {},
            "last_updated": revision,
            "buildings": {
                "bank": {"kind": "bank", "name": name, "column": "A", "row": "1st"}
            },
            **clock,
        })

    future = "9999-01-01 00:00:00 UTC"
    apply_bank("Future Bank", future)
    assert_building_snapshot(db, ("Future Bank", "A", "1st"))
    with sqlite3.connect(db) as conn:
        # Kept only as a replay marker; it never parses as a revision.
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_buildings_last_updated'"
        ).fetchone() == ("untrusted:" + future,)
        assert (
                conn.execute(
                    "SELECT * FROM settings WHERE setting_name = "
                    "'locations_last_updated'"
                ).fetchone()
                is None
        )
        # Simulate a future marker saved by an earlier build.
        conn.execute(
            "INSERT OR REPLACE INTO settings VALUES "
            "('locations_buildings_last_updated', ?)",
            (future,),
        )

    apply_bank(
        "Corrected Bank", "2026-01-02 00:00:00 UTC", _server_now="2026-01-02 00:01:00"
    )
    apply_bank("Older Bank", "2026-01-01 00:00:00 UTC")
    assert_building_snapshot(db, ("Corrected Bank", "A", "1st"))


# noinspection PyMissingOrEmptyDocstring
def missing_server_date_preserves_building_revision(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    app.clock = datetime(2026, 1, 1, 12, 10)

    # noinspection PyMissingOrEmptyDocstring,PyShadowingNames
    def apply_bank(name, revision, **clock):
        app.update({
            "last_updated": revision,
            "buildings": {
                "bank": {"kind": "bank", "name": name, "column": "A", "row": "1st"}
            },
            **clock,
        })

    apply_bank(
        "Fresh Bank", "2026-01-01 12:20:00 UTC", _server_now="2026-01-01 12:21:00"
    )
    for revision in ("2026-01-01 12:05:00 UTC", "2026-01-01 12:17:00 UTC", None):
        apply_bank("Delayed Bank", revision)
        assert_building_snapshot(db, ("Fresh Bank", "A", "1st"))
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")
    for revision in (None, "invalid", "2026-01-01 12:35:00 UTC"):
        apply_bank("Undated Bank", revision, _server_now="2026-01-01 12:22:00")
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT Name FROM banks ORDER BY Name").fetchall() == [
                ("Fresh Bank",),
                ("Local Bank",),
            ]
            assert dict(conn.execute("SELECT * FROM settings"))[
                       "locations_buildings_last_updated"
                   ] == "2026-01-01 12:20:00 UTC"
    app.clock = datetime(2026, 1, 1, 12, 22)
    apply_bank("New Bank", "2026-01-01 12:22:00 UTC")
    assert_building_snapshot(db, ("New Bank", "A", "1st"))


# noinspection PyMissingOrEmptyDocstring
def undated_buildings_respect_revision_across_clock_correction(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)

    # noinspection PyMissingOrEmptyDocstring,PyShadowingNames
    def apply_bank(name, server_now, **revision):
        app.update({
            "_server_now": server_now,
            "buildings": {
                "bank": {"kind": "bank", "name": name, "column": "A", "row": "1st"}
            },
            **revision,
        })

    apply_bank("Initial Bank", "2026-01-02 12:00:00")
    assert_building_snapshot(db, ("Initial Bank", "A", "1st"))
    accepted = "2026-01-02 12:05:00 UTC"
    apply_bank("Dated Bank", "2026-01-02 12:10:00", last_updated=accepted)
    for revision in (
            {},
            {"last_updated": "invalid"},
            {"last_updated": "2026-01-02 13:00:00 UTC"},
    ):
        apply_bank("Unordered Bank", "2026-01-02 12:15:00", **revision)
        assert_building_snapshot(db, ("Dated Bank", "A", "1st"))
        with sqlite3.connect(db) as conn:
            assert conn.execute(
                "SELECT setting_value FROM settings WHERE setting_name = "
                "'locations_buildings_last_updated'"
            ).fetchone() == (accepted,)

    # An older response Date cannot distinguish a delayed response from a
    # clock correction, so an accepted revision keeps fencing both responses.
    apply_bank("Undated Bank", "2026-01-02 10:00:00")
    apply_bank(
        "Older Bank", "2026-01-02 10:05:00", last_updated="2026-01-02 10:04:00 UTC"
    )
    assert_building_snapshot(db, ("Dated Bank", "A", "1st"))
    apply_bank(
        "New Bank", "2026-01-02 12:15:00", last_updated="2026-01-02 12:14:00 UTC"
    )
    assert_building_snapshot(db, ("New Bank", "A", "1st"))


# noinspection PyMissingOrEmptyDocstring
def replayed_future_snapshot_keeps_local_discoveries(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    snapshot = {
        "shops": {},
        "last_updated": "9999-01-01 00:00:00 UTC",
        "buildings": {
            "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
        },
    }
    app.update(snapshot)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO banks VALUES ('Local Bank', 'B', '2nd')")
    app.update(snapshot)
    with sqlite3.connect(db) as conn:
        banks = sorted(conn.execute("SELECT Name FROM banks").fetchall())
    assert banks == [("Local Bank",), ("Server Bank",)], banks


# noinspection PyMissingOrEmptyDocstring
def untrusted_revision_never_becomes_a_watermark(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)

    # noinspection PyMissingOrEmptyDocstring
    def apply_bank(name, revision):
        app.update({
            "shops": {},
            "last_updated": revision,
            "buildings": {
                "bank": {"kind": "bank", "name": name, "column": "A", "row": "1st"}
            },
        })

    # At 12:00 a snapshot dated 12:20 is beyond the skew allowance.
    # noinspection PyArgumentEqualDefault
    app.clock = datetime(2026, 1, 1, 12, 0, 0)
    apply_bank("Future Bank", "2026-01-01 12:20:00 UTC")
    # At 12:16 the stored 12:20 would be inside the allowance; a corrected
    # snapshot dated 12:16 must still replace it.
    # noinspection PyArgumentEqualDefault
    app.clock = datetime(2026, 1, 1, 12, 16, 0)
    apply_bank("Corrected Bank", "2026-01-01 12:16:00 UTC")
    assert_building_snapshot(db, ("Corrected Bank", "A", "1st"))


# noinspection PyMissingOrEmptyDocstring
def invalid_shared_timestamp_is_not_stored(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)

    # noinspection PyMissingOrEmptyDocstring
    def stored():
        with sqlite3.connect(db) as conn:
            row = conn.execute(
                "SELECT setting_value FROM settings WHERE setting_name = "
                "'locations_last_updated'"
            ).fetchone()
        return row[0] if row else None

    buildings = {
        "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
    }
    for bad in ("9999-01-01 00:00:00 UTC", "not a timestamp", 1767225600):
        app.update({
            "shops": {},
            "guilds": {},
            "buildings": buildings,
            "last_updated": bad
        })
        assert stored() is None, f"{bad!r} must not become the shared watermark"

    valid = "2026-01-02 00:00:00 UTC"
    app.update({
        "shops": {},
        "guilds": {},
        "buildings": buildings,
        "last_updated": valid
    })
    assert stored() == valid, (
        "a valid timestamp is still recorded for cooldown suppression"
    )


# noinspection PyMissingOrEmptyDocstring
def timestamp_advanced_ignores_invalid_baseline(_root: Path) -> None:
    ns = load_server_timestamp_helpers({})
    advanced = ns["_timestamp_advanced"]
    valid = "2026-01-02 00:00:00 UTC"
    # A valid stored watermark still suppresses an unchanged or older cooldown.
    assert not advanced(valid, valid)
    assert not advanced("2026-01-01 00:00:00 UTC", valid)
    assert advanced("2026-01-03 00:00:00 UTC", valid)
    # A future or malformed value stored by an earlier build can't block a
    # corrected snapshot.
    assert advanced(valid, "9999-01-01 00:00:00 UTC")
    assert advanced(valid, "garbage")
    # A missing server value is never fresh; a bad one can't prove "unchanged".
    assert not advanced(None, valid)
    assert advanced("9999-01-01 00:00:00 UTC", valid)
    # Unpadded fields would break the fixed-width ordering.
    assert ns["_parse_server_timestamp"]("2026-1-2 00:00:00 UTC") is None
    assert ns["_parse_server_timestamp"]("2026-01-02 0:00:00 UTC") is None
    # An unchanged malformed value is not progress, so a triggered scrape
    # keeps polling instead of applying the pre-trigger download.
    assert not advanced("garbage", "garbage")
    assert not advanced("9999-01-01 00:00:00 UTC", "9999-01-01 00:00:00 UTC")
    # Small clock skew still parses as valid.
    near = (datetime.now(timezone.utc) + timedelta(minutes=1)).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )
    assert ns["_parse_server_timestamp"](near) is not None


# noinspection PyMissingOrEmptyDocstring
def clock_step_does_not_drop_local_sightings(root: Path) -> None:
    for label, local_hour, learned_at, expected in (
            ("forward-step", 13, "12:05", "A"),
            ("slow-pc", 11, "11:05", "A"),
            ("older-on-both-clocks", 13, "11:55", "B"),
    ):
        db = root / f"{label}.db"
        make_database(db)
        with sqlite3.connect(db) as conn:
            conn.execute(
                "INSERT INTO shops (Name, `Column`, Row, learned_at) VALUES ('Known "
                "Shop', 'A', '1st', ?)",
                (f"2026-01-01 {learned_at}:00",),
            )
        app = FakeMap(db)
        app.clock = datetime(2026, 1, 1, local_hour, 10)
        app.update({
            "shops": {
                "shop": {"display": "Known Shop", "column": "B", "row": "2nd"}
            },
            "last_updated": "2026-01-01 12:00:00 UTC",
            "_server_now": "2026-01-01 12:10:00",
            "_local_at_server_now": f"2026-01-01 {local_hour}:10:00",
        })
        with sqlite3.connect(db) as conn:
            assert conn.execute(
                "SELECT `Column` FROM shops WHERE Name = 'Known Shop'"
            ).fetchone() == (expected,), label


# noinspection PyMissingOrEmptyDocstring
def incoming_revision_uses_response_clock(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)

    # noinspection PyMissingOrEmptyDocstring
    def apply(column, scraped, response_time):
        app.update({
            "shops": {
                "shop": {"display": "Clock Shop", "column": column, "row": "1st"}
            },
            "guilds": {},
            "buildings": {},
            "last_updated": f"2026-01-02 {scraped}:00 UTC",
            "_server_now": f"2026-01-02 {response_time}:00",
        })

    apply("A", "12:00", "12:30")
    apply("B", "12:25", "12:10")  # Future relative to this response, but not to 12:30.
    apply("C", "12:12", "12:13")  # Valid revision must still be accepted.
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Clock Shop'"
        ).fetchone() == ("C",)
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def first_date_cannot_invalidate_applied_revisions(root: Path) -> None:
    db = root / "map.db"
    make_database(db)
    app = FakeMap(db)
    app.clock = datetime(2026, 1, 1, 12, 10)

    # noinspection PyMissingOrEmptyDocstring
    def refresh(minute, column, bank, **clock):
        return app.update({
            "last_updated": f"2026-01-01 12:{minute:02}:00 UTC",
            "shops": {
                "shop": {"display": "Clock Shop", "column": column, "row": "2nd"}
            },
            "guilds": {},
            "buildings": {
                "bank": {
                    "kind": "bank",
                    "name": bank,
                    "column": column,
                    "row": "2nd",
                }
            },
            **clock,
        })

    assert refresh(10, "A", "Existing Bank") is True
    assert refresh(0, "B", "Stale Bank", _server_now="2026-01-01 12:00:00") is False
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Clock Shop'"
        ).fetchone() == ("A",)
        assert conn.execute("SELECT Name FROM banks").fetchall() == [("Existing Bank",)]
        assert dict(conn.execute("SELECT * FROM settings"))[
                   "locations_last_updated"
               ] == "2026-01-01 12:10:00 UTC"
    assert refresh(11, "C", "Fresh Bank", _server_now="2026-01-01 12:11:00") is True
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Clock Shop'"
        ).fetchone() == ("C",)
        assert conn.execute("SELECT Name FROM banks").fetchall() == [("Fresh Bank",)]
        assert dict(conn.execute("SELECT * FROM settings"))[
                   "locations_last_updated"
               ] == "2026-01-01 12:11:00 UTC"


def server_clock_judges_server_timestamps(root: Path) -> None:
    """Server timestamps are checked against the API's HTTP Date, not this PC."""
    ns: dict[str, Any] = load_server_timestamp_helpers({})
    server_now = ns["_response_server_now"]

    # noinspection PyMissingOrEmptyDocstring
    class Response:
        # noinspection PyShadowingNames
        def __init__(self, date=None, payload=None):
            self.headers = {} if date is None else {"Date": date}
            self._payload = payload

        # noinspection PyMissingOrEmptyDocstring
        def raise_for_status(self):
            pass

        # noinspection PyMissingOrEmptyDocstring
        def json(self):
            return self._payload

    # noinspection PyArgumentEqualDefault
    assert server_now(Response("Fri, 04 Dec 2026 17:42:00 GMT")) == datetime(
        2026, 12, 4, 17, 42, 0
    )
    for bad in (None, "", "not a date", "Fri, 04 Dec 2026 17:42:00"):
        assert server_now(Response(bad)) is None, bad
    assert server_now(object()) is None
    # A cached response keeps its original Date; its Age is added back.
    aged = Response("Fri, 04 Dec 2026 17:42:00 GMT")
    aged.headers["Age"] = "90"
    assert server_now(aged) == datetime(2026, 12, 4, 17, 43, 30)
    aged.headers["Age"] = "soon"
    # noinspection PyArgumentEqualDefault
    assert server_now(aged) == datetime(2026, 12, 4, 17, 42, 0), (
        "an unusable Age is ignored"
    )

    # locations.json keeps the response's server time; a feed can't set it.
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    fetch_nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
           and node.name in ("_fetch_locations_json", "_fetch_location_update_v2")
    ]
    assert len(fetch_nodes) == 2
    responses = []
    ns.update({
        "UPDATE_LOCATIONS_URL": "locations",
        "UPDATE_REFRESH_URL": "refresh",
        "REFRESH_POLL_INTERVAL_SECONDS": 0,
        "logging": logging,
        "time": __import__("time"),
        "requests": SimpleNamespace(
            get=lambda *a, **k: responses.pop(0),
            post=lambda *a, **k: responses.pop(0),
        ),
    })
    exec(compile(ast.Module(body=fetch_nodes, type_ignores=[]), str(MAIN), "exec"), ns)
    responses.append(
        Response(
            "Fri, 04 Dec 2026 17:42:00 GMT",
            {"last_updated": "x", "_server_now": "1999-01-01 00:00:00"},
        )
    )
    fetched = ns["_fetch_locations_json"](5)
    assert fetched["_server_now"] == "2026-12-04 17:42:00", fetched
    # noinspection PyArgumentEqualDefault
    responses.append(
        Response(None, {"last_updated": "x", "_server_now": "2099-01-01 00:00:00"})
    )
    assert "_server_now" not in ns["_fetch_locations_json"](5), (
        "a feed-supplied server time is dropped"
    )

    # A cached GET has an older Date than the POST. Neither an older valid
    # revision nor one that is ahead of its own Date means the scrape landed.
    post_date = "Fri, 04 Dec 2026 12:10:00 GMT"
    old_date = "Fri, 04 Dec 2026 12:00:00 GMT"
    advanced = "2026-12-04 12:11:00 UTC"
    responses.extend([
        Response(
            post_date,
            {"last_updated": "2026-12-04 12:10:00 UTC", "status": "triggered"},
        ),
        Response(old_date, {"last_updated": "2026-12-04 12:00:00 UTC"}),
        Response(old_date, {"last_updated": advanced}),
        Response("Fri, 04 Dec 2026 12:11:00 GMT", {"last_updated": advanced}),
    ])
    assert ns["_fetch_location_update_v2"](5, "", 30)["last_updated"] == advanced
    assert not responses, "poll until a newer, valid GET revision arrives"

    # The PC is an hour slow and the POST has no Date. An older GET dated
    # after the baseline still must not end polling.
    real_datetime, real_time = ns["datetime"], ns["time"]
    ns["datetime"] = frozen_datetime(datetime(2026, 12, 4, 11, 10))
    try:
        # noinspection PyArgumentEqualDefault
        responses.extend([
            Response(
                None,
                {"last_updated": "2026-12-04 12:10:00 UTC", "status": "triggered"},
            ),
            Response(
                "Fri, 04 Dec 2026 12:11:00 GMT",
                {"last_updated": "2026-12-04 12:00:00 UTC"},
            ),
            Response("Fri, 04 Dec 2026 12:11:00 GMT", {"last_updated": advanced}),
        ])
        assert ns["_fetch_location_update_v2"](5, "", 30)["last_updated"] == advanced
        assert not responses

        # Without a usable GET clock, a newer-looking value can't end
        # polling early. The timeout still returns the last downloaded data.
        ticks = iter((0, 1, 2))
        ns["time"] = SimpleNamespace(
            monotonic=lambda: next(ticks), sleep=lambda _: None
        )
        fallback = "2026-12-04 11:02:00 UTC"
        # noinspection PyArgumentEqualDefault
        responses.extend([
            Response(
                None,
                {"last_updated": "2026-12-04 11:00:00 UTC", "status": "triggered"},
            ),
            Response(None, {"last_updated": "2026-12-04 11:01:00 UTC"}),
            Response(None, {"last_updated": fallback}),
        ])
        assert ns["_fetch_location_update_v2"](5, "", 2)["last_updated"] == fallback
        assert not responses
    finally:
        ns["datetime"], ns["time"] = real_datetime, real_time

    # The local clock is read when the request leaves, not after the body is
    # decoded, so response delay can't push the local-sighting cutoff later.
    real_datetime = ns["datetime"]
    sent = {"done": False}

    # noinspection PyMissingOrEmptyDocstring
    class SlowClock(real_datetime):
        # noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
        @classmethod
        def now(cls, tz=None):
            # noinspection PyArgumentEqualDefault
            moment = datetime(2026, 12, 4, 17, 42, 0, tzinfo=timezone.utc)
            return moment + timedelta(seconds=10) if sent["done"] else moment

    # noinspection PyMissingOrEmptyDocstring
    def slow_get(*_a, **_k):
        sent["done"] = True
        return Response("Fri, 04 Dec 2026 17:42:01 GMT", {"last_updated": "x"})

    ns["datetime"], ns["requests"] = SlowClock, SimpleNamespace(get=slow_get)
    try:
        fetched = ns["_fetch_locations_json"](5)
    finally:
        ns["datetime"] = real_datetime
        ns["requests"] = SimpleNamespace(
            get=lambda *a, **k: responses.pop(0), post=lambda *a, **k: responses.pop(0)
        )
    assert fetched["_local_at_server_now"] == "2026-12-04 17:42:00", fetched
    assert ns["_snapshot_clock_offset"](fetched) == timedelta(seconds=1), (
        "delay never makes the offset negative"
    )

    # A PC clock an hour slow would call this cooldown value "in the future"
    # and treat it as untrusted; the server's Date says it is current, so it
    # is ordered normally (newer than local, so it is fetched).
    hour_ahead = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)
    server_value = hour_ahead.strftime("%Y-%m-%d %H:%M:%S UTC")
    older_local = (hour_ahead - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S UTC")
    date_header = email.utils.format_datetime(
        hour_ahead.replace(tzinfo=timezone.utc), usegmt=True
    )
    assert ns["_parse_server_timestamp"](server_value) is None, (
        "the local clock would reject it"
    )
    assert (
            ns["_parse_server_timestamp"](
                server_value,
                server_now(Response(date_header))
            )
            is not None
    )
    responses.extend([
        Response(date_header, {"status": "cooldown", "last_updated": older_local}),
    ])
    assert ns["_fetch_location_update_v2"](5, "", 0, server_value) is False, (
        "an older cooldown value is still recognised as older under server time"
    )
    assert not responses

    # The database writer uses the snapshot's server time: with this PC an
    # hour slow, a fresh snapshot still becomes the watermark.
    db = root / "server-clock.db"
    make_database(db)
    buildings = {
        "bank": {"kind": "bank", "name": "Server Bank", "column": "A", "row": "1st"}
    }
    FakeMap(db).update({
        "shops": {"s": {"display": "Clock Shop", "column": "C", "row": "3rd"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": server_value,
        "_server_now": hour_ahead.strftime("%Y-%m-%d %H:%M:%S"),
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_last_updated'"
        ).fetchone() == (server_value,), (
            "server time, not the slow PC clock, validates the snapshot"
        )
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Clock Shop'"
        ).fetchone() == ("C",)
    finally:
        conn.close()

    # A sighting made after the scrape keeps its square even though this PC's
    # clock (an hour slow) stamped it earlier than the server's last_updated.
    # The trusted snapshot still supplies the replacement move deadline.
    pc_now = hour_ahead - timedelta(hours=1)
    later_server = (hour_ahead + timedelta(minutes=20)).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )
    known_deadline = (pc_now + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    feed_deadline = (pc_now + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "UPDATE shops SET `Column` = 'K', Row = '7th', learned_at = ?, next_update "
            "= ? WHERE Name = 'Clock Shop'",
            (
                (pc_now + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"),
                known_deadline,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    FakeMap(db).update({
        "shops": {"s": {"display": "Clock Shop", "column": "NA", "row": "NA"}},
        "guilds": {},
        "shops_next_update": feed_deadline,
        "buildings": buildings,
        "last_updated": later_server,
        "_server_now": (hour_ahead + timedelta(minutes=40)).strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
        "_local_at_server_now": (pc_now + timedelta(minutes=40)).strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column`, Row, next_update FROM shops WHERE Name = 'Clock Shop'"
        ).fetchone() == ("K", "7th", feed_deadline), (
            "a newer sighting survives a slow PC clock and uses the trusted feed "
            "deadline"
        )
    finally:
        conn.close()

    # A revision that really is in the future (a bad bot clock) stops
    # fencing once the server's own time shows it is ahead.
    conn = sqlite3.connect(db)
    try:
        far = (hour_ahead + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S UTC")
        conn.execute(
            "DELETE FROM settings WHERE setting_name = 'locations_last_updated'"
        )
        for setting in ("locations_shops_revision", "locations_guilds_revision"):
            conn.execute(
                "INSERT OR REPLACE INTO settings (setting_name, setting_value) VALUES "
                "(?, ?)",
                (setting, far),
            )
        conn.commit()
    finally:
        conn.close()
    corrected = (hour_ahead + timedelta(minutes=50)).strftime("%Y-%m-%d %H:%M:%S UTC")
    FakeMap(db).update({
        "shops": {"s": {"display": "Clock Shop", "column": "M", "row": "8th"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": corrected,
        "_server_now": (hour_ahead + timedelta(minutes=51)).strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    })
    conn = sqlite3.connect(db)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Clock Shop'"
        ).fetchone() == ("M",), (
            "a corrected snapshot replaces data fenced by a future revision"
        )
    finally:
        conn.close()

    # A delayed response carries an older Date than the one that accepted the
    # stored revisions. It must not call those revisions future-dated and
    # replace newer mover rows with its older snapshot.
    delayed = root / "delayed-clock.db"
    make_database(delayed)
    newer_date = hour_ahead + timedelta(minutes=10)
    FakeMap(delayed).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "F", "row": "5th"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": newer_date.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "_server_now": newer_date.strftime("%Y-%m-%d %H:%M:%S"),
    })
    FakeMap(delayed).update({
        "shops": {"s": {"display": "Fresh Shop", "column": "D", "row": "4th"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": hour_ahead.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "_server_now": hour_ahead.strftime("%Y-%m-%d %H:%M:%S"),
    })
    conn = sqlite3.connect(delayed)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("F",), "a delayed, older response does not replace newer rows"
        assert conn.execute(
            "SELECT setting_value FROM settings WHERE setting_name = "
            "'locations_server_now_seen'"
        ).fetchone() == (newer_date.strftime("%Y-%m-%d %H:%M:%S"),), (
            "the latest server time is kept"
        )
    finally:
        conn.close()

    # A large gap still doesn't prove a reset. Nor can a delayed response
    # borrow the newer clock to validate a revision ahead of its own Date.
    long_delayed = newer_date - timedelta(minutes=75)
    future_for_response = newer_date + timedelta(minutes=2)
    for date, revision in (
            (long_delayed, long_delayed),
            (hour_ahead, future_for_response),
    ):
        accepted = FakeMap(delayed).update({
            "shops": {"s": {"display": "Fresh Shop", "column": "H", "row": "7th"}},
            "guilds": {},
            "buildings": {"bank": {**buildings["bank"], "name": "Delayed Bank"}},
            "last_updated": revision.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "_server_now": date.strftime("%Y-%m-%d %H:%M:%S"),
        })
        assert accepted is False
        with sqlite3.connect(delayed) as conn:
            assert conn.execute(
                "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
            ).fetchone() == ("F",)
            assert conn.execute("SELECT Name FROM banks").fetchall() == [
                ("Server Bank",)
            ]
            settings = dict(conn.execute("SELECT * FROM settings"))
            assert settings["locations_server_now_seen"] == newer_date.strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            for key in (
                    "locations_last_updated",
                    "locations_shops_revision",
                    "locations_buildings_last_updated",
            ):
                assert settings[key] == newer_date.strftime("%Y-%m-%d %H:%M:%S UTC")

    # A fresh scrape from the corrected clock is safe once it passes the
    # pre-reset revisions; no client-side reset is needed.
    recovered = newer_date + timedelta(seconds=1)
    assert (
            FakeMap(delayed).update({
                "shops": {"s": {"display": "Fresh Shop", "column": "R", "row": "2nd"}},
                "guilds": {},
                "buildings": {"bank": {**buildings["bank"], "name": "Recovered Bank"}},
                "last_updated": recovered.strftime("%Y-%m-%d %H:%M:%S UTC"),
                "_server_now": recovered.strftime("%Y-%m-%d %H:%M:%S"),
            })
            is True
    )
    with sqlite3.connect(delayed) as conn:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Fresh Shop'"
        ).fetchone() == ("R",)
        assert conn.execute("SELECT Name FROM banks").fetchall() == [
            ("Recovered Bank",)
        ]
        assert dict(conn.execute("SELECT * FROM settings"))[
                   "locations_last_updated"
               ] == (recovered.strftime("%Y-%m-%d %H:%M:%S UTC"))

    # Upgrading from a build with only the shared watermark: an older
    # snapshot is still ignored and a newer one applied, under server time.
    legacy = root / "legacy-clock.db"
    make_database(legacy)
    watermark = (hour_ahead - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S UTC")
    conn = sqlite3.connect(legacy)
    try:
        conn.execute(
            "INSERT INTO shops (Name, `Column`, Row) VALUES ('Legacy Shop', 'L', '1st')"
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings (setting_name, setting_value) VALUES "
            "('locations_last_updated', ?)",
            (watermark,),
        )
        conn.commit()
    finally:
        conn.close()
    server_stamp = hour_ahead.strftime("%Y-%m-%d %H:%M:%S")
    FakeMap(legacy).update({
        "shops": {"s": {"display": "Legacy Shop", "column": "O", "row": "9th"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": (hour_ahead - timedelta(minutes=20)).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        ),
        "_server_now": server_stamp,
    })
    conn = sqlite3.connect(legacy)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Legacy Shop'"
        ).fetchone() == ("L",)
    finally:
        conn.close()
    FakeMap(legacy).update({
        "shops": {"s": {"display": "Legacy Shop", "column": "N", "row": "2nd"}},
        "guilds": {},
        "buildings": buildings,
        "last_updated": server_value,
        "_server_now": server_stamp,
    })
    conn = sqlite3.connect(legacy)
    try:
        assert conn.execute(
            "SELECT `Column` FROM shops WHERE Name = 'Legacy Shop'"
        ).fetchone() == ("N",)
    finally:
        conn.close()


def startup_close_waits_for_worker(_root: Path) -> None:
    """Keep the window alive until the background update finishes."""
    if not _qt_widgets():
        raise AssertionError("Qt is required for the startup shutdown check")
    # Qt can abort the process if a live child QThread is destroyed.
    probe = """
import runpy
import sys
from threading import Event
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QMainWindow

app_class = runpy.run_path(sys.argv[1])["RBCCommunityMap"]
entered = Event()
release = Event()
interrupted = []

class SlowWorker(QObject):
    finished = Signal(bool, str)

    def __init__(self, app):
        super().__init__()

    @Slot()
    def run(self):
        entered.set()
        assert release.wait(5), "test never released the worker"
        interrupted.append(QThread.currentThread().isInterruptionRequested())
        self.finished.emit(False, "Canceled")

class Window(app_class):
    def __init__(self):
        QMainWindow.__init__(self)

    def _set_status(self, message):
        pass

app_class._start_startup_update.__globals__["StartupUpdateWorker"] = SlowWorker
app = QApplication([])
window = Window()
window.show()
window._start_startup_update()
assert entered.wait(5), "startup worker did not run"
assert not window.close(), "closing must wait for the worker"
assert window.isVisible(), "the last window must keep the event loop alive"
QTimer.singleShot(0, release.set)
QTimer.singleShot(6000, app.quit)
assert app.exec() == 0
assert interrupted == [True]
assert window.startup_thread is None and not window.isVisible()
"""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [sys.executable, "-c", probe, str(MAIN)],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, (
        f"shutdown check exited {result.returncode}: {result.stderr}"
    )


# noinspection PyShadowingNames
def run_case(name, case) -> None:
    """Run one scenario in a fresh directory and report its name."""
    temp = tempfile.mkdtemp()
    try:
        case(Path(temp))
    finally:
        gc.collect()
        shutil.rmtree(temp, ignore_errors=True)
    print(f"ok   {name}")


for case in (
        shops_remain_available_without_coordinates,
        shop_viewer_displays_unknown_coordinates_as_blank,
        malformed_payload_is_reported,
        partial_mover_snapshot_preserves_missing_data,
        older_mover_snapshot_is_ignored,
        stale_mover_snapshots_preserve_coordinates_and_deadlines,
        repeated_partial_snapshot_preserves_new_buildings,
        rollback_writer_invalidates_buildings_revision,
        single_row_delete_keeps_buildings_revision,
        untrusted_timestamp_keeps_local_sightings,
        existing_trigger_is_migrated,
        trigger_upgrade_keeps_the_applied_revision,
        interrupted_trigger_upgrade_preserves_revision,
        trigger_upgrade_respects_outer_transaction,
        missing_timestamp_still_keeps_local_sightings,
        untrusted_timestamp_keeps_the_known_deadline,
        untrusted_snapshot_does_not_replace_the_known_deadline,
        feed_only_row_is_not_restored,
        stale_sighting_is_expired_before_retention,
        corrected_building_revision_recovers_from_future_timestamp,
        missing_server_date_preserves_building_revision,
        undated_buildings_respect_revision_across_clock_correction,
        replayed_future_snapshot_keeps_local_discoveries,
        untrusted_revision_never_becomes_a_watermark,
        invalid_shared_timestamp_is_not_stored,
        timestamp_advanced_ignores_invalid_baseline,
        incoming_revision_uses_response_clock,
        server_clock_judges_server_timestamps,
        clock_step_does_not_drop_local_sightings,
        first_date_cannot_invalidate_applied_revisions,
        startup_close_waits_for_worker,
        manual_update_reports_database_failure,
        refresh_reports_refused_revisions,
        refused_refresh_populates_destination_choices,
        recent_destinations_retry_after_read_failure,
        destination_save_respects_map_generation,
        recent_destinations_retry_with_qt,
        startup_worker_reports_database_failure,
        missing_buildings_preserves_local_data,
        empty_buildings_preserves_local_data,
        shop_only_buildings_preserve_local_data,
        mixed_valid_and_malformed_preserves_local_data,
        unusable_buildings_do_not_advance_watermark,
        snapshot_handles_non_building_entries,
        valid_buildings_replace_snapshot,
):
    run_case(case.__name__, case)

run_case(
    "transit_names_are_canonical_and_unique", transit_names_are_canonical_and_unique
)

dialog_stops_before_success_path()
print("ok   dialog_stops_before_success_path")

print("all update-database checks passed")
