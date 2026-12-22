"""Regression checks for bundled CSS themes and stored-rule order (AUD-055/056)."""

from __future__ import annotations

from typing import Any
import ast
import json
import logging
import re
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from entry_point import main_path, module_assignments

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))
HELPERS = (
    "read_packaged_css",
    "css_profile_file",
    "resolve_css_profile",
    "seed_packaged_css_profiles",
)
CONSTANTS = ("CSS_PROFILE_FILE_PREFIX", "CSS_SEEDED_PREFIX", "PACKAGED_CSS_PROFILES")


def _module_namespace(css_dir: Path) -> dict[str, Any]:
    # noinspection DuplicatedCode
    nodes: list[ast.stmt] = [
        n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name in HELPERS
    ]
    nodes.extend(module_assignments(TREE, CONSTANTS))
    assert len(nodes) == len(HELPERS) + len(CONSTANTS), (
        "CSS profile helpers or constants missing"
    )
    namespace: dict[str, Any] = {
        "CSS_DIR": css_dir,
        "Path": Path,
        "logging": logging,
        "sqlite3": sqlite3,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    return namespace


def _methods(class_name: str, *names: str, namespace: dict) -> dict[str, Any]:
    cls = next(
        n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == class_name
    )
    nodes = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(nodes) == len(names), f"missing {names} on {class_name}"
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    return {name: namespace[name] for name in names}


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
                CREATE TABLE css_profiles (profile_name TEXT PRIMARY KEY);
                CREATE TABLE custom_css (
                    profile_name TEXT NOT NULL, element TEXT NOT NULL, value TEXT NOT
                    NULL,
                    PRIMARY KEY (profile_name, element)
                );
                CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value
                BLOB);
                INSERT INTO css_profiles VALUES ('Default');
                INSERT INTO custom_css VALUES ('Default', 'BODY', 'color: white;');
                INSERT INTO settings VALUES ('css_profile', 'Default');
            """
    )
    return conn


def _setting(conn, name):
    row = conn.execute(
        "SELECT setting_value FROM settings WHERE setting_name = ?", (name,)
    ).fetchone()
    return row[0] if row else None


def check_seeding(ns: dict, css_dir: Path) -> None:
    """Verify the initial import of packaged CSS profiles."""
    seed = ns["seed_packaged_css_profiles"]
    conn = _db()
    seed(conn)
    assert conn.execute(
        "SELECT 1 FROM css_profiles WHERE profile_name = 'Fern'"
    ).fetchone()
    assert _setting(conn, "css_profile_file:Fern") == "fern.css"
    assert _setting(conn, "css_seeded:Fern") == "1"
    assert _setting(conn, "css_profile") == "Default", (
        "Fern must be available, not active"
    )
    assert ns["resolve_css_profile"](conn, "Fern") == (css_dir / "fern.css").read_text(
        encoding="utf-8"
    )

    # A user-deleted Fern is not recreated.
    conn.execute("DELETE FROM css_profiles WHERE profile_name = 'Fern'")
    conn.execute("DELETE FROM settings WHERE setting_name = 'css_profile_file:Fern'")
    seed(conn)
    assert not conn.execute(
        "SELECT 1 FROM css_profiles WHERE profile_name = 'Fern'"
    ).fetchone()

    # A selection left on a deleted user "Fern" by an older build must not turn
    # into the bundled Fern on upgrade.
    conn = _db()
    conn.execute(
        "UPDATE settings SET setting_value = 'Fern' WHERE setting_name = 'css_profile'"
    )
    seed(conn)
    assert _setting(conn, "css_profile") == "Default", (
        "dangling selection must reset to Default"
    )
    assert conn.execute(
        "SELECT 1 FROM css_profiles WHERE profile_name = 'Fern'"
    ).fetchone()

    # An existing user profile named Fern is never overwritten or re-pointed.
    conn = _db()
    conn.execute("INSERT INTO css_profiles VALUES ('Fern')")
    conn.execute("INSERT INTO custom_css VALUES ('Fern', 'BODY', 'color: pink;')")
    seed(conn)
    assert _setting(conn, "css_profile_file:Fern") is None
    assert _setting(conn, "css_seeded:Fern") == "1"
    assert ns["resolve_css_profile"](conn, "Fern") == "BODY { color: pink; }"


def check_missing_file_not_seeded() -> None:
    """Avoid recording a successful import when the theme file is absent."""
    with tempfile.TemporaryDirectory() as empty:
        ns = _module_namespace(Path(empty))
        conn = _db()
        ns["seed_packaged_css_profiles"](conn)
        assert _setting(conn, "css_seeded:Fern") is None, (
            "seed again once the file ships"
        )
        assert not conn.execute(
            "SELECT 1 FROM css_profiles WHERE profile_name = 'Fern'"
        ).fetchone()


def check_resolver(ns: dict) -> None:
    """Verify the stylesheet selected for each profile source."""
    resolve, read = ns["resolve_css_profile"], ns["read_packaged_css"]
    for bad in ("../fern.css", "sub/fern.css", "sub\\fern.css", "", ".", ".."):
        assert read(bad) is None, bad

    conn = _db()
    # AUD-056: rows come back in insertion order, not primary-key order.
    conn.execute("INSERT INTO css_profiles VALUES ('Mine')")
    conn.executemany(
        "INSERT INTO custom_css VALUES ('Mine', ?, ?)",
        [
            ("/* header */ @import url(https://example.test/a.css); zz", "color: red;"),
            ("aa", "color: blue;"),
        ],
    )
    css = resolve(conn, "Mine")
    assert css.index("@import") < css.index("aa {"), css

    # A mapped file that is missing falls back to stored rules.
    conn.execute("INSERT INTO settings VALUES ('css_profile_file:Mine', 'missing.css')")
    assert resolve(conn, "Mine") == css

    # Rules saved beside a mapping (by an older build) win over the bundled file.
    conn.execute("INSERT INTO css_profiles VALUES ('Fern')")
    conn.execute("INSERT INTO custom_css VALUES ('Fern', 'BODY', 'color: pink;')")
    conn.execute("INSERT INTO settings VALUES ('css_profile_file:Fern', 'fern.css')")
    assert resolve(conn, "Fern") == "BODY { color: pink; }"

    # A mapping for a deleted profile is ignored.
    conn.execute("DELETE FROM custom_css WHERE profile_name = 'Fern'")
    assert resolve(conn, "Fern").startswith("/*"), (
        "mapped, existing, rule-less Fern reads the file"
    )
    conn.execute("DELETE FROM css_profiles WHERE profile_name = 'Fern'")
    assert resolve(conn, "Fern") == "", (
        "a deleted profile must not resolve to the bundled file"
    )


def check_dialog_apply_and_delete(ns: dict) -> None:
    """Exercise profile application and removal without a live browser."""
    conn = _db()
    ns["seed_packaged_css_profiles"](conn)
    namespace = dict(ns, DB_PATH=None, re=re, QMessageBox=Mock(), cast=lambda _t, v: v)
    # noinspection PyTypeChecker
    namespace["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
    methods = _methods(
        "CSSCustomizationDialog",
        "_apply_changes",
        "_delete_profile",
        namespace=namespace,
    )
    fern_css = ns["resolve_css_profile"](conn, "Fern")

    dialog = SimpleNamespace(current_profile="Fern", parent=None, accept=Mock())
    dialog._original_css = dialog._working_css = fern_css
    methods["_apply_changes"](dialog)
    assert _setting(conn, "css_profile") == "Fern"
    assert _setting(conn, "css_profile_file:Fern") == "fern.css", (
        "unchanged Apply keeps the file pointer"
    )
    assert not conn.execute(
        "SELECT 1 FROM custom_css WHERE profile_name = 'Fern'"
    ).fetchone()

    edited = fern_css + "\nBODY.extra { color: lime; }"
    dialog._working_css = edited
    methods["_apply_changes"](dialog)
    assert _setting(conn, "css_profile_file:Fern") is None, (
        "an edited theme drops the pointer"
    )
    stored = ns["resolve_css_profile"](conn, "Fern")
    # Every rule the dialog split from the edited text comes back, in order and
    # unchanged, including the header comment that contains a brace.
    split = re.compile(r"(?P<selector>[^{]+){(?P<body>[^}]+)}", re.DOTALL)
    expected = [
        (sel.strip(), body.strip()) for sel, body in split.findall(edited.strip())
    ]
    assert [
               (sel.strip(), body.strip()) for sel, body in split.findall(stored)
           ] == expected
    for line in fern_css.splitlines():
        if line.startswith("@import"):
            assert line.strip() in stored, f"edited Fern lost {line.strip()}"
    assert stored.index("@import") < stored.index("BODY.extra"), (
        "imports stay ahead of later rules"
    )

    # noinspection PyUnresolvedReferences
    namespace["QMessageBox"].question.return_value = namespace[
        "QMessageBox"
        # noinspection PyUnresolvedReferences
    ].StandardButton.Yes

    # noinspection PyMissingOrEmptyDocstring
    def delete(profile: str) -> SimpleNamespace:
        dropdown = Mock()
        dropdown.currentText.return_value = profile
        # noinspection PyShadowingNames
        parent = SimpleNamespace(
            current_css_profile=profile,
            switch_css_profile=Mock(),
            website_frame=Mock(),
        )
        methods["_delete_profile"](
            SimpleNamespace(
                profile_dropdown=dropdown, _load_profiles=Mock(), parent=parent
            )
        )
        return parent

    # Deleting an inactive profile leaves the active setting alone.
    conn.execute("INSERT INTO css_profiles VALUES ('Spare')")
    parent = delete("Spare")
    assert _setting(conn, "css_profile") == "Fern"
    parent.website_frame.reload.assert_not_called()
    parent.switch_css_profile.assert_not_called()

    # Deleting the active profile switches the app back to Default.
    conn.execute(
        "INSERT OR REPLACE INTO settings VALUES ('css_profile_file:Fern', 'fern.css')"
    )
    parent = delete("Fern")
    assert _setting(conn, "css_profile_file:Fern") is None
    assert _setting(conn, "css_seeded:Fern") == "1", "deleting keeps the seeded marker"
    assert not conn.execute(
        "SELECT 1 FROM css_profiles WHERE profile_name = 'Fern'"
    ).fetchone()
    assert _setting(conn, "css_profile") == "Default", (
        "a deleted active profile must not stay selected"
    )
    # Same path as a profile switch, so page CSS, minimap and window palette
    # all return to Default.
    parent.switch_css_profile.assert_called_once_with("Default")
    parent.website_frame.reload.assert_called_once()


def check_undecodable_file_falls_back() -> None:
    """Recover from a theme file containing invalid text."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "fern.css").write_bytes(b"BODY { color: \xff\xfe; }")
        ns = _module_namespace(Path(tmp))
        assert ns["read_packaged_css"]("fern.css") is None
        conn = _db()
        conn.execute("INSERT INTO css_profiles VALUES ('Fern')")
        conn.execute(
            "INSERT INTO settings VALUES ('css_profile_file:Fern', 'fern.css')"
        )
        # No stored rules, so the resolver really tries the file; the decode
        # failure must fall back (to no rules) instead of raising.
        assert ns["resolve_css_profile"](conn, "Fern") == ""


