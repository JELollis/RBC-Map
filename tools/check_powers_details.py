"""Check that power selection fills values without repeating field captions."""

from __future__ import annotations

from typing import Any
import ast
import logging
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock
from entry_point import main_path

if TYPE_CHECKING:
    # At runtime _bind_qt imports these only after the offscreen probe succeeds.
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QLabel,
        QListWidgetItem,
        QPushButton,
        QTextEdit,
        QVBoxLayout,
    )

MAIN = main_path()

_QT_WIDGET_NAMES = (
    "QApplication",
    "QDialog",
    "QHBoxLayout",
    "QLabel",
    "QListWidget",
    "QListWidgetItem",
    "QPushButton",
    "QTextEdit",
    "QVBoxLayout",
)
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


def _bind_qt() -> bool:
    try:
        from PySide6 import QtCore, QtWidgets
    except (ImportError, OSError) as exc:
        print(f"Qt import failed: {exc}")
        return False
    globals().update(
        Qt=QtCore.Qt, **{name: getattr(QtWidgets, name) for name in _QT_WIDGET_NAMES}
    )
    return True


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


def _ensure_qt() -> bool:
    """Use Qt when it works; on CI, provision native libs and re-verify."""
    if _probe_qt() and _bind_qt():
        return True
    if not os.environ.get("CI") or not _provision_qt_native_libs():
        return False
    return _probe_qt() and _bind_qt()


def check_destinations(tree: ast.Module) -> None:
    """Exercise power navigation and a concurrent change to the guild location."""
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(
            """
                        CREATE TABLE destinations (id INTEGER PRIMARY KEY, character_id,
                        col, row, timestamp);
                        CREATE TABLE recent_destinations (id INTEGER PRIMARY KEY,
                        character_id, col, row, timestamp);
                    """
        )
        namespace = dict(
            DB_PATH=None,
            sqlite3=SimpleNamespace(connect=lambda _: db, Error=sqlite3.Error),
            logging=logging,
            QMessageBox=Mock(),
            MAP_DATA_LOCK=threading.Lock(),
        )

        def bind(class_name, *names):
            """Bind selected application methods to the test instance."""
            methods = [
                node
                for node in classes[class_name].body
                if getattr(node, "name", None) in names
            ]
            assert len(methods) == len(names)
            exec(
                compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"),
                namespace,
            )
            return type(class_name, (), {name: namespace[name] for name in names})()

        window = bind(
            "RBCCommunityMap",
            "set_map_destination",
            "save_to_recent_destinations",
            "load_last_destination_for_character",
            "get_current_destination",
            "calculate_ap_cost",
        )
        window.selected_character = {"id": 2}
        window.update_minimap = Mock()
        window.expire_moved_locations_now = (
            Mock()
        )  # every guild save applies passed moves first
        window.selected_route_label, window.manual_route_selection = (
            "Transit Route",
            True,
        )
        window.guilds_coordinates = {
            "Empaths Guild 1": (135, 109),
            "Peacekeepers Mission 1": (119, 135),
            "Peacekeepers Mission 2": (83, 67),
        }
        window.column_start, window.row_start, window.zoom_level = 118, 134, 3
        window.columns, window.rows = (
            {"Emerald": 118, "Unicorn": 82},
            {"67th": 134, "33rd": 66},
        )
        panel = bind(
            "PowersDialog",
            "_resolve_destination_for_power",
            "_enable_nearest_peacekeeper_mission",
            "_configure_destination_button",
            "set_destination",
        )
        panel.parent = window
        panel.character_x, panel.character_y = 82, 66
        panel.set_destination_button = QPushButton()

        # noinspection PyProtectedMember
        panel._resolve_destination_for_power("Locate 1", "Empaths Guild 1")
        panel.set_destination()
        assert window.destination == (135, 109)
        assert (window.manual_route_selection, window.selected_route_label) == (
            False,
            None
        )
        assert db.execute(
            "SELECT character_id, col, row FROM recent_destinations"
        ).fetchall() == [(2, 135, 109)]
        window.update_minimap.assert_called_once()

        # A commit between the guild lookup and destination write must leave
        # the previously saved route in place and report failure.
        setter = window.set_map_destination

        def commit_during_save(*args, **kwargs):
            """Simulate a map revision arriving between lookup and save."""
            window._map_data_generation = 1
            return setter(*args, **kwargs)

        window.guilds_coordinates["Empaths Guild 1"] = (136, 110)
        window.set_map_destination = commit_during_save
        # noinspection PyUnresolvedReferences
        namespace["QMessageBox"].reset_mock()
        panel.set_destination()
        assert window.destination == (135, 109)
        # noinspection PyUnresolvedReferences
        namespace["QMessageBox"].warning.assert_called_once()
        # noinspection PyUnresolvedReferences
        namespace["QMessageBox"].information.assert_not_called()
        window.set_map_destination = setter

        # noinspection PyProtectedMember
        panel._resolve_destination_for_power("Battle Cloak", None)
        panel.set_destination()
        assert window.destination == (83, 67), (
            "panning must not affect the nearest mission"
        )
        db.execute("UPDATE destinations SET timestamp = '2026-01-01 00:00:00'")
        assert window.get_current_destination(2) == (83, 67)
        window.destination = None
        window.load_last_destination_for_character(2)
        assert window.destination == (83, 67)
        window.guilds_coordinates.clear()
        # noinspection PyProtectedMember
        panel._resolve_destination_for_power("Battle Cloak", None)
        assert (
                panel.set_destination_button.property(
                    "guild"
                ) == "Peacekeepers Mission 2"
        )
        assert panel.set_destination_button.property("Column") == 83
        assert panel.set_destination_button.property("Row") == 67


