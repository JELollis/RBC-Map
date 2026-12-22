"""Locate the monolithic application entry point for the check scripts.

The repository keeps exactly one ``main_<version>.py`` at its root; a version
bump renames it, so checks must not hard-code the filename.
"""

from __future__ import annotations

import ast
from collections.abc import Collection
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main_path() -> Path:
    """Find the sole versioned script, rejecting missing or ambiguous builds."""
    entry_points = sorted(ROOT.glob("main_*.py"))
    if len(entry_points) != 1:
        raise SystemExit(
            f"expected one main_<version>.py in {ROOT}, "
            f"found {[p.name for p in entry_points]}"
        )
    return entry_points[0]


def module_assignments(tree: ast.Module, names: Collection[str]) -> list[ast.stmt]:
    """Select named assignments in source order for the isolated checks."""
    assignments: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in names:
                assignments.append(node)
    return assignments