def check_default_rules_survive_relaunch() -> None:
    """Startup seeding must not reorder or overwrite the user's Default rules."""
    nodes = [
        n
        for n in TREE.body
        if isinstance(n, ast.FunctionDef)
           and n.name in {"create_tables", "insert_initial_data"}
    ]
    assert len(nodes) == 2
    namespace: dict[str, Any] = {
        "sqlite3": sqlite3,
        "logging": logging,
        "DEFAULT_LOG_LEVEL": logging.INFO,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    conn = sqlite3.connect(":memory:")
    namespace["create_tables"](conn)
    namespace["insert_initial_data"](conn)
    stock = conn.execute(
        "SELECT value FROM custom_css WHERE profile_name = 'Default' AND element = "
        "'BODY'"
    ).fetchone()
    assert stock, "a fresh database gets the stock Default rules"

    conn.execute(
        "UPDATE custom_css SET value = 'background-color:#112233;' WHERE profile_name ="
        " 'Default' AND element = 'BODY'"
    )
    conn.execute(
        "INSERT INTO custom_css VALUES ('Default', 'body', 'background-color: navy;')"
    )
    before = conn.execute(
        "SELECT element, value FROM custom_css WHERE profile_name = 'Default' ORDER BY "
        "rowid"
    ).fetchall()
    namespace["insert_initial_data"](conn)  # next launch
    after = conn.execute(
        "SELECT element, value FROM custom_css WHERE profile_name = 'Default' ORDER BY "
        "rowid"
    ).fetchall()
    assert after == before, (
        "relaunch must keep the user's Default rules and their order"
    )


def check_injection_is_json(ns: dict) -> None:
    """Ensure CSS is encoded as data before injection into JavaScript."""
    namespace = dict(ns, DB_PATH=None, json=json)
    apply_css = _methods("RBCCommunityMap", "apply_custom_css", namespace=namespace)[
        "apply_custom_css"
    ]
    scripts = []
    page = SimpleNamespace(runJavaScript=scripts.append)
    window = SimpleNamespace(
        website_frame=SimpleNamespace(page=lambda: page), current_css_profile="Default"
    )
    css = 'BODY { content: "`${alert(1)}` \\\\ </style>"; }'
    apply_css(window, css)
    assert json.dumps(css) in scripts[0], (
        "CSS must be injected as a JSON string literal"
    )
    assert "innerHTML = `" not in scripts[0]


def main() -> None:
    """Run the CSS profiles regression checks."""
    css_dir = MAIN.parent / "css"
    assert (css_dir / "fern.css").is_file(), "css/fern.css must ship with the app"
    ns = _module_namespace(css_dir)
    check_seeding(ns, css_dir)
    check_missing_file_not_seeded()
    check_resolver(ns)
    check_dialog_apply_and_delete(ns)
    check_undecodable_file_falls_back()
    check_default_rules_survive_relaunch()
    check_injection_is_json(ns)
    print("css-profile checks passed")


if __name__ == "__main__":
    main()