def main() -> None:
    """Run the powers details regression checks."""
    if not _ensure_qt():
        message = "powers details checks skipped: Qt unavailable"
        if os.environ.get("CI"):
            raise SystemExit(f"{message} (CI requires Qt; install native Qt libraries)")
        print(message)
        return
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    dialog = next(
        node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "PowersDialog"
    )
    names = {"_build_ui", "_create_labeled_field", "load_power_info"}
    methods = [
        node
        for node in dialog.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    namespace: dict[str, Any] = {**globals(), "T": object}
    exec(
        compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace
    )

    class TestPanel(QDialog):
        """Render the extracted dialog methods against a temporary powers table."""

        db_connection: sqlite3.Connection
        _resolve_destination_for_power: Mock
        details_panel: QVBoxLayout
        power_name_label: QLabel
        guild_label: QLabel
        cost_label: QLabel
        quest_info_text: QTextEdit
        skill_info_text: QTextEdit

        _build_ui = namespace["_build_ui"]
        _create_labeled_field = namespace["_create_labeled_field"]
        load_power_info = namespace["load_power_info"]

        def set_destination(self):
            """Fail if displaying a power unexpectedly changes the route."""
            raise AssertionError("the rendering test must not set a destination")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE powers (name, guild, cost, quest_info, skill_info)")
        conn.executemany(
            "INSERT INTO powers VALUES (?, ?, ?, ?, ?)",
            [
                ("Power A", "Guild A", 0, "Quest", "Skill"),
                ("Power B", None, None, None, None),
            ],
        )
        panel = TestPanel()
        panel.db_connection = conn
        panel._resolve_destination_for_power = Mock()
        # noinspection PyProtectedMember
        panel._build_ui()
        widgets = []
        for index in range(panel.details_panel.count()):
            item = panel.details_panel.itemAt(index)
            assert item is not None
            widgets.append(item.widget())
        captions = (
            ("<b>Power:</b>", panel.power_name_label),
            ("<b>Guild:</b>", panel.guild_label),
            ("<b>Cost:</b>", panel.cost_label),
        )
        for caption, value_widget in captions:
            matches = [
                i
                for i, widget in enumerate(widgets)
                if isinstance(widget, QLabel) and widget.text() == caption
            ]
            assert len(matches) == 1, caption
            assert widgets[matches[0] + 1] is value_widget, caption

        for name, guild, cost, quest, skill in (
                ("Power A", "Guild A", "0 coins", "Quest", "Skill"),
                ("Power B", "Unknown", "Unknown", "None", "None"),
        ):
            panel.load_power_info(QListWidgetItem(name))
            assert panel.power_name_label.text() == name
            assert panel.guild_label.text() == guild
            assert panel.cost_label.text() == cost
            assert panel.quest_info_text.toPlainText() == quest
            assert panel.skill_info_text.toPlainText() == skill
        # noinspection PyProtectedMember
        panel._resolve_destination_for_power.assert_called_with("Power B", None)
        panel.close()
    app.processEvents()
    check_destinations(tree)
    print("powers details checks passed")


if __name__ == "__main__":
    main()
