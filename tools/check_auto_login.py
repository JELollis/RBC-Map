"""Regression checks for cookie rejection and default-character login paths."""

from __future__ import annotations

from typing import Any
import ast
import json
import logging
import shutil
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from entry_point import main_path, module_assignments

ROOT = Path(__file__).resolve().parent.parent
MAIN = main_path()


def class_method(tree: ast.Module, name: str) -> ast.FunctionDef:
    """Find a method in the parsed application without importing the GUI."""
    cls = next(
        node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "RBCCommunityMap"
    )
    assert isinstance(cls, ast.ClassDef)
    matches = [
        node
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    assert len(matches) == 1, f"expected one {name} method"
    # noinspection PyTypeChecker
    return matches[0]


def check_rejected_cookie_queues_password(tree: ast.Module) -> None:
    """Fall back to password login after a rejected session cookie."""
    method = class_method(tree, "_handle_cookie_login_page")
    namespace: dict[str, Any] = {"logging": logging}
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )

    calls: list[str] = []
    fake = type("FakeWindow", (), {})()
    fake._pending_cookie_request_id = 4
    fake._pending_cookie_character = "Alice"
    fake._queue_password_login = lambda name: calls.append(f"queue:{name}")
    fake.login_selected_character = lambda: calls.append("login")

    namespace["_handle_cookie_login_page"](fake, 4, "Alice", True)
    assert calls == ["queue:Alice", "login"]
    # noinspection PyProtectedMember
    assert fake._pending_cookie_request_id is None
    # noinspection PyProtectedMember
    assert fake._pending_cookie_character is None

    calls.clear()
    fake._pending_cookie_request_id = 5
    fake._pending_cookie_character = "Alice"
    namespace["_handle_cookie_login_page"](fake, 4, "Alice", True)
    assert calls == [], "stale cookie-page callbacks must not start another login"


def check_password_login_clears_pending_cookie(tree: ast.Module) -> None:
    """Queueing a password login must invalidate a pending cookie check so a
    stale callback cannot clobber the newer login attempt."""
    methods = [
        class_method(tree, "_queue_password_login"),
        class_method(tree, "_handle_cookie_login_page"),
    ]
    namespace: dict[str, Any] = {"logging": logging}
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace
    )

    calls: list[str] = []
    fake = type("FakeWindow", (), {})()
    fake._login_request_id = 4
    fake.pending_login = False
    fake._pending_login_character = None
    fake._login_retry_count = 0
    fake._pending_cookie_character = "Alice"
    fake._pending_cookie_request_id = 4
    fake.login_selected_character = lambda: calls.append("login")
    fake._queue_password_login = lambda name: namespace["_queue_password_login"](
        fake, name
    )

    # Bob's password login is queued while Alice's cookie check is pending.
    namespace["_queue_password_login"](fake, "Bob")
    # noinspection PyProtectedMember
    assert fake._pending_cookie_character is None
    # noinspection PyProtectedMember
    assert fake._pending_cookie_request_id is None
    # Alice's stale cookie-page callback then arrives.
    namespace["_handle_cookie_login_page"](fake, 4, "Alice", True)

    # noinspection PyProtectedMember
    assert fake._pending_login_character == "Bob"
    assert fake.pending_login is True
    assert calls == [], "stale cookie callback must not start another login"


def check_password_change_and_default_paths(tree: ast.Module) -> None:
    """Verify credential cleanup and selection of the default character."""
    modify_source = ast.unparse(class_method(tree, "modify_character"))
    assert "active_cookie" in modify_source
    assert "delete_secret" in modify_source
    assert "COOKIE_SECRET_NAMESPACE" in modify_source

    default_source = ast.unparse(class_method(tree, "set_default_character"))
    assert "_queue_password_login" in default_source
    assert "switch_to_character" in default_source


def check_login_detector_matches_injector(tree: ast.Module) -> None:
    """Keep cookie detection and credential injection on the same finder."""
    for method in ("on_webview_load_finished", "login_selected_character"):
        source = ast.unparse(class_method(tree, method))
        assert "LOGIN_FORM_FINDER_JS" in source, (
            f"{method} must share the login form finder"
        )


