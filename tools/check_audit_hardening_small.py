"""Regression checks for audit-hardening-small fixes: dependent-row cleanup
in delete_character (including older databases missing a table) and
log-viewer path containment in _log_file_path."""

from __future__ import annotations

from typing import Any
import ast
import logging
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from entry_point import main_path

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))


def _exec_methods(class_name: str, *names: str, ns: dict) -> dict[str, Any]:
    cls = next(
        n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == class_name
    )
    found = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    missing = set(names) - {m.name for m in found if isinstance(m, ast.FunctionDef)}
    assert len(found) == len(names), f"missing methods in {class_name}: {missing}"
    exec(compile(ast.Module(body=found, type_ignores=[]), str(MAIN), "exec"), ns)
    return ns


def check_delete_character_removes_dependents() -> None:
    """Verify that deleting an account also removes its dependent rows."""
    # delete_character leaves its SQLite connection open (app convention), so
    # allow cleanup to fail on Windows where the file stays locked.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = Path(tmp) / "rbc.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            """
                        CREATE TABLE characters (id INTEGER PRIMARY KEY);
                        CREATE TABLE coins (character_id INTEGER, pocket INTEGER, bank
                        INTEGER);
                        CREATE TABLE destinations (id INTEGER PRIMARY KEY, character_id
                        INTEGER, col INTEGER, row INTEGER, timestamp TEXT);
                        CREATE TABLE recent_destinations (id INTEGER PRIMARY KEY,
                        character_id INTEGER, col INTEGER, row INTEGER, timestamp TEXT);
                        CREATE TABLE last_active_character (character_id INTEGER);
                        INSERT INTO characters VALUES (1), (2);
                        INSERT INTO coins VALUES (1, 10, 20), (2, 1, 2);
                        INSERT INTO destinations VALUES (1, 1, 1, 1, 't'), (2, 2, 2, 2,
                        't');
                        INSERT INTO recent_destinations VALUES (1, 1, 1, 1, 't'), (2, 2,
                        2, 2, 't');
                        INSERT INTO last_active_character VALUES (1), (2);
                    """
        )
        conn.close()

        ns, window = _delete_window(db)
        ns["delete_character"](window)

        conn = sqlite3.connect(db)
        for table in (
                "characters",
                "coins",
                "destinations",
                "recent_destinations",
                "last_active_character",
        ):
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE character_id = 1"
                if table != "characters"
                else "SELECT * FROM characters WHERE id = 1"
            ).fetchall()
            assert rows == [], f"{table} still has rows for deleted character"
            survivors = conn.execute(
                f"SELECT * FROM {table} WHERE character_id = 2"
                if table != "characters"
                else "SELECT * FROM characters WHERE id = 2"
            ).fetchall()
            assert len(survivors) == 1, f"{table} lost character 2's row"
        conn.close()


def _delete_window(db: Path) -> tuple[dict, SimpleNamespace]:
    ns = {
        "os": os,
        "re": re,
        "logging": logging,
        "sqlite3": sqlite3,
        "DB_PATH": str(db),
        "QMessageBox": Mock(),
        "Qt": SimpleNamespace(ItemDataRole=SimpleNamespace(UserRole=32)),
        "CredentialStoreError": type("CredentialStoreError", (Exception,), {}),
        "delete_secret": Mock(),
        "character_secret_id": lambda cid: str(cid),
        "CHARACTER_SECRET_NAMESPACE": "ns",
        "SQLITE_CREDENTIAL_STORAGE": True,
    }
    _exec_methods("RBCCommunityMap", "delete_character", ns=ns)
    item = Mock()
    item.data.return_value = 1
    character_list = Mock()
    character_list.currentItem.return_value = item
    character_list.currentRow.return_value = 0
    return ns, SimpleNamespace(
        character_list=character_list,
        characters=[{"id": 1}, {"id": 2}],
        save_characters=Mock(),
    )


def check_delete_character_tolerates_missing_tables() -> None:
    """An older database without every dependent table still deletes."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = Path(tmp) / "rbc.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            """
                        CREATE TABLE characters (id INTEGER PRIMARY KEY);
                        CREATE TABLE coins (character_id INTEGER, pocket INTEGER, bank
                        INTEGER);
                        INSERT INTO characters VALUES (1);
                        INSERT INTO coins VALUES (1, 10, 20);
                    """
        )
        conn.close()
        ns, window = _delete_window(db)
        ns["delete_character"](window)
        conn = sqlite3.connect(db)
        assert conn.execute("SELECT COUNT(*) FROM characters").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM coins").fetchone() == (0,)
        conn.close()


def check_log_file_path_contained() -> None:
    """Keep the chosen log file within the configured log directory."""
    ns = {"os": os}
    _exec_methods("LogViewer", "_log_file_path", ns=ns)
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp) / "logs"
        logs.mkdir()
        (logs / "app.log").write_text("x")
        viewer = SimpleNamespace(log_directory=str(logs))
        # noinspection PyCallingNonCallable
        path = ns["_log_file_path"](viewer, "app.log")
        assert os.path.normpath(path) == os.path.normpath(str(logs / "app.log"))
        for bad in ("..", ".", ""):
            # noinspection PyCallingNonCallable
            assert ns["_log_file_path"](viewer, bad) is None, bad
        # noinspection PyCallingNonCallable
        result = ns["_log_file_path"](viewer, "nonexistent-dir/../../x")
        assert result is None or os.path.commonpath((
            os.path.realpath(result),
            os.path.realpath(str(logs))
        )) == os.path.realpath(str(logs))

        # A listed symlink resolves inside the directory for containment, but
        # the returned lexical path lets delete_log unlink the link itself.
        (logs / "real.log").write_text("x")
        try:
            os.symlink(str(logs / "real.log"), str(logs / "link.log"))
        except OSError:
            return  # symlink creation needs privileges on some platforms
        # noinspection PyCallingNonCallable
        link_path = ns["_log_file_path"](viewer, "link.log")
        assert os.path.normpath(link_path) == os.path.normpath(str(logs / "link.log"))
        os.remove(link_path)
        assert not os.path.lexists(str(logs / "link.log")), (
            "the link entry itself is removed"
        )
        assert (logs / "real.log").exists(), "deleting the link must keep its target"

        # A symlink whose target escapes the directory is refused outright.
        outside = Path(tmp) / "outside.log"
        outside.write_text("x")
        try:
            os.symlink(str(outside), str(logs / "escape.log"))
        except OSError:
            return
        # noinspection PyCallingNonCallable
        assert ns["_log_file_path"](viewer, "escape.log") is None


def main() -> None:
    """Run the audit hardening small regression checks."""
    check_delete_character_removes_dependents()
    check_delete_character_tolerates_missing_tables()
    check_log_file_path_contained()
    print("audit-hardening-small checks passed")


if __name__ == "__main__":
    main()
