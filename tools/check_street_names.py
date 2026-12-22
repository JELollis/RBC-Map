"""Regression checks for canonical street ordering and city-limit aliases."""

from typing import Any
import ast
import logging
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from entry_point import main_path
from location_name_helpers import load_location_name_helpers

ROOT = Path(__file__).resolve().parents[1]
MAIN = main_path()


def load_helpers():
    """Load street naming rules from the current application source."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    names = {
        "CITY_LIMIT_ALIASES",
        "visible_street_names",
        "canonical_street_label",
        "street_aliases",
        "canonical_intersection_label",
        "canonical_street_names_by_coordinate",
    }
    nodes = [
        node
        for node in tree.body
        if (
                   isinstance(node, ast.Assign)
                   and any(
               isinstance(target, ast.Name) and target.id in names
                   for target in node.targets
           )
           )
           or (isinstance(node, ast.FunctionDef) and node.name in names)
    ]
    namespace: dict[str, Any] = {"sqlite3": sqlite3}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)
    return namespace


# noinspection PyMissingOrEmptyDocstring
def canonical_order_hides_only_full_aliases():
    namespace = load_helpers()
    rows = {
        "NCL": 0,
        "Northern City Limits": 0,
        "1st": 2,
        "2nd": 4,
        "10th": 20,
    }
    columns = {
        "WCL": 0,
        "Western City Limits": 0,
        "Aardvark": 2,
        "Alder": 4,
    }

    assert namespace["visible_street_names"](rows) == ["NCL", "1st", "2nd", "10th"]
    assert namespace["visible_street_names"](columns) == ["WCL", "Aardvark", "Alder"]

    row_by_coordinate = namespace["canonical_street_names_by_coordinate"](rows)
    column_by_coordinate = namespace["canonical_street_names_by_coordinate"](columns)
    assert row_by_coordinate[0] == "NCL"
    assert column_by_coordinate[0] == "WCL"
    assert row_by_coordinate[20] == "10th"
    assert (
            namespace["canonical_intersection_label"]("Western City Limits", "1st")
            == "WCL & 1st"
    )


# noinspection PyMissingOrEmptyDocstring
def intersection_labels_use_canonical_boundary_names():
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    method = next(
        node
            for node in ast.walk(tree)
            if (
                isinstance(node, ast.FunctionDef)
                and node.name == "get_intersection_name"
        )
    )
    helpers = load_helpers()
    namespace: dict[str, Any] = {
        "canonical_street_names_by_coordinate": helpers[
            "canonical_street_names_by_coordinate"
        ],
    }
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )
    app = SimpleNamespace(
        columns={"WCL": 0, "Western City Limits": 0, "Aardvark": 2},
        rows={"NCL": 0, "Northern City Limits": 0, "1st": 2},
    )
    assert namespace["get_intersection_name"](app, (0, 0)) == "WCL & NCL"
    assert namespace["get_intersection_name"](app, (2, 2)) == "Aardvark & 1st"


# noinspection PyMissingOrEmptyDocstring
def legacy_border_rows_are_normalized_in_place():
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    method = next(
        node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_upsert_building"
    )
    helpers = load_helpers()
    namespace: dict[str, Any] = {
        "BUILDING_CLASS_MAP": {"bank": {"table": "banks", "name_col": "Name"}},
        "canonical_street_label": helpers["canonical_street_label"],
        "street_aliases": helpers["street_aliases"],
        "logging": logging,
        "re": re,
        "sqlite3": sqlite3,
    }
    load_location_name_helpers(namespace)
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(
            'CREATE TABLE banks (ID INTEGER PRIMARY KEY, "Column" TEXT, Row TEXT, Name '
            'TEXT)'
        )
        conn.execute(
            'INSERT INTO banks (ID, "Column", Row, Name) VALUES (1, ?, ?, ?)',
            ("Western City Limits", "Northern City Limits", "OmniBank"),
        )
        action = namespace["_upsert_building"](
            SimpleNamespace(), conn.cursor(), "bank", "OmniBank", "WCL", "NCL"
        )
        assert action == "updated"
        assert conn.execute('SELECT "Column", Row FROM banks').fetchone() == (
            "WCL",
            "NCL",
        )
        assert conn.execute("SELECT COUNT(*) FROM banks").fetchone() == (1,)
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def recent_history_matches_legacy_border_rows():
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    method = next(
        node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_get_building_name"
    )
    helpers = load_helpers()
    namespace: dict[str, Any] = {
        "canonical_street_label": helpers["canonical_street_label"],
        "street_aliases": helpers["street_aliases"],
        "sqlite3": sqlite3,
    }
    # noinspection PyTypeChecker
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute('CREATE TABLE banks (Name TEXT, "Column" TEXT, Row TEXT)')
        conn.execute(
            'INSERT INTO banks (Name, "Column", Row) VALUES (?, ?, ?)',
            ("OmniBank", "Western City Limits", "Northern City Limits"),
        )
        assert (
                namespace["_get_building_name"](conn.cursor(), "WCL", "NCL")
                == "OmniBank"
        )
    finally:
        conn.close()


# noinspection PyMissingOrEmptyDocstring
def ordered_database_queries_are_explicit():
    source = MAIN.read_text(encoding="utf-8")
    assert source.count("SELECT Name, Coordinate FROM columns ORDER BY ID") >= 2
    assert source.count("SELECT Name, Coordinate FROM rows ORDER BY ID") >= 2
    assert "WHERE `Column` IN" in source
    assert "def street_aliases" in source
    assert "CREATE INDEX IF NOT EXISTS" in source
    assert "idx_{table}_location" in source

    migration_pos = source.index("migrate_schema(conn)")
    index_call_pos = source.index("ensure_location_indexes(conn)", migration_pos)
    initial_data_pos = source.index("insert_initial_data(conn)", index_call_pos)
    assert index_call_pos > migration_pos, (
        "location indexes must be ensured after schema migration"
    )
    assert initial_data_pos > index_call_pos, (
        "first-run initialization must retain post-migration indexes"
    )


# noinspection PyMissingOrEmptyDocstring
def startup_creates_all_location_indexes():
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    nodes = [
        node
        for node in tree.body
        if (
                   isinstance(node, ast.Assign)
                   and any(
               isinstance(target, ast.Name) and target.id == "LOCATION_INDEX_TABLES"
                   for target in node.targets
           )
           )
           or (
                   isinstance(
                       node,
                       ast.FunctionDef
                   ) and node.name == "ensure_location_indexes"
           )
    ]
    namespace: dict[str, Any] = {"sqlite3": sqlite3}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MAIN), "exec"), namespace)

    conn = sqlite3.connect(":memory:")
    try:
        for table in namespace["LOCATION_INDEX_TABLES"]:
            conn.execute(
                f"CREATE TABLE `{table}` (ID INTEGER "
                "PRIMARY KEY, `Column` TEXT, Row TEXT)"
            )
        namespace["ensure_location_indexes"](conn)
        indexes = {
            row[1]
            for table in namespace["LOCATION_INDEX_TABLES"]
            for row in conn.execute(f"PRAGMA index_list(`{table}`)").fetchall()
        }
        assert indexes == {
            f"idx_{table}_location" for table in namespace["LOCATION_INDEX_TABLES"]
        }
    finally:
        conn.close()


if __name__ == "__main__":
    canonical_order_hides_only_full_aliases()
    intersection_labels_use_canonical_boundary_names()
    legacy_border_rows_are_normalized_in_place()
    recent_history_matches_legacy_border_rows()
    ordered_database_queries_are_explicit()
    startup_creates_all_location_indexes()
    print("all street-name checks passed")
