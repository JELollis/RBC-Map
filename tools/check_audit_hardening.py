"""Regression checks for the dev audit hardening fixes.

- The Database Viewer never shows stored passwords or cookie values (CWE-200).
- urllib3's DEBUG request lines never carry a URL query string (CWE-532).
- One non-string field in community_buildings.json skips that entry only,
  instead of aborting the whole merge (CWE-20).
"""

from typing import Any
from contextlib import closing
import ast
import logging
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

from entry_point import main_path

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))


def _class(name: str) -> ast.ClassDef:
    return next(
        node
            for node in TREE.body
            if isinstance(node, ast.ClassDef) and node.name == name
    )


def _method(cls: ast.ClassDef, name: str) -> ast.FunctionDef:
    node = next(
        n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name
    )
    node.decorator_list = []
    # noinspection PyTypeChecker
    return node


def _class_constant(cls: ast.ClassDef, name: str):
    node = next(
        n
            for n in cls.body
            if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
    )
    assert isinstance(node, ast.Assign)
    return eval(
        compile(ast.Expression(node.value), str(MAIN), "eval"), {"frozenset": frozenset}
    )


def _module_constant(name: str):
    node = next(
        n
            for n in TREE.body
            if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
    )
    return ast.literal_eval(node.value)


class FakeItem:
    """Hold a cell value without constructing a Qt widget."""

    def __init__(self, text: str) -> None:
        self.text = text


class FakeTable:
    """Capture the values displayed in a database tab."""

    def __init__(self) -> None:
        self.cells = {}

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setRowCount(self, _n):
        pass

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setColumnCount(self, _n):
        pass

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setHorizontalHeaderLabels(self, _labels):
        pass

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setItem(self, row, col, item):
        self.cells[(row, col)] = item.text

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def resizeColumnsToContents(self):
        pass


class FakeTabs:
    """Collect tables by tab name for inspection."""

    def __init__(self) -> None:
        self.tabs = []

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def addTab(self, widget, name):
        self.tabs.append((name, widget))


def database_viewer_hides_secrets() -> None:
    """Verify redaction of passwords and cookies while retaining ordinary values."""
    cls = _class("DatabaseViewer")
    namespace: dict[str, Any] = {
        "QTableWidget": FakeTable,
        "QTableWidgetItem": FakeItem,
        "QTabWidget": FakeTabs,
        "logging": logging,
    }
    exec(
        compile(
            ast.Module(body=[_method(cls, "add_table_tab")], type_ignores=[]),
            str(MAIN),
            "exec",
        ),
        namespace,
    )
    hidden = _class_constant(cls, "HIDDEN_VALUE")
    viewer = SimpleNamespace(
        SECRET_COLUMNS=_class_constant(cls, "SECRET_COLUMNS"), HIDDEN_VALUE=hidden
    )

    tabs = FakeTabs()
    namespace["add_table_tab"](
        viewer,
        tabs,
        "characters",
        ["id", "name", "password"],
        [(1, "Alice", "hunter2"), (2, "Bob", None)],
    )
    namespace["add_table_tab"](
        viewer,
        tabs,
        "cookies",
        ["id", "name", "value"],
        [(1, "ip", "Alice#hunter2"), (2, "stamp", "")],
    )
    namespace["add_table_tab"](
        viewer, tabs, "banks", ["ID", "Name", "value"], [(1, "Bank", "kept")]
    )
    characters, cookies, banks = (widget.cells for _name, widget in tabs.tabs)

    assert characters[(0, 2)] == hidden, characters
    assert characters[(1, 2)] == "", (
        "an empty password is shown as empty, not as hidden"
    )
    assert characters[(0, 1)] == "Alice"
    assert cookies[(0, 2)] == hidden, cookies
    assert cookies[(1, 2)] == ""
    assert banks[(0, 2)] == "kept", (
        "only the secret columns of the secret tables are hidden"
    )
    rendered = " ".join(str(v) for t in (characters, cookies) for v in t.values())
    assert "hunter2" not in rendered


def community_merge_skips_only_bad_entry() -> None:
    """Merge a valid tavern even when adjacent records have malformed fields."""
    cls = _class("RBCCommunityMap")
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "map.db"
        sqlite3.connect(db_path).close()
        payload = {
            "a": {"kind": "bank", "name": "Bank of Here", "column": 12, "row": "1st"},
            "b": {"kind": "pub", "name": "Good Tavern", "column": "A", "row": "2nd"},
            "c": {"kind": "pub", "name": None, "column": "B", "row": "3rd"},
        }

        # noinspection PyMissingOrEmptyDocstring
        class Response:
            # noinspection PyMissingOrEmptyDocstring
            def raise_for_status(self):
                pass

            # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
            def json(self):
                return payload

        namespace: dict[str, Any] = {
            "closing": closing,
            "logging": logging,
            "sqlite3": sqlite3,
            "DB_PATH": db_path,
            "HTTP_REQUEST_TIMEOUT": 1,
            "UPDATE_COMMUNITY_URL": "https://example.test/community.json",
            "UPDATE_SEED_URL": "https://example.test/seed.json",
            "BUILDING_CLASS_MAP": _module_constant("BUILDING_CLASS_MAP"),
            "requests": SimpleNamespace(
                RequestException=Exception, get=lambda url, timeout: Response()
            ),
        }
        node = _method(cls, "fetch_and_merge_community_buildings")
        exec(
            compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"),
            namespace,
        )

        upserts = []

        # noinspection PyMissingOrEmptyDocstring
        def upsert(_cur, kind, name, col, row):
            upserts.append((kind, name, col, row))
            return "inserted"

        app = SimpleNamespace(_upsert_building=upsert)
        inserted = namespace["fetch_and_merge_community_buildings"](app)
        assert inserted == 1, (inserted, upserts)
        assert upserts == [("pub", "Good Tavern", "A", "2nd")], (
            "non-string fields skip only their entry"
        )


def urllib3_request_lines_drop_query() -> None:
    """Keep request query parameters out of recorded log messages."""
    wanted = [
        node
        for node in TREE.body
        if (isinstance(node, ast.FunctionDef) and node.name == "redact_url_query")
           or (isinstance(
            node,
            ast.ClassDef
        ) and node.name == "UrlQueryRedactingFilter")
    ]
    assert len(wanted) == 2
    installed = any(
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value).startswith(
            "logging.getLogger('urllib3.connectionpool')"
            ".addFilter(UrlQueryRedactingFilter())"
        )
            for node in TREE.body
    )
    assert installed, "the filter must be installed on urllib3's connectionpool logger"
    namespace: dict[str, Any] = {"logging": logging}
    exec(
        compile(ast.Module(body=wanted, type_ignores=[]), str(MAIN), "exec"), namespace
    )
    record = logging.LogRecord(
        "urllib3.connectionpool",
        logging.DEBUG,
        __file__,
        1,
        '%s://%s:%s "%s %s %s" %s %s',
        (
            "https",
            "cdn.example",
            443,
            "GET",
            "/tex.png?sig=SECRET",
            "HTTP/1.1",
            200,
            None,
        ),
        None,
    )
    assert namespace["UrlQueryRedactingFilter"]().filter(record)
    message = record.getMessage()
    assert "SECRET" not in message and "/tex.png?[redacted]" in message, message
    assert namespace["redact_url_query"]("/plain.png") == "/plain.png"


def main() -> None:
    """Run the audit hardening regression checks."""
    urllib3_request_lines_drop_query()
    database_viewer_hides_secrets()
    community_merge_skips_only_bad_entry()
    print("all audit hardening checks passed")


if __name__ == "__main__":
    main()
