"""Load main's location-name helpers (AUD-059) into a test namespace.

Checks that exec single methods from main need these module-level helpers
wherever those methods store a location name.
"""

from __future__ import annotations

from typing import Any
import ast
import re
import sqlite3

from entry_point import main_path

LOCATION_NAME_HELPERS = (
    "_QUOTE_FOLDS",
    "fold_quotes",
    "LOCATION_REAL_NAMES",
    "LOCATION_NAME_WORD_ALIASES",
    "_LOCATION_NAME_KINDS",
    "_apply_location_word_aliases",
    "location_name_key",
    "_REAL_NAME_BY_KEY",
    "_split_guild_number",
    "real_location_name",
    "is_listed_real_name",
    "merge_location_name_variants",
)


def _node_name(node: ast.stmt) -> str | None:
    if isinstance(node, ast.FunctionDef):
        return node.name
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
        # noinspection PyUnresolvedReferences
        return node.targets[0].id
    return None


def load_location_name_helpers(namespace: dict | None = None) -> dict[str, Any]:
    """Exec the helpers (in source order) into ``namespace`` and return it."""
    namespace = namespace if namespace is not None else {}
    namespace.setdefault("re", re)
    namespace.setdefault("sqlite3", sqlite3)
    # noinspection DuplicatedCode
    main = main_path()
    tree = ast.parse(main.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if _node_name(node) in LOCATION_NAME_HELPERS]
    found = {_node_name(node) for node in nodes}
    assert found == set(LOCATION_NAME_HELPERS), (
        f"missing helpers: {set(LOCATION_NAME_HELPERS) - found}"
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(main), "exec"), namespace)
    return namespace


SERVER_TIMESTAMP_HELPERS = (
    "SERVER_TIMESTAMP_SKEW",
    "UNTRUSTED_REVISION_PREFIX",
    "_SERVER_TIMESTAMP_SHAPE",
    "_parse_server_timestamp",
    "_timestamp_advanced",
    "MOVER_REVISION_SETTINGS",
    "SERVER_NOW_KEY",
    "SERVER_NOW_FORMAT",
    "_response_server_now",
    "_snapshot_server_now",
    "LOCAL_AT_SERVER_NOW_KEY",
    "_snapshot_clock_offset",
)


def load_server_timestamp_helpers(namespace: dict | None = None) -> dict[str, Any]:
    """Exec main's server-timestamp helpers into ``namespace`` and return it.

    ``update_database_with_json`` validates the bot's ``last_updated`` with
    these before storing it, so checks that exec that method need them too.
    """
    from datetime import datetime, timedelta, timezone
    from typing import Literal

    namespace = namespace if namespace is not None else {}
    namespace.setdefault("datetime", datetime)
    namespace.setdefault("timedelta", timedelta)
    namespace.setdefault("timezone", timezone)
    namespace.setdefault("Literal", Literal)
    namespace.setdefault("re", re)
    import email.utils

    namespace.setdefault("email", email)
    # noinspection DuplicatedCode
    main = main_path()
    tree = ast.parse(main.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if _node_name(node) in SERVER_TIMESTAMP_HELPERS]
    found = {_node_name(node) for node in nodes}
    assert found == set(SERVER_TIMESTAMP_HELPERS), (
        f"missing helpers: {set(SERVER_TIMESTAMP_HELPERS) - found}"
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(main), "exec"), namespace)
    return namespace