def check_login_finder_behavior(tree: ast.Module) -> None:
    """Execute the application's generated JavaScript against synthetic forms."""
    node_executable = shutil.which("node")
    if node_executable is None:
        raise SystemExit(
            "Auto-login regression checks require Node.js. Install Node.js and ensure "
            "'node' is on PATH."
        )

    names = {"LOGIN_FORM_FIELDS", "LOGIN_FORM_FINDER_JS"}
    assignments = module_assignments(tree, names)
    namespace: dict[str, Any] = {"json": json}
    exec(
        compile(ast.Module(body=assignments, type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )
    subprocess.run(
        [node_executable, str(ROOT / "tools" / "check_login_finder.js")],
        input=namespace["LOGIN_FORM_FINDER_JS"],
        text=True,
        check=True,
    )


def check_pending_map_state_initialized(tree: ast.Module) -> None:
    """AUD-030/L1: __init__ must initialize pending_character_id_for_map
    before any webview loadFinished callback can read it."""
    init = class_method(tree, "__init__")
    assigned = set()
    for node in ast.walk(init):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Attribute):
                owner = target.value
                if isinstance(owner, ast.Name) and owner.id == "self":
                    assigned.add(target.attr)
    assert "pending_character_id_for_map" in assigned


def check_new_character_clears_route(tree: ast.Module) -> None:
    """Verify that switching accounts clears the previous route."""
    db = sqlite3.connect(":memory:")
    db.executescript(
        """
                CREATE TABLE characters (id INTEGER PRIMARY KEY, name, password);
                CREATE TABLE coins (character_id, pocket, bank);
                CREATE TABLE destinations (character_id, col, row);
                INSERT INTO characters VALUES (1, 'Existing', NULL);
                INSERT INTO destinations VALUES (1, 135, 109);
            """
    )
    dialog = Mock()
    dialog.exec.return_value = True
    dialog.name_edit.text.return_value = "New Character"
    dialog.password_edit.text.return_value = "fixture"
    namespace: dict[str, Any] = dict(
        logging=logging,
        sqlite3=SimpleNamespace(connect=lambda _: db, Error=sqlite3.Error),
        DB_PATH=None,
        SQLITE_CREDENTIAL_STORAGE=False,
        CharacterDialog=Mock(return_value=dialog),
        store_character_secret=Mock(),
        QListWidgetItem=Mock(),
        Qt=Mock(),
        QUrl=str,
    )
    names = ("add_new_character", "update_minimap", "refresh_compass_state")
    methods = [class_method(tree, name) for name in names]
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace
    )
    window = type("Window", (), {name: namespace[name] for name in names})()
    window.destination, window.selected_route_path = (
        (135, 109),
        [(134, 108), (135, 109)],
    )
    window.characters, window.character_list = [], Mock()
    window.character_list.count.return_value = 2
    window.save_last_active_character, window._queue_password_login = Mock(), Mock()
    window.website_frame, window.ap_direction_label = Mock(), Mock()
    window.is_updating_minimap = False
    window.compass_overlay = Mock()
    window.compass_overlay.isVisible.side_effect = lambda: (
        not window.compass_overlay.close.called
    )
    window.show_compass_overlay, window.update_info_frame = Mock(), Mock()

    def draw_minimap():
        """Record redraws requested by the login handler."""
        assert window.selected_route_path is None
        window.compass_overlay.close.assert_called_once()

    window.draw_minimap = Mock(side_effect=draw_minimap)
    window.add_new_character()
    assert window.destination is None and window.pending_character_id_for_map == 2
    # noinspection PyProtectedMember
    window._queue_password_login.assert_called_once_with("New Character")
    window.draw_minimap.assert_called_once()
    window.show_compass_overlay.assert_not_called()
    assert db.execute("SELECT * FROM destinations").fetchall() == [(1, 135, 109)]
    db.close()


def check_character_selection_loads_destination(tree: ast.Module) -> None:
    """Selecting a saved character must load its latest destination and still
    reach the webview switch (a NameError here once skipped the switch)."""
    db = sqlite3.connect(":memory:")
    db.executescript(
        """
                CREATE TABLE destinations (id INTEGER PRIMARY KEY, character_id, col,
                row, timestamp);
                INSERT INTO destinations VALUES (1, 2, 10, 20, '2026-01-01 00:00:00');
                INSERT INTO destinations VALUES (2, 2, 30, 40, '2025-01-01 00:00:00');
            """
    )
    namespace: dict[str, Any] = dict(
        logging=logging,
        sqlite3=SimpleNamespace(connect=lambda _: db, Error=sqlite3.Error),
        DB_PATH=None,
    )
    names = ("on_character_selected", "load_last_destination_for_character")
    methods = [class_method(tree, name) for name in names]
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace
    )
    window = type("Window", (), {name: namespace[name] for name in names})()
    window.characters = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]
    window.destination = (1, 1)
    window._queue_password_login, window.save_last_active_character = Mock(), Mock()
    window.update_minimap, window.switch_to_character = Mock(), Mock()
    item = Mock()
    item.text.return_value = "Bob"

    window.on_character_selected(item)
    assert window.destination == (30, 40), (
        "the latest save must win even if the clock moved backward"
    )
    assert window.pending_character_id_for_map == 2
    window.update_minimap.assert_called_once()
    window.switch_to_character.assert_called_once_with("Bob")

    window.switch_to_character.reset_mock()
    item.text.return_value = "Alice"
    window.on_character_selected(item)
    assert window.destination is None, (
        "a character without a saved destination must clear the map"
    )
    window.switch_to_character.assert_called_once_with("Alice")
    db.close()


def main() -> int:
    """Run the auto login regression checks."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    check_rejected_cookie_queues_password(tree)
    check_password_login_clears_pending_cookie(tree)
    check_password_change_and_default_paths(tree)
    check_login_detector_matches_injector(tree)
    check_login_finder_behavior(tree)
    check_pending_map_state_initialized(tree)
    check_new_character_clears_route(tree)
    check_character_selection_loads_destination(tree)
    print("auto-login checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
