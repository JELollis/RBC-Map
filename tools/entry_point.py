"""Locate the monolithic application entry point for the check scripts.

The repository keeps exactly one ``main_<version>.py`` at its root; a version
bump renames it, so checks must not hard-code the filename.
"""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def main_path() -> Path:
    entry_points = sorted(ROOT.glob("main_*.py"))
    if len(entry_points) != 1:
        raise SystemExit(f"expected one main_<version>.py in {ROOT}, found {[p.name for p in entry_points]}")
    return entry_points[0]
