#!/usr/bin/env python
# Filename: main_1.0.6

"""
======================
License Agreement
======================

Copyright 2024–2026 RBC Community Map Team

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at:

    https://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.


=================================
RBC City Map Application (v1.0.6)
=================================

This application provides an interactive mapping and character management tool
for the browser-based vampire RPG **Vampires! The Dark Alleyway**, set in the
fictional RavenBlack City.

Version 1.0.6 moves the optional reporter credit into the dialog where you
agree to share discovered locations: it is its own checkbox, so agreeing to
share never turns it on, and people who already share are asked once more so
they see the new option. A credit opt-out is stored before sharing turns on,
so it survives a restart even when the settings database cannot be written.

Map Coordinate Convention:
--------------------------
Use screen coordinates (a top-left-origin, Y-down coordinate system) for the
map. X increases to the right/east and Y increases downward/south; moving
left/west decreases X and moving up/north decreases Y. Treat the map origin
as the upper-left reference, preserving existing grid offsets and street
numbering. Use this convention consistently for map data, rendering,
navigation, and coordinate conversions; do not assume Cartesian positive-Y-up
coordinates. Viewport panning changes the visible area, not these directions.

Key Features:
-------------
- **WASD Minimap Navigation**: Move across the city grid using familiar keyboard
  controls.
- **Character Management**: Add and switch between characters with saved login
  credentials.
- **Minimap Visualization**: Display current location, nearby banks, taverns, transit
  stops,
  and AP-based destinations.
- **Discord Bot Data Integration**: Guild and shop location data is pulled from a live
  Discord bot via a secure HTTP endpoint (`locations.json`), replacing in-app scraping
  and
  supporting next-move countdowns.
- **Nickname Mapping**: Internal names are normalized across dropdowns
  (e.g., "Ace Porn" → "Ace Pawn").
- **Set Destination Dialog Enhancements**:
  - Dropdowns show nicknames, sorted and searchable.
  - Countdown overlays show remaining time to next guild/shop movement.
  - "Update Data" triggers a fresh data pull from the update service.
- **Theming Tools**: Customize UI colors and webview appearance using dedicated dialogs.
- **Log Viewer**: Live, filterable log output with optional debug visibility.
- **Damage Calculator**: Plan combat attacks and calculate required weapon damage.
- **Shopping List Tool**: Calculate item costs and charisma-discounted totals.
- **Power Reference Dialog**: Browse powers and set guild destinations for training.

Updated in v1.0.6:
-------------------
- Reporter credit is chosen in the reporting consent dialog, and nothing is
  credited unless that box is ticked.
- The sharing terms are version 3, so existing sharers are asked once more.
- A credit opt-out is written before sharing turns on and cannot be undone by
  a save that was already in flight; if it cannot be stored anywhere, sharing
  stays off with a warning.
- Fixed: a rename that failed while the dialog was open no longer resumes
  sharing with the older name, and unchecked credit no longer stores the
  suggested character.

Updated in v1.0.5:
-------------------
- Redacted the 'ip' cookie password portion in debug logs (login/logout state
  is still distinguishable) so credentials no longer reach on-disk logs.
- Added request timeouts to the manual "Update Data" action so a dead network
  cannot hang the UI thread.
- Fixed the SetDestinationDialog acceptance check (compared against a Qt signal
  instead of QDialog.DialogCode.Accepted) and an aliased fallback-dict bug.
- Consolidated the token -> trigger -> fetch update flow into a shared
  fetch_location_update() helper used by both the startup worker and update_data.
- Database-update failures now reach both startup and manual-refresh error paths.
- Incomplete or shop-only building payloads no longer erase local building data.
- Fixed startup errors on fresh profiles and made the navigation panel
  user-resizable with a responsive minimap.

Carried over from v0.13.3.0 / v0.13.2:
- Replaced runtime pip auto-install with fail-fast dependency reporting.
- Request timeout handling for external HTTP calls.
- Hardened JavaScript login injection using safe string construction.

Modules Used:
-------------
- **sys, os**: Core system integration and path handling.
- **requests**: Fetches external JSON data (`locations.json`) from the update service.
- **re**: Regex for parsing and name normalization.
- **datetime**: Countdown and timestamp calculations.
- **bs4 (BeautifulSoup)**: Parses game-page HTML to extract the character position and
  visible buildings.
- **PySide6**: Qt-based GUI framework, dialogs, embedded webview, and event system.
- **sqlite3**: Local data storage for characters, locations, settings, and logs.
- **keyring**: Stores passwords and session-cookie values in the operating system
  credential store.
- **logging**: Captures logs for display and debugging.
- **math**: AP cost and damage calculations.

=================================
Installation Instructions
=================================

For development environments, install the dependencies listed in
``requirements.txt`` (kept in sync with the in-code ``required_modules`` map):

- PySide6 (bundles the Qt WebEngine modules used by the embedded browser)
- beautifulsoup4
- keyring
- requests

Packaged builds (e.g., Nuitka executables) include all required dependencies.

This version is distributed as a monolithic .py file or a compiled .exe via Nuitka.

Join the community:

Discord: https://discord.gg/rKamEZvK6X
"""
# -----------------------
# Startup Imports
# -----------------------

import logging
import json
import math
import os
import platform
import re
import shutil
import sqlite3
from contextlib import closing
import sys
import threading
import time
import uuid
import webbrowser
import hashlib
import email.utils
from concurrent.futures import Future, TimeoutError
from datetime import datetime, timedelta, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from threading import Event, Lock, RLock, Thread
from typing import Literal, Type, TypeVar, cast
from urllib.parse import urlparse

# True in the Android build (p4a Python may report sys.platform "linux").
# RBC_MAP_FORCE_ANDROID_SHIM=1 lets host checks exercise the Android seams.
IS_ANDROID = (
    sys.platform == "android"
    or "ANDROID_ARGUMENT" in os.environ
    or "ANDROID_PRIVATE" in os.environ
    or hasattr(sys, "getandroidapilevel")
    or os.getenv("RBC_MAP_FORCE_ANDROID_SHIM") == "1"
)

import PySide6.QtGui  # kept for dynamic access
from PySide6 import QtCore


def open_external_url(url: str) -> bool:
    """Open a link in the system default browser."""
    if IS_ANDROID:
        # Python's webbrowser module has no browser on Android: start the
        # system browser with a VIEW intent.
        try:
            from jnius import autoclass

            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mActivity.startActivity(intent)
            return True
        except Exception as exc:
            logging.error("Failed to open URL %s on Android: %s", url, exc)
            return False
    try:
        return bool(webbrowser.open(url))
    except Exception as exc:
        logging.error("Failed to open URL %s: %s", url, exc)
        return False


# -----------------------
# Global Constants
# -----------------------


def _application_dir() -> Path:
    """Return the directory containing the source or packaged executable."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        # PyInstaller stores onedir data under its bundle directory, which is
        # not the same directory as the executable on macOS.
        # noinspection PyProtectedMember
        return Path(sys._MEIPASS).resolve()
    if getattr(sys, "frozen", False) or "__compiled__" in globals():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _application_dir()

SQLITE_CREDENTIAL_STORAGE = os.getenv("RBC_MAP_CREDENTIAL_STORAGE") == "sqlite"

if IS_ANDROID:
    # Android keeps app data in the app-private files directory.
    _android_data = ""
    try:
        from PySide6.QtCore import QStandardPaths

        _android_data = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
    except Exception:
        _android_data = ""
    if not _android_data:
        _android_data = os.environ.get("ANDROID_PRIVATE", str(Path.home()))
    _local_data_root = Path(_android_data)
elif os.name == "nt":
    _local_data_root = Path(
        os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    )
else:
    _local_data_root = Path(
        os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
    )

DATA_DIR = _local_data_root / (
    "RBC-Map-SQLite" if SQLITE_CREDENTIAL_STORAGE else "RBC-Map"
)
BASE_DIR = DATA_DIR

LOG_DIR = DATA_DIR / "logs"
SESSIONS_DIR = DATA_DIR / "sessions"
IMAGES_DIR = APP_DIR / "images"

DB_PATH = SESSIONS_DIR / "rbc_map_data.db"

# Defined here (not in the migration block below) because
# _secure_data_permissions() runs at import time and reads LEGACY_DB_NAME.
LEGACY_DB_NAME = "rbc_map_data.db"
# Written once the legacy question is settled; after that, never migrate again.
LEGACY_MIGRATION_MARKER = ".legacy-migration-done"

REQUIRED_DIRECTORIES = [
    LOG_DIR,
    SESSIONS_DIR,
]

VERSION_NUMBER = "1.0.6"

# Default timeout (seconds) for outbound HTTP calls made on the UI thread.
HTTP_REQUEST_TIMEOUT = 10
# Largest minimap texture (CSS background image) the app will download.
MINIMAP_TEXTURE_MAX_BYTES = 4 * 1024 * 1024

# Endpoints for the bot-driven location update flow.
# Preferred path is the tokenless /refresh endpoint; the token URLs below are
# retained only for the legacy fallback used against older API servers.
UPDATE_REFRESH_URL = "https://lollis-home.ddns.net/api/refresh"
UPDATE_TOKEN_URL = "https://lollis-home.ddns.net/api/request-token.py"
UPDATE_TRIGGER_URL = "https://lollis-home.ddns.net/api/trigger-update.py"
UPDATE_LOCATIONS_URL = "https://lollis-home.ddns.net/api/locations.json"
# Crowdsourced non-mover buildings (banks/taverns/transits/POI/lairs) contributed
# by other clients; pulled down and merged into the local building tables.
UPDATE_COMMUNITY_URL = "https://lollis-home.ddns.net/api/community_buildings.json"
# Complete regular-building backup used when the accumulating community file
# is empty or temporarily unavailable (first-run bootstrap).
UPDATE_SEED_URL = "https://lollis-home.ddns.net/api/buildings_seed.json"

# The database keeps the full city-limit names as lookup aliases, but the app
# uses the canonical ID 1 abbreviations everywhere it displays a street.
CITY_LIMIT_ALIASES = {
    "Northern City Limits": "NCL",
    "Western City Limits": "WCL",
}


def visible_street_names(streets: dict[str, int]) -> list[str]:
    """Return streets in database ID order, hiding duplicate city-limit aliases."""
    return [name for name in streets if name not in CITY_LIMIT_ALIASES]


def canonical_street_label(name: str | None) -> str | None:
    """Return the display/storage label for a street or city-limit alias."""
    if name is None:
        return None
    return CITY_LIMIT_ALIASES.get(name, name)


_QUOTE_FOLDS = str.maketrans({
    "‘": "'",
    "’": "'",
    "‛": "'",
    "`": "'",
    "´": "'",
    "“": '"',
    "”": '"',
})

# Movers a barman tip can name, as (report kind, table).
BARMAN_TIP_TABLES = (("shop", "shops"), ("guild", "guilds"))

# Exact guild names as the game and the location feed spell them. Seeded so
# guilds are recognized before the first data sync. Peacekeepers Missions are
# fixed locations with their own fallback and are not seeded here.
GUILD_NAMES = tuple(
    f"{kind} Guild {number}"
        for kind in ("Allurists", "Empaths", "Immolators", "Thieves", "Travellers")
        for number in (1, 2, 3)
)

# Tables whose rows move on the bot's schedule (AUD-057).
MOVER_TABLES = ("shops", "guilds")
# The revision of the snapshot each mover table last applied (see
# update_database_with_json); literal setting names, never interpolated.
MOVER_REVISION_SETTINGS = {
    "guilds": "locations_guilds_revision",
    "shops": "locations_shops_revision",
}
# Default for process_html/extract_coins_from_html: use the current selection.
# An explicit None means no character was selected when the page loaded.
_CURRENT_CHARACTER = object()
MOVE_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"  # UTC, as stored in next_update
MOVE_EXPIRY_RECHECK_MS = 60_000  # longest wait between move-time checks
# Guards the owed-reload flag and map-data generation together: the startup
# sync updates them on a worker while the UI thread settles a reload.
MAP_DATA_LOCK = Lock()


def utc_now_text() -> str:
    """Current UTC time in the stored move-time format (sorts chronologically)."""
    return datetime.now(timezone.utc).strftime(MOVE_TIME_FORMAT)


def ensure_mover_learned_at(conn: sqlite3.Connection) -> None:
    """Add the learned_at column to existing shops/guilds tables."""
    for table in MOVER_TABLES:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if columns and "learned_at" not in columns:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN learned_at TIMESTAMP DEFAULT NULL"
            )


def ensure_mover_schedule_triggers(conn: sqlite3.Connection) -> None:
    """Discard a stored default when an older writer replaces row schedules."""
    # A current sync writes the default after its rows; older builds leave it
    # absent and use MAX. Literal SQL keeps identifiers out of runtime inputs.
    for statement in (
            """CREATE TRIGGER IF NOT EXISTS invalidate_shops_move_deadline_update
           AFTER UPDATE OF next_update ON shops BEGIN
               DELETE FROM settings WHERE setting_name = 'shops_move_deadline'; END""",
            """CREATE TRIGGER IF NOT EXISTS invalidate_shops_move_deadline_insert
           AFTER INSERT ON shops WHEN NEW.last_scraped IS NOT NULL BEGIN
               DELETE FROM settings WHERE setting_name = 'shops_move_deadline'; END""",
            """CREATE TRIGGER IF NOT EXISTS invalidate_guilds_move_deadline_update
           AFTER UPDATE OF next_update ON guilds BEGIN
               DELETE FROM settings WHERE setting_name = 'guilds_move_deadline'; END""",
            """CREATE TRIGGER IF NOT EXISTS invalidate_guilds_move_deadline_insert
           AFTER INSERT ON guilds WHEN NEW.last_scraped IS NOT NULL BEGIN
               DELETE FROM settings WHERE setting_name = 'guilds_move_deadline'; END""",
    ):
        conn.execute(statement)


def _mover_default_deadline_sql(table: str) -> str:
    """The feed schedule, or the legacy table fallback before the first sync."""
    # Empty and NA values mean the feed gave no schedule. Only a missing
    # setting falls back to the rows, whose deadlines may differ after a sync.
    return (
        "NULLIF(NULLIF(COALESCE((SELECT setting_value FROM settings "
        f"WHERE setting_name = '{table}_move_deadline'), "
        f"(SELECT MAX(NULLIF(NULLIF(next_update, ''), 'NA')) FROM {table})), ''), 'NA')"
    )


def _mover_sighting_deadline_sql(table: str) -> str:
    """Use a row deadline for older sightings, or fall back to the feed schedule.

    Fresh observations clear the row deadline when the feed has a schedule.
    """
    row_deadline = "NULLIF(NULLIF(next_update, ''), 'NA')"
    return (
        f"COALESCE(CASE WHEN learned_at IS NULL OR learned_at < {row_deadline} "
        f"THEN {row_deadline} END, {_mover_default_deadline_sql(table)})"
    )


def expire_moved_locations(conn: sqlite3.Connection, now: str) -> bool:
    """Clear shop/guild locations once their move time has passed (AUD-057).

    Every shop (or guild) moves at the time the bot reports, so after it any
    location seen before then is stale. Each row is judged against its own
    move time (``next_update``) if it predates that move. A sighting with no
    row deadline or one made at or after its row deadline uses the table's
    schedule. Peacekeepers Missions never move.

    Each table is cleared in one UPDATE, so a sync writing new rows (with a
    later move time) at the same moment cannot have them cleared by a
    deadline read earlier. Returns True if anything was cleared.
    """
    cleared = False
    for table in MOVER_TABLES:
        deadline = _mover_sighting_deadline_sql(table)
        missions = (
            " AND Name NOT LIKE 'Peacekeepers Mission%'" if table == "guilds" else ""
        )
        cur = conn.execute(
            f"UPDATE {table} SET `Column` = 'NA', Row = 'NA' "
            f"WHERE (`Column` <> 'NA' OR Row <> 'NA') AND {deadline} <= ? "
            f"AND (learned_at IS NULL OR learned_at < {deadline}){missions}",
            (now,),
        )
        cleared = cleared or cur.rowcount > 0
    return cleared


def next_move_time(conn: sqlite3.Connection, now: str) -> str | None:
    """The soonest shop/guild move time still in the future, if known."""
    upcoming = []
    for table in MOVER_TABLES:
        (move_at,) = (
            conn.execute(
                "SELECT MIN(deadline) FROM (SELECT "
                f"{_mover_default_deadline_sql(table)} AS deadline "
                "UNION ALL SELECT NULLIF(NULLIF(next_update, "
                f"''), 'NA') FROM {table}) WHERE deadline > ?",
                (now,),
            ).fetchone()
        )
        if move_at:
            upcoming.append(str(move_at))
    return min(upcoming, default=None)


# Standing on a guild: "You have come upon a hidden guild!<BR /><B>Allurists Guild
# 1</B>".
HIDDEN_GUILD_RE = re.compile(
    r"come upon a hidden guild!\s*(?:<br\s*/?>\s*)*<b>(?P<name>[^<]{1,80})</b>",
    re.IGNORECASE,
)


def fold_quotes(text: str | None) -> str:
    """Fold curly/backtick quotes to ASCII and collapse whitespace."""
    return re.sub(r"\s+", " ", (text or "").translate(_QUOTE_FOLDS)).strip()


def strip_quotes(text: str | None) -> str:
    """Fold quotes, then drop apostrophes and double quotes entirely.

    Catalog names drop apostrophes ("Hermans Scrolls") that the game prints
    ("Herman's Scrolls"), so matching ignores them on both sides.
    """
    return re.sub(r"['\"]", "", fold_quotes(text))


# Real location names (AUD-059). Each data source spells some locations its own
# way (AViewInTheDark retypes quotes and calls pawn shops "Porn", the bot's
# building seed dropped apostrophes), so every name is stored under its real
# spelling and the map only teaches locations. Names not listed keep their
# spelling. Keep in step with the scraper's CANONICAL_LOCATION_NAMES.
LOCATION_REAL_NAMES: dict[str, tuple[str, ...]] = {
    "shop": (
        "Ace Pawn",
        "Checkers Pawn Shop",
        "Dark Desires",
        "Discount Magic",
        "Discount Potions",
        "Discount Scrolls",
        "Herman's Scrolls",
        "Interesting Times",
        "McPotions",
        "Paper and Scrolls",
        "Potable Potions",
        "Potion Distillery",
        "Potionworks",
        "Reversi Pawn",
        "Scrollmania",
        "Scrolls 'n' Stuff",
        "Scrolls R Us",
        "Scrollworks",
        "Silver Apothecary",
        "Sparks",
        "Spinners Pawn",
        "The Magic Box",
        "The Potion Shoppe",
        "White Light",
        "Ye Olde Scrolles",
    ),
    "guild": (
        "Allurists Guild",
        "Empaths Guild",
        "Immolators Guild",
        "Thieves Guild",
        "Travellers Guild",
        "Peacekeepers Mission",
    ),
    "pub": (
        "Baker's Tavern",
        "Fiddler's Tavern",
        "Freeman's Tavern",
        "The Ferryman's Arms",
    ),
    "lair": ("D'dary Manor", "deaths embrace's Shadow Keep"),
}
# Whole-word misspellings fixed in any location name.
LOCATION_NAME_WORD_ALIASES: tuple[tuple[str, str], ...] = (("Porn", "Pawn"),)
# Tables and report kinds that share one list of real names.
_LOCATION_NAME_KINDS = {
    "shops": "shop",
    "guilds": "guild",
    "taverns": "pub",
    "tavern": "pub",
    "userbuildings": "lair",
}


def _apply_location_word_aliases(name: str) -> str:
    for wrong, right in LOCATION_NAME_WORD_ALIASES:
        name = re.sub(rf"\b{re.escape(wrong)}\b", right, name, flags=re.IGNORECASE)
    return name


def location_name_key(name: str | None) -> str:
    """Spelling-insensitive key: quotes, case, spacing and punctuation ignored."""
    return re.sub(
        r"[^0-9a-z]", "", _apply_location_word_aliases(fold_quotes(name)).casefold()
    )


_REAL_NAME_BY_KEY: dict[tuple[str, str], str] = {
    (kind, location_name_key(real)): real
    for kind, names in LOCATION_REAL_NAMES.items()
    for real in names
}


def _split_guild_number(kind: str, name: str) -> tuple[str, str]:
    if kind == "guild":
        numbered = re.match(r"^(.*?)\s+(\d+)$", name)
        if numbered:
            return numbered.group(1), " " + numbered.group(2)
    return name, ""


def real_location_name(kind: str, name: str | None) -> str:
    """Return the real spelling of ``name`` (a guild keeps its trailing number).

    ``kind`` is a building kind ("shop", "pub", "lair", ...) or a table name.
    """
    value = re.sub(r"\s+", " ", (name or "").strip())
    if not value:
        return value
    kind = _LOCATION_NAME_KINDS.get(kind, kind)
    base, suffix = _split_guild_number(kind, value)
    real = _REAL_NAME_BY_KEY.get((kind, location_name_key(base)))
    return (real or _apply_location_word_aliases(base)) + suffix


def is_listed_real_name(kind: str, name: str | None) -> bool:
    """Whether ``name`` is exactly a real name from LOCATION_REAL_NAMES."""
    kind = _LOCATION_NAME_KINDS.get(kind, kind)
    base, _suffix = _split_guild_number(kind, (name or "").strip())
    return _REAL_NAME_BY_KEY.get((kind, location_name_key(base))) == base


def merge_location_name_variants(conn: "sqlite3.Connection") -> int:
    """Store every location under its real name and merge spelling duplicates (AUD-059).

    Shops/guilds with the same real name collapse into the row that knows a
    location (then the newest sighting). Fixed buildings collapse per square.
    The shop catalog follows the shop names. Returns the number of rows
    removed or renamed.
    """
    cur = conn.cursor()
    changed = 0
    shop_names: dict[str, str] = {}  # spelling key -> the shop row's final name
    for table, kind in (("shops", "shop"), ("guilds", "guild")):
        groups: dict[str, list[tuple]] = {}
        for row in cur.execute(
                f"SELECT ID, Name, `Column`, Row, learned_at, last_scraped FROM {table}"
        ):
            groups.setdefault(
                location_name_key(real_location_name(kind, row[1])), []
            ).append(row)
        for members in groups.values():
            keeper = max(
                members,
                key=lambda r: (
                    str(r[2] or "NA").upper() != "NA"
                    and str(r[3] or "NA").upper() != "NA",
                    str(r[4] or ""),
                    str(r[5] or ""),
                    r[0],
                ),
            )
            name = next(
                (
                    real_location_name(kind, r[1])
                    for r in members
                    if is_listed_real_name(kind, real_location_name(kind, r[1]))
                ),
                real_location_name(kind, keeper[1]),
            )
            extra = [r[0] for r in members if r[0] != keeper[0]]
            if extra:
                cur.execute(
                    f"DELETE FROM {table} WHERE ID IN "
                    f"({', '.join('?' for _ in extra)})",
                    extra,
                )
                changed += len(extra)
            if keeper[1] != name:
                cur.execute(
                    f"UPDATE {table} SET Name = ? WHERE ID = ?", (name, keeper[0])
                )
                changed += 1
            if table == "shops":
                shop_names[location_name_key(name)] = name
    for table, kind in (
            ("taverns", "pub"),
            ("userbuildings", "lair"),
            ("banks", "bank"),
            ("transits", "transit"),
            ("placesofinterest", "placeofinterest"),
    ):
        by_square = {}
        for row in cur.execute(
                f"SELECT ID, Name, `Column`, Row FROM {table} ORDER BY ID"
        ):
            square = (canonical_street_label(row[2]), canonical_street_label(row[3]))
            by_square.setdefault(
                (location_name_key(real_location_name(kind, row[1])), square), []
            ).append(row)
        for members in by_square.values():
            keeper = members[0]
            name = next(
                (
                    real_location_name(kind, r[1])
                    for r in members
                    if is_listed_real_name(kind, real_location_name(kind, r[1]))
                ),
                real_location_name(kind, keeper[1]),
            )
            extra = [r[0] for r in members[1:]]
            if extra:
                cur.execute(
                    f"DELETE FROM {table} WHERE ID IN "
                    f"({', '.join('?' for _ in extra)})",
                    extra,
                )
                changed += len(extra)
            if keeper[1] != name:
                cur.execute(
                    f"UPDATE {table} SET Name = ? WHERE ID = ?", (name, keeper[0])
                )
                changed += 1
    # The catalog follows the shop rows, so the Damage Calculator's exact-name
    # lookup still finds the inventory of a merged unlisted spelling.
    for (shop_name,) in cur.execute(
            "SELECT DISTINCT shop_name FROM shop_items WHERE shop_name IS NOT NULL"
    ).fetchall():
        real = real_location_name("shop", shop_name)
        real = shop_names.get(location_name_key(real), real)
        if real != shop_name:
            cur.execute(
                "UPDATE shop_items SET shop_name = ? WHERE shop_name = ?",
                (real, shop_name),
            )
            changed += 1
    return changed


def barman_tip_pattern(name: str) -> re.Pattern:
    """
    Match '<name>[,] [is] right by|next to <column> and <row>[ today].' in
    strip_quotes() text.
    """
    return re.compile(
        rf"(?<!\w){re.escape(strip_quotes(name))},? (?:is )?right (?:by|next to) "
        r"(?P<col>[^.,]+?) and (?P<row>[^.,]+?)(?: today)?\.",
        re.IGNORECASE,
    )


def street_aliases(name: str) -> list[str]:
    """Return the canonical street label and any accepted database aliases."""
    canonical = CITY_LIMIT_ALIASES.get(name, name)
    return [
        canonical,
        *[alias for alias, target in CITY_LIMIT_ALIASES.items() if target == canonical],
    ]


def canonical_intersection_label(col: str, row: str) -> str:
    """Format an intersection using canonical display names."""
    return f"{canonical_street_label(col)} & {canonical_street_label(row)}"


def canonical_street_names_by_coordinate(streets: dict[str, int]) -> dict[int, str]:
    """Map each coordinate to its first (canonical) street name.

    ``load_data`` reads streets in ID order, and the explicit alias preference
    preserves ID 1 for the coordinate shared by each abbreviated/full pair.
    """
    names: dict[int, str] = {}
    for name, coordinate in streets.items():
        current = names.get(coordinate)
        if current is None or (
                current in CITY_LIMIT_ALIASES and name not in CITY_LIMIT_ALIASES
        ):
            names[coordinate] = name
    return names


# After triggering a scrape we poll locations.json until its "last_updated"
# field advances (i.e. the bot finished), instead of a fixed blind sleep.
REFRESH_POLL_MAX_SECONDS = 20.0
REFRESH_POLL_INTERVAL_SECONDS = 1.5

# -----------------------
# Crowdsourced location reporting (report-back)
# -----------------------

# Endpoint that receives locations this client discovers on the game page, so
# the scraper bot can keep shared data current between AVITD reveal cycles.
# Gated by the user's opt-in preference; POST is fire-and-forget and any
# failure is logged, never fatal. The endpoint is provided by the deployed
# report-back service.
REPORT_LOCATION_URL = "https://lollis-home.ddns.net/api/report-location"

# Version of REPORTING_CONSENT_TEXT a user agreed to (stored with the opt-in).
# Bump it whenever the terms change, so existing opt-ins are asked again.
# 1 = original prompt (said positions were never sent); 2 = positions sent;
# 3 = optional reporter credit added to the prompt.
REPORTING_TERMS_VERSION = 3

# Shown at the first-run prompt and whenever reporting is turned on in Settings.
# Keep in step with README "Data and privacy".
REPORTING_CONSENT_TEXT = (
    "While this is on, the app shares the shop, guild, and other building "
    "locations you find with the map's update bot, so everyone's map stays "
    "current between reveal cycles.\n\n"
    "Each report contains only the building's kind, name, and streets, the "
    "time it was seen (UTC), an anonymous ID for this installation, and the "
    "app version. It never includes your coins or login details, and it "
    "includes a character name only if you choose to credit your reports "
    "below.\n\n"
    "Because a building is reported where you find it, including a guild you "
    "are standing on, a report can show roughly where your character was at "
    "that time.\n\n"
    "Nothing is sent unless you turn this on. You can turn it off anytime under "
    "Settings → “Contribute Discovered Locations”."
)

# Optional reporter credit, chosen in the same dialog as the reporting opt-in
# (first-run prompt and Settings → “Contribute Discovered Locations”). The
# chosen name is sent as each report's ``credit`` and published with the
# location. The API drops a credit longer than its 64-character field limit
# (MAX_FIELD_LEN in the bot's wsgi_handler.py), so the dialog caps it there.
REPORT_CREDIT_MAX_LEN = 64

REPORT_CREDIT_EXPLANATION = (
    "Optional: credit the locations you share to a character. Pick any "
    "character, for example your main when a thrall collects tips in a bar, "
    "or type a name. The name is published with each location in the shared "
    "map data, so anyone can see that this character reported it, and "
    "roughly where and when. To change it later, turn Contribute Discovered "
    "Locations off and on again."
)

# Timeout (seconds) for the report POST. Kept short so a slow/down endpoint
# never delays page processing.
REPORT_TIMEOUT = 5


def clean_report_credit(value: object) -> str:
    """Return a credit name trimmed, single-spaced and within the API limit."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:REPORT_CREDIT_MAX_LEN]


# -----------------------
# Minimap colors from the in-game CSS
# -----------------------

# Which in-game CSS selector supplies each minimap color (its background-color).
# The minimap reads the active/custom CSS first and falls back to the default
# palette below. Keys with no game-CSS equivalent (guild, alley, ...) are left
# to the theme's color_mappings.
CSS_MINIMAP_SELECTORS = {
    "background": "body",
    "bank": "span.bank",
    "tavern": "span.pub",
    "transit": "span.transit",
    "shop": "span.shop",
    "user_building": "span.lair",
    "placesofinterest": "span.arena",
    "alchemy": "span.alchemy",
    "bind": "span.bind",
    "sever": "span.sever",
    "graveyard": "span.grave",
    "intersect": "span.intersect",
    "street": "td.street",
    "alley": "td.city",
    "edge": "td.cityblock",
}

# RBC's stock blood.css palette - the default when the active CSS doesn't
# specify a given selector, so the minimap reads like the real in-game map.
DEFAULT_MINIMAP_COLORS = {
    "bank": "#0000ff",
    "tavern": "#887700",
    "transit": "#880000",
    "shop": "#004488",
    "user_building": "#660022",
    "placesofinterest": "#ff0000",
    "alchemy": "#660022",
    "bind": "transparent",
    "sever": "transparent",
    "graveyard": "#888888",
    "intersect": "#008800",
    "street": "#444444",
    "alley": "#000000",
    "edge": "#0000dd",
}

# -----------------------
# Logging Configuration
# -----------------------

DEFAULT_LOG_LEVEL = logging.DEBUG
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"


def get_logging_level_from_db(default: int = logging.INFO) -> int:
    """Retrieve logging level from the settings table, with safe fallback."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT setting_value FROM settings WHERE setting_name = 'log_level'"
            )
            row = cursor.fetchone()
            if row:
                return int(row[0])
    except sqlite3.OperationalError as exc:
        # The schema is created after logging is configured. A missing settings
        # table is therefore expected on a first launch, not an application
        # failure worth printing to stderr.
        if "no such table" not in str(exc).lower():
            print(f"Failed to load log level from DB: {exc}", file=sys.stderr)
    except Exception as exc:
        print(f"Failed to load log level from DB: {exc}", file=sys.stderr)
    return default


# -----------------------
# Keybinding Defaults
# -----------------------

DEFAULT_KEYBINDS = {
    "move_up": "W",
    "move_down": "S",
    "move_left": "A",
    "move_right": "D",
    "zoom_in": "PageUp",
    "zoom_out": "PageDown",
}

# -----------------------
# Building Metadata
# -----------------------

BUILDING_CLASS_MAP = {
    "bank": {"table": "banks", "name_col": "Name"},
    "pub": {"table": "taverns", "name_col": "Name"},
    "shop": {"table": "shops", "name_col": "Name"},
    "transit": {"table": "transits", "name_col": "Name"},
    "arena": {"table": "placesofinterest", "name_col": "Name"},
    "grave": {"table": "placesofinterest", "name_col": "Name"},
    "lair": {"table": "userbuildings", "name_col": "Name"},
    "alchemy": {"table": "placesofinterest", "name_col": "Name"},
    # intentionally excluded: pk, human variants, object, sewer, bind, intersect
}

# -----------------------
# Dependency Metadata (Validation Only)
# -----------------------

required_modules = {
    "PySide6.QtCore": "PySide6",
    "PySide6.QtGui": "PySide6",
    "PySide6.QtNetwork": "PySide6",
    "PySide6.QtWebChannel": "PySide6",
    "PySide6.QtWebEngineWidgets": "PySide6",
    "PySide6.QtWidgets": "PySide6",
    "bs4": "beautifulsoup4",
    "keyring": "keyring",
    "requests": "requests",
}

# -----------------------
# Third-Party Imports
# -----------------------

import requests
if not IS_ANDROID:
    import keyring
from bs4 import BeautifulSoup

from PySide6.QtCore import (
    QByteArray,
    QDateTime,
    QEasingCurve,
    QEvent,
    QMetaObject,
    QMimeData,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Slot as pyqtSlot,
    QObject,
    Signal,
    QThread,
)

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QScroller,
    QSplashScreen,
    QStyle,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QInputDialog,
    QSizePolicy,
    QStackedWidget,
    QSplitter,
)


class AndroidComboPopupFilter(QtCore.QObject):
    """Android: open an editable combo's list on an arrow tap.

    An editable QComboBox gives the tap to its line edit, which opens the
    keyboard instead of the list. A tap in the arrow area opens the list
    after the finger lifts, so the same tap cannot pick an item.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._armed = None

    def eventFilter(self, source, event):
        """Open the list when the combo arrow receives a tap."""
        if IS_ANDROID and isinstance(source, QComboBox):
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress:
                try:
                    x_pos = event.position().x()
                except AttributeError:
                    x_pos = event.pos().x()
                width = max(1, source.width())
                arrow_zone = min(64, max(40, width // 6))
                if x_pos >= width - arrow_zone:
                    self._armed = source
                    return True
            elif etype == QEvent.Type.MouseButtonRelease:
                if self._armed is source:
                    self._armed = None
                    QTimer.singleShot(0, source.showPopup)
                    return True
        return super().eventFilter(source, event)


if IS_ANDROID:
    # PySide6 Android wheel has no QtWebEngine/QtNetwork/keyring; use the
    # validated Android backends through a QWebEngine-compatible shim.
    from android_web_shim import (
        QNetworkCookie,
        QWebChannel,
        QWebEngineCookieStore,
        QWebEnginePage,
        QWebEngineProfile,
        QWebEngineSettings,
        QWebEngineView,
        install_keyring_adapter,
    )

    keyring = install_keyring_adapter()
else:
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import (
        QWebEngineCookieStore,
        QWebEnginePage,
        QWebEngineProfile,
        QWebEngineSettings,
    )
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtNetwork import QNetworkCookie


# -----------------------
# Web page navigation tracking
# -----------------------


class NavigationTrackingPage(QWebEnginePage):
    """Web page that records how the latest main-frame document was reached.

    Location learning must skip pages shown again from history (Back/Forward),
    which can name a shop or guild location that has since moved, but must
    still learn from reloads, links and form submissions.
    """

    def __init__(self, profile, parent=None):
        super().__init__(profile, parent)
        self.last_main_frame_navigation = None
        self.main_frame_navigation_id = 0

    def acceptNavigationRequest(
        self,
        url,
        navigation_type,
        is_main_frame
    ):  # noqa: N802 (Qt override)
        """Track main-frame navigation before delegating the request to Qt."""
        if is_main_frame:
            self.last_main_frame_navigation = navigation_type
            self.main_frame_navigation_id += 1
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


def is_history_navigation(navigation_type) -> bool:
    """True for a Back/Forward traversal to a previously shown page."""
    return navigation_type == QWebEnginePage.NavigationType.NavigationTypeBackForward


# -----------------------
# Credential storage
# -----------------------

SERVICE_NAME = "RBC Community Map"
KEYRING_TIMEOUT = 3
_linux_keyring_lock = Lock()
_linux_keyring_disabled = False


class CredentialStoreError(RuntimeError):
    """Raised when the configured operating-system keyring cannot be used."""


def _username(namespace: str, identifier: str) -> str:
    """Return a stable, non-sensitive keyring account name."""
    digest = hashlib.sha256(f"{namespace}\0{identifier}".encode()).hexdigest()
    return f"{namespace}:{digest}"


def _probe_secret_service_backend(backend) -> None:
    """Check one Secret Service collection without creating or unlocking it."""
    try:
        import secretstorage
    except ImportError as exc:
        raise CredentialStoreError(
            "Secret Service requires SecretStorage and its dependencies."
        ) from exc

    with secretstorage.dbus_init() as bus:
        collection = secretstorage.Collection(
            bus,
            getattr(
                backend,
                "preferred_collection",
                "/org/freedesktop/secrets/aliases/default",
            ),
        )
        if collection.is_locked():
            raise CredentialStoreError(
                "Unlock the Secret Service collection before using saved credentials."
            )


def _require_unlocked_secret_service(
    _operation_name=None, service=None, account=None
) -> None:
    """Check Secret Service before a chained read can fall through to it."""
    backend = keyring.get_keyring()
    if type(backend).__module__ == "keyring.backends.SecretService":
        # noinspection PyTypeChecker
        _probe_secret_service_backend(backend)
        return
    if type(backend).__module__ != "keyring.backends.chainer":
        return
    for candidate in getattr(backend, "backends", ()):
        if type(candidate).__module__ == "keyring.backends.SecretService":
            _probe_secret_service_backend(candidate)
            return
        get_password = getattr(candidate, "get_password", None)
        if get_password is not None and get_password(service, account) is not None:
            return


def _run_keyring(operation, on_timeout=None, preflight=None):
    """Bound Linux keyring calls and quarantine a backend that hangs."""
    global _linux_keyring_disabled
    if IS_ANDROID or not sys.platform.startswith("linux"):
        return operation()

    with _linux_keyring_lock:
        if _linux_keyring_disabled:
            raise CredentialStoreError(
                "OS credential store timed out earlier. Restart the app to retry."
            )
        result = Future()

        def run():
            """
            Deliver the background operation's result or exception to the waiting
            thread.
            """
            try:
                if preflight is None:
                    _require_unlocked_secret_service()
                else:
                    _require_unlocked_secret_service(*preflight)
                result.set_result(operation())
            except Exception as error:
                result.set_exception(error)

        Thread(target=run, daemon=True).start()
        try:
            return result.result(timeout=KEYRING_TIMEOUT)
        except TimeoutError as exc:
            if on_timeout is not None and on_timeout():
                return result.result()
            _linux_keyring_disabled = True
            raise CredentialStoreError(
                "OS credential store did not respond. Check Secret Service and restart "
                "the app."
            ) from exc


def set_secret(namespace: str, identifier: str, value: str) -> None:
    """Store a secret and verify that the keyring can read it back."""
    if not isinstance(value, str) or not value:
        raise CredentialStoreError("refusing to store an empty or non-text secret")
    account = _username(namespace, identifier)
    abandoned = Event()
    state_lock = RLock()
    committed = False

    def compensate(previous):
        """Restore the previous secret after an abandoned write."""
        if previous is None:
            keyring.delete_password(SERVICE_NAME, account)
        else:
            keyring.set_password(SERVICE_NAME, account, previous)

    def handle_timeout():
        """Mark the write as abandoned so a late completion can be undone."""
        nonlocal committed
        with state_lock:
            if committed:
                return True
            abandoned.set()
            return False

    def write_and_verify():
        """Read back the new secret before treating the write as committed."""
        nonlocal committed
        previous = keyring.get_password(SERVICE_NAME, account)
        if abandoned.is_set():
            return
        write_completed = False
        try:
            keyring.set_password(SERVICE_NAME, account, value)
            write_completed = True
            if abandoned.is_set():
                with state_lock:
                    must_compensate = not committed
                if must_compensate:
                    compensate(previous)
                return
            if keyring.get_password(SERVICE_NAME, account) != value:
                raise CredentialStoreError("keyring write verification failed")
            with state_lock:
                if abandoned.is_set():
                    must_compensate = True
                else:
                    committed = True
                    must_compensate = False
            if must_compensate:
                compensate(previous)
        except Exception:
            if write_completed:
                should_restore = False
                with state_lock:
                    should_restore = not committed
                    if should_restore:
                        # noinspection PyUnreachableCode
                        abandoned.set()
                if should_restore:
                    # noinspection PyUnreachableCode
                    compensate(previous)
            raise

    try:
        _run_keyring(
            write_and_verify,
            on_timeout=handle_timeout,
            preflight=("set", SERVICE_NAME, account),
        )
    except CredentialStoreError:
        raise
    except Exception as exc:  # keyring backends expose different exception types
        raise CredentialStoreError(f"OS credential store unavailable: {exc}") from exc


def get_secret(namespace: str, identifier: str) -> str | None:
    """Load a secret, or return ``None`` when no entry exists."""
    try:
        account = _username(namespace, identifier)
        return _run_keyring(
            lambda: keyring.get_password(SERVICE_NAME, account),
            preflight=("get", SERVICE_NAME, account),
        )
    except Exception as exc:
        raise CredentialStoreError(f"OS credential store unavailable: {exc}") from exc


def delete_secret(namespace: str, identifier: str) -> None:
    """Delete a secret when the backend supports deletion of an existing entry."""
    account = _username(namespace, identifier)

    def delete_if_present():
        """Treat an already absent secret as a successful deletion."""
        if keyring.get_password(SERVICE_NAME, account) is not None:
            keyring.delete_password(SERVICE_NAME, account)

    try:
        _run_keyring(
            delete_if_present,
            preflight=("delete", SERVICE_NAME, account),
        )
    except Exception as exc:
        raise CredentialStoreError(f"OS credential store unavailable: {exc}") from exc


CHARACTER_SECRET_NAMESPACE = "character-password"
COOKIE_SECRET_NAMESPACE = "cookie-value"
CREDENTIAL_NAMESPACE_SETTING = "credential_namespace"
CREDENTIAL_NAMESPACE = None
SECRETS_MIGRATED = False

# Match both known sign-in forms without matching account password changes.
LOGIN_FORM_FIELDS = (("iam", "passwd"), ("username", "password"))
LOGIN_FORM_FINDER_JS = f"""
(() => {{
    if (location.origin !== 'https://quiz.ravenblack.net') return null;
    const fieldPairs = {json.dumps(LOGIN_FORM_FIELDS)};
    for (const form of document.querySelectorAll('form')) {{
        for (const [userName, passName] of fieldPairs) {{
            const user = form.querySelector(`input[name="${{userName}}"]`);
            const pass = form.querySelector(`input[name="${{passName}}"]`);
            if (user && pass) return {{form, user, pass}};
        }}
    }}
    return null;
}})()
"""

# Draw the minimap navigation lines over the 3x3 city grid in the game page.
# The page's grid cells carry hidden x/y move coordinates; those are one less
# than the map coordinates used by the minimap (player square, destinations).
# Lines are clipped to the grid table and never take pointer input, so the
# move forms stay usable.
WEB_NAV_LINES_JS = r"""
function (payload) {
    var NS = "http://www.w3.org/2000/svg";
    function clearOverlay() {
        var node = document.getElementById("rbc-nav-lines");
        if (node && node.parentNode) node.parentNode.removeChild(node);
    }
    function render(data) {
        window.__rbcNavLinesPayload = data;
        if (!data || !data.lines || !data.lines.length) {
            clearOverlay();
            return "cleared";
        }
        // The view can be hidden during startup (0x0 viewport). Do not store
        // stale coordinates; retry until the view has a real size.
        if (!(window.innerWidth > 0) || !(window.innerHeight > 0)) {
            clearOverlay();
            if (!window.__rbcNavLinesRetry) {
                window.__rbcNavLinesRetry = window.setTimeout(function () {
                    window.__rbcNavLinesRetry = 0;
                    if (window.__rbcNavLinesPayload) {
                        try {
                            window.__rbcNavLinesRender(
                                window.__rbcNavLinesPayload
                            );
                        } catch (e) {}
                    }
                }, 500);
            }
            return "hidden";
        }
        var table = document.querySelector("table table");
        if (!table) {
            clearOverlay();
            return "no table";
        }
        var tds = Array.prototype.slice.call(table.querySelectorAll("td"));
        var colSamples = {}, rowSamples = {}, cellCount = 0;
        for (var i = 0; i < tds.length; i++) {
            var xi = tds[i].querySelector('input[name="x"]');
            var yi = tds[i].querySelector('input[name="y"]');
            if (!xi || !yi) continue;
            var fx = parseInt(xi.value, 10);
            var fy = parseInt(yi.value, 10);
            if (isNaN(fx) || isNaN(fy)) continue;
            var rc = tds[i].getBoundingClientRect();
            if (!(rc.width > 0) || !(rc.height > 0)) continue;
            if (!colSamples[fx]) colSamples[fx] = [];
            if (!rowSamples[fy]) rowSamples[fy] = [];
            colSamples[fx].push(rc.left + rc.width / 2);
            rowSamples[fy].push(rc.top + rc.height / 2);
            cellCount++;
        }
        if (cellCount < 4) {
            clearOverlay();
            return "no grid";
        }
        function average(values) {
            var total = 0;
            for (var n = 0; n < values.length; n++) total += values[n];
            return total / values.length;
        }
        function axisPositions(samples) {
            var keys = Object.keys(samples).map(Number).sort(function (a, b) {
                return a - b;
            });
            var positions = {};
            for (var i = 0; i < keys.length; i++) {
                positions[keys[i]] = average(samples[keys[i]]);
            }
            return { keys: keys, pos: positions };
        }
        var colAxis = axisPositions(colSamples);
        var rowAxis = axisPositions(rowSamples);
        function axisPos(axis, value) {
            var keys = axis.keys;
            if (axis.pos[value] !== undefined) return axis.pos[value];
            if (!keys.length) return 0;
            if (keys.length === 1) {
                return axis.pos[keys[0]] + (value - keys[0]) * 100;
            }
            var first = keys[0], last = keys[keys.length - 1];
            if (value < first) {
                var step = (axis.pos[keys[1]] - axis.pos[first]) /
                    (keys[1] - first);
                return axis.pos[first] + (value - first) * step;
            }
            var prev = keys[keys.length - 2];
            var endStep = (axis.pos[last] - axis.pos[prev]) / (last - prev);
            return axis.pos[last] + (value - last) * endStep;
        }
        var tr = table.getBoundingClientRect();
        var svg = document.getElementById("rbc-nav-lines");
        if (!svg) {
            svg = document.createElementNS(NS, "svg");
            svg.setAttribute("id", "rbc-nav-lines");
            svg.setAttribute("aria-hidden", "true");
            svg.style.position = "fixed";
            svg.style.left = "0";
            svg.style.top = "0";
            svg.style.pointerEvents = "none";
            svg.style.zIndex = "2147482000";
            svg.style.overflow = "hidden";
            (document.body || document.documentElement).appendChild(svg);
        }
        // The app can zoom the page with CSS zoom on the root element
        // (Android default 0.75). Rects and fixed elements are then scaled
        // by that zoom, so cancel it on the overlay to keep SVG coordinates
        // in viewport pixels.
        var pageZoom = 1;
        try {
            var parsedZoom = parseFloat(
                window.getComputedStyle(document.documentElement).zoom
            );
            if (isFinite(parsedZoom) && parsedZoom > 0) pageZoom = parsedZoom;
        } catch (e) {}
        svg.style.width = window.innerWidth + "px";
        svg.style.height = window.innerHeight + "px";
        svg.style.zoom = pageZoom === 1 ? "" : String(1 / pageZoom);
        while (svg.firstChild) svg.removeChild(svg.firstChild);
        var defs = document.createElementNS(NS, "defs");
        var clip = document.createElementNS(NS, "clipPath");
        clip.setAttribute("id", "rbc-nav-lines-clip");
        var rect = document.createElementNS(NS, "rect");
        rect.setAttribute("x", tr.left);
        rect.setAttribute("y", tr.top);
        rect.setAttribute("width", tr.width);
        rect.setAttribute("height", tr.height);
        clip.appendChild(rect);
        defs.appendChild(clip);
        svg.appendChild(defs);
        var group = document.createElementNS(NS, "g");
        group.setAttribute("clip-path", "url(#rbc-nav-lines-clip)");
        var colorRe = /^#[0-9a-fA-F]{3,8}$/;
        for (var k = 0; k < data.lines.length; k++) {
            var ln = data.lines[k];
            if (!ln || !colorRe.test(String(ln.color))) continue;
            var line = document.createElementNS(NS, "line");
            line.setAttribute("x1", axisPos(colAxis, ln.x1 - 1));
            line.setAttribute("y1", axisPos(rowAxis, ln.y1 - 1));
            line.setAttribute("x2", axisPos(colAxis, ln.x2 - 1));
            line.setAttribute("y2", axisPos(rowAxis, ln.y2 - 1));
            line.setAttribute("stroke", ln.color);
            line.setAttribute("stroke-width", "3");
            line.setAttribute("stroke-linecap", "round");
            line.setAttribute("opacity", "0.9");
            group.appendChild(line);
        }
        svg.appendChild(group);
        return "ok";
    }
    window.__rbcNavLinesRender = render;
    if (!window.__rbcNavLinesHooked) {
        window.__rbcNavLinesHooked = true;
        var redraw = function () {
            if (window.__rbcNavLinesPayload) {
                try {
                    window.__rbcNavLinesRender(window.__rbcNavLinesPayload);
                } catch (e) {}
            }
        };
        window.addEventListener("resize", redraw);
        window.addEventListener("scroll", redraw, true);
        // Redraw when the app changes the page zoom (root CSS zoom).
        try {
            if (window.MutationObserver) {
                new MutationObserver(redraw).observe(
                    document.documentElement,
                    { attributes: true, attributeFilter: ["style"] }
                );
            }
        } catch (e) {}
    }
    return render(payload);
}
"""


# 8-direction touch pad for the game page on Android. It is a fixed HTML/CSS
# overlay on top of the game page; each button submits the move form of that
# neighboring cell (same form submit as the keyboard keybindings). It cancels
# the app's CSS page zoom like the route-line overlay so it stays on screen.
ANDROID_TOUCH_PAD_JS = r"""
function (payload) {
    var ID = "rbc-touch-pad";
    function remove() {
        var node = document.getElementById(ID);
        if (node && node.parentNode) node.parentNode.removeChild(node);
    }
    function submitMove(index) {
        var table = document.querySelector("table table");
        if (!table) return "No table";
        var spaces = Array.prototype.slice.call(table.querySelectorAll("td"));
        if (spaces.length !== 9) return "Invalid grid";
        var target = spaces[index];
        if (!target) return "Invalid target";
        var form = target.querySelector(
            'form[action="/blood.pl"][method="POST"]'
        );
        if (!form) return "No form";
        form.submit();
        return "Move submitted";
    }
    window.__rbcTouchPadSubmit = submitMove;
    if (!payload || !payload.enabled) {
        window.__rbcTouchPadEnabled = false;
        remove();
        return "off";
    }
    window.__rbcTouchPadEnabled = true;
    var pad = document.getElementById(ID);
    if (!pad) {
        pad = document.createElement("div");
        pad.id = ID;
        pad.style.position = "fixed";
        pad.style.right = "12px";
        pad.style.bottom = "12px";
        pad.style.display = "grid";
        pad.style.gridTemplateColumns = "repeat(3, 46px)";
        pad.style.gridTemplateRows = "repeat(3, 46px)";
        pad.style.gap = "4px";
        pad.style.zIndex = "2147482100";
        pad.style.opacity = "0.85";
        pad.style.touchAction = "none";
        pad.style.pointerEvents = "auto";
        var cells = [
            [0, "\u2196"], [1, "\u2191"], [2, "\u2197"],
            [3, "\u2190"], [4, ""], [5, "\u2192"],
            [6, "\u2199"], [7, "\u2193"], [8, "\u2198"]
        ];
        for (var i = 0; i < cells.length; i++) {
            var idx = cells[i][0];
            var cell = document.createElement("button");
            cell.type = "button";
            cell.style.width = "46px";
            cell.style.height = "46px";
            cell.style.padding = "0";
            cell.style.border = "1px solid rgba(255,255,255,0.55)";
            cell.style.borderRadius = "8px";
            cell.style.background = "rgba(0,0,0,0.62)";
            cell.style.color = "#ffffff";
            cell.style.fontSize = "20px";
            cell.style.fontWeight = "700";
            cell.style.lineHeight = "46px";
            cell.style.touchAction = "manipulation";
            cell.style.userSelect = "none";
            cell.style.webkitUserSelect = "none";
            if (idx === 4) {
                cell.textContent = "\u2022";
                cell.style.opacity = "0.45";
                cell.disabled = true;
            } else {
                cell.textContent = cells[i][1];
                cell.setAttribute("aria-label", "Move " + cells[i][1]);
                cell.addEventListener("click", (function (moveIndex) {
                    return function (ev) {
                        ev.preventDefault();
                        submitMove(moveIndex);
                    };
                })(idx));
            }
            pad.appendChild(cell);
        }
        (document.body || document.documentElement).appendChild(pad);
    }
    function applyZoom() {
        var pageZoom = 1;
        try {
            var parsed = parseFloat(
                window.getComputedStyle(document.documentElement).zoom
            );
            if (isFinite(parsed) && parsed > 0) pageZoom = parsed;
        } catch (e) {}
        pad.style.zoom = pageZoom === 1 ? "" : String(1 / pageZoom);
    }
    applyZoom();
    window.__rbcTouchPadRender = function (data) {
        var payload2 = data || { enabled: true };
        if (!payload2.enabled) {
            window.__rbcTouchPadEnabled = false;
            remove();
            return "off";
        }
        applyZoom();
        return "on";
    };
    if (!window.__rbcTouchPadHooked) {
        window.__rbcTouchPadHooked = true;
        var redrawPad = function () {
            if (window.__rbcTouchPadEnabled &&
                    document.getElementById(ID) &&
                    window.__rbcTouchPadRender) {
                try {
                    window.__rbcTouchPadRender({ enabled: true });
                } catch (e) {}
            }
        };
        window.addEventListener("resize", redrawPad);
        try {
            if (window.MutationObserver) {
                new MutationObserver(redrawPad).observe(
                    document.documentElement,
                    { attributes: true, attributeFilter: ["style"] }
                );
            }
        } catch (e) {}
    }
    return "on";
}
"""


def ensure_credential_namespace(connection: sqlite3.Connection) -> str:
    """Load or create the persistent namespace owned by this database."""
    global CREDENTIAL_NAMESPACE
    row = connection.execute(
        "SELECT setting_value FROM settings WHERE setting_name = ?",
        (CREDENTIAL_NAMESPACE_SETTING,),
    ).fetchone()
    if row and row[0]:
        CREDENTIAL_NAMESPACE = str(row[0])
        return CREDENTIAL_NAMESPACE

    CREDENTIAL_NAMESPACE = uuid.uuid4().hex
    connection.execute(
        "INSERT INTO settings (setting_name, setting_value) VALUES (?, ?)",
        (CREDENTIAL_NAMESPACE_SETTING, CREDENTIAL_NAMESPACE),
    )
    return CREDENTIAL_NAMESPACE


def _credential_namespace(credential_namespace: str | None = None) -> str:
    """Return the active database namespace, requiring initialization first."""
    namespace = credential_namespace or CREDENTIAL_NAMESPACE
    if not namespace:
        raise CredentialStoreError("credential namespace has not been initialized")
    return namespace


def character_secret_id(
    character_id: int, credential_namespace: str | None = None
) -> str:
    """Return the credential identifier for a character row."""
    return f"{_credential_namespace(credential_namespace)}:{character_id}"


def cookie_secret_id(cookie_id: int, credential_namespace: str | None = None) -> str:
    """Return the credential identifier for a cookie row."""
    return f"{_credential_namespace(credential_namespace)}:{cookie_id}"


def _migrate_legacy_secret(
    secret_namespace: str,
    namespaced_identifier: str,
    legacy_identifier: str,
) -> str | None:
    """Move a pre-namespaced keyring entry after the new key is verified."""
    legacy_value = get_secret(secret_namespace, legacy_identifier)
    if legacy_value is None:
        return None
    set_secret(secret_namespace, namespaced_identifier, legacy_value)
    if get_secret(secret_namespace, namespaced_identifier) != legacy_value:
        raise CredentialStoreError("credential namespace migration verification failed")
    try:
        delete_secret(secret_namespace, legacy_identifier)
    except CredentialStoreError:
        logging.warning(
            "Could not remove legacy credential entry for %s", legacy_identifier
        )
    return legacy_value


def load_character_secret(
    connection: sqlite3.Connection, character_id: int, stored_value: str | None
) -> str | None:
    """Load a character password and migrate legacy plaintext when possible."""
    global SECRETS_MIGRATED
    if SQLITE_CREDENTIAL_STORAGE:
        return stored_value
    if stored_value:
        try:
            set_secret(
                CHARACTER_SECRET_NAMESPACE,
                character_secret_id(character_id),
                stored_value,
            )
            connection.execute("PRAGMA secure_delete = ON")
            connection.execute(
                "UPDATE characters SET password = NULL WHERE id = ?", (character_id,)
            )
            connection.commit()
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            SECRETS_MIGRATED = True
            logging.info(
                "Migrated character %s password to the OS credential store",
                character_id,
            )
        except CredentialStoreError as exc:
            logging.error(
                "Could not migrate character %s password: %s", character_id, exc
            )
            return None
        return stored_value

    try:
        identifier = character_secret_id(character_id)
        secret = get_secret(CHARACTER_SECRET_NAMESPACE, identifier)
        if secret is None:
            secret = _migrate_legacy_secret(
                CHARACTER_SECRET_NAMESPACE,
                identifier,
                str(character_id),
            )
        return secret
    except CredentialStoreError as exc:
        logging.error("Could not load character %s password: %s", character_id, exc)
        return None


def store_character_secret(character_id: int, password: str) -> str | None:
    """Return the value to persist in the selected profile's password column."""
    if not password:
        raise CredentialStoreError("refusing to store an empty password")
    if SQLITE_CREDENTIAL_STORAGE:
        return password
    set_secret(CHARACTER_SECRET_NAMESPACE, character_secret_id(character_id), password)
    return None


def load_cookie_secret(
    connection: sqlite3.Connection,
    cookie_id: int,
    name: str,
    _domain: str,
    _path: str,
    stored_value: str | None,
) -> str | None:
    """Load a cookie value and migrate legacy plaintext when possible."""
    global SECRETS_MIGRATED
    if SQLITE_CREDENTIAL_STORAGE:
        return stored_value
    identifier = cookie_secret_id(cookie_id)
    if stored_value:
        try:
            set_secret(COOKIE_SECRET_NAMESPACE, identifier, stored_value)
            connection.execute("PRAGMA secure_delete = ON")
            connection.execute(
                "UPDATE cookies SET value = NULL WHERE id = ?", (cookie_id,)
            )
            connection.commit()
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            SECRETS_MIGRATED = True
            logging.info("Migrated cookie '%s' to the OS credential store", name)
        except CredentialStoreError as exc:
            logging.error("Could not migrate cookie '%s': %s", name, exc)
            return None
        return stored_value

    try:
        secret = get_secret(COOKIE_SECRET_NAMESPACE, identifier)
        if secret is None:
            secret = _migrate_legacy_secret(
                COOKIE_SECRET_NAMESPACE,
                identifier,
                str(cookie_id),
            )
        return secret
    except CredentialStoreError as exc:
        logging.error("Could not load cookie '%s': %s", name, exc)
        return None


def store_cookie_secret(
    connection: sqlite3.Connection, cookie_id: int, value: str
) -> None:
    """Persist the cookie value using the configured credential backend."""
    if not value:
        raise CredentialStoreError("refusing to store an empty cookie")
    if SQLITE_CREDENTIAL_STORAGE:
        connection.execute(
            "UPDATE cookies SET value = ? WHERE id = ?", (value, cookie_id)
        )
    else:
        set_secret(COOKIE_SECRET_NAMESPACE, cookie_secret_id(cookie_id), value)


def vacuum_migrated_secrets(connection: sqlite3.Connection) -> None:
    """Scrub old plaintext pages after a successful credential migration."""
    global SECRETS_MIGRATED
    if not SECRETS_MIGRATED:
        return
    try:
        connection.commit()
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute("VACUUM")
        SECRETS_MIGRATED = False
        logging.info("Scrubbed migrated credential data from the SQLite file")
    except sqlite3.Error as exc:
        logging.warning("Could not vacuum migrated credential data: %s", exc)


# -----------------------
# Type Checking
# -----------------------

# -----------------------
# Application Icon
# -----------------------

APP_ICON = PySide6.QtGui.QIcon()


# -----------------------
# Theme Application
# -----------------------


def apply_theme_to_widget(widget: QWidget, color_mappings: dict) -> None:
    """Apply the selected theme colors to the given widget's stylesheet."""
    try:
        bg_qcolor = color_mappings.get(
            "background", PySide6.QtGui.QColor("white")
        )
        if not isinstance(bg_qcolor, PySide6.QtGui.QColor):
            bg_qcolor = PySide6.QtGui.QColor(bg_qcolor)
        text_qcolor = color_mappings.get(
            "text_color", PySide6.QtGui.QColor("black")
        )
        if not isinstance(text_qcolor, PySide6.QtGui.QColor):
            text_qcolor = PySide6.QtGui.QColor(text_qcolor)
        bg_color = bg_qcolor.name()
        text_color = text_qcolor.name()
        # Slightly lifted input background and selection shade, same as the
        # main window theme, so lists, tables and text areas stay readable.
        field_bg_color = PySide6.QtGui.QColor(
            round(bg_qcolor.red() * 0.9 + text_qcolor.red() * 0.1),
            round(bg_qcolor.green() * 0.9 + text_qcolor.green() * 0.1),
            round(bg_qcolor.blue() * 0.9 + text_qcolor.blue() * 0.1),
        ).name()
        select_bg_color = PySide6.QtGui.QColor(
            round(bg_qcolor.red() * 0.65 + text_qcolor.red() * 0.35),
            round(bg_qcolor.green() * 0.65 + text_qcolor.green() * 0.35),
            round(bg_qcolor.blue() * 0.65 + text_qcolor.blue() * 0.35),
        ).name()
        btn_color = (
            color_mappings.get(
                "button_color", PySide6.QtGui.QColor("lightgrey")
            ).name()
        )
        btn_hover_color = color_mappings.get(
            "button_hover_color", PySide6.QtGui.QColor("grey")
        ).name()
        btn_pressed_color = color_mappings.get(
            "button_pressed_color", PySide6.QtGui.QColor("darkgrey")
        ).name()
        btn_border_color = color_mappings.get(
            "button_border_color", PySide6.QtGui.QColor("black")
        ).name()

        widget.setStyleSheet(
            f"""
            QWidget {{
                background-color: {bg_color};
                color: {text_color};
            }}
            QPushButton {{
                background-color: {btn_color};
                color: {text_color};
                border: 2px solid {btn_border_color};
                border-radius: 6px;
                padding: 5px;
            }}
            QPushButton:hover {{
                background-color: {btn_hover_color};
            }}
            QPushButton:pressed {{
                background-color: {btn_pressed_color};
            }}
            QLabel {{
                color: {text_color};
            }}
            QComboBox {{
                background-color: {bg_color};
                color: {text_color};
                border: 2px solid {btn_border_color};
                border-radius: 4px;
                padding: 4px;
            }}
            QListWidget {{
                background-color: {field_bg_color};
                color: {text_color};
                border: 1px solid {btn_border_color};
            }}
            QListWidget::item, QTableWidget::item, QTreeWidget::item {{
                color: {text_color};
            }}
            QListWidget::item:selected, QTableWidget::item:selected,
            QTreeWidget::item:selected {{
                background-color: {select_bg_color};
                color: {text_color};
            }}
            QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
                background-color: {field_bg_color};
                color: {text_color};
                border: 1px solid {btn_border_color};
                padding: 3px;
            }}
            QTableWidget, QTableView, QTreeWidget {{
                background-color: {field_bg_color};
                color: {text_color};
                alternate-background-color: {bg_color};
                gridline-color: {btn_border_color};
                border: 1px solid {btn_border_color};
            }}
            QHeaderView::section {{
                background-color: {btn_color};
                color: {text_color};
                border: 1px solid {btn_border_color};
                padding: 3px;
            }}
            QTableCornerButton::section {{
                background-color: {btn_color};
                border: 1px solid {btn_border_color};
            }}
            QAbstractItemView {{
                background-color: {field_bg_color};
                color: {text_color};
                selection-background-color: {select_bg_color};
                selection-color: {text_color};
            }}
            QComboBox QAbstractItemView {{
                background-color: {field_bg_color};
                color: {text_color};
                selection-background-color: {select_bg_color};
                selection-color: {text_color};
            }}
            QTabWidget::pane {{
                border: 1px solid {btn_border_color};
            }}
            QTabBar::tab {{
                background-color: {btn_color};
                color: {text_color};
                border: 1px solid {btn_border_color};
                padding: 5px 8px;
            }}
            QTabBar::tab:selected {{
                background-color: {select_bg_color};
                color: {text_color};
            }}
            QGroupBox {{
                color: {text_color};
                border: 1px solid {btn_border_color};
                margin-top: 8px;
            }}
            """
        )
        logging.debug("Theme applied to %s", widget.__class__.__name__)
    except Exception as exc:
        logging.error(
            "Failed to apply theme to %s: %s",
            widget.__class__.__name__,
            exc,
        )
        widget.setStyleSheet("")


def configure_android_dialog(dialog: QDialog) -> None:
    """Android: let a dialog use the full screen and never exceed it."""
    if not IS_ANDROID:
        return
    try:
        dialog.setMinimumSize(0, 0)
        dialog.setMaximumSize(16777215, 16777215)
        screen = QApplication.primaryScreen()
        if screen is not None:
            size = screen.availableSize()
            dialog.setMaximumWidth(max(0, size.width()))
            dialog.setMaximumHeight(max(0, size.height()))
        dialog.setWindowState(
            dialog.windowState() | Qt.WindowState.WindowMaximized
        )
    except Exception as exc:
        logging.debug("Android dialog fit skipped: %s", exc)


# -----------------------
# Startup Splash
# -----------------------


class SplashScreen(QSplashScreen):
    """Show startup progress while the map loads."""

    def __init__(self, image_path: str, max_height: int = 400):
        if not os.path.exists(image_path):
            logging.error("Image not found: %s", image_path)
            pixmap = PySide6.QtGui.QPixmap(300, 200)
            pixmap.fill(Qt.GlobalColor.black)
        else:
            pixmap = PySide6.QtGui.QPixmap(image_path)
            if pixmap.isNull():
                logging.error("Failed to load image: %s", image_path)
                pixmap = PySide6.QtGui.QPixmap(300, 200)
                pixmap.fill(Qt.GlobalColor.black)
            elif pixmap.height() > max_height:
                pixmap = pixmap.scaledToHeight(
                    max_height,
                    Qt.TransformationMode.SmoothTransformation,
                )

        super().__init__(pixmap, Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def show_message(self, message: str) -> None:
        """Display the latest startup step on the splash screen."""
        self.showMessage(
            f"Startup script: {message} loading...",
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
            Qt.GlobalColor.white,
        )
        QApplication.processEvents()


# -----------------------
# Directory Setup
# -----------------------


def ensure_directories_exist(
    directories: list[os.PathLike | str] | None = None,
) -> bool:
    """
    Ensure that the required directories exist, creating them if necessary.
    """
    if directories is None:
        directories = REQUIRED_DIRECTORIES

    success = True
    for directory in directories:
        try:
            if not os.path.isdir(directory):
                os.makedirs(directory, exist_ok=True)
                logging.debug("Created directory: %s", directory)
            else:
                logging.debug("Directory already exists: %s", directory)
        except OSError as exc:
            logging.error(
                "Failed to create directory '%s': %s",
                directory,
                exc,
            )
            success = False

    return success


def _secure_data_permissions(
    data_dir: Path = DATA_DIR,
    sessions_dir: Path = SESSIONS_DIR,
) -> None:
    """POSIX-only: keep credential-bearing data private.

    Migration can leave plaintext passwords and cookies in SQLite when the
    keyring is unavailable, so the data and sessions directories are kept at
    0700 and the database family of files at 0600 regardless of umask.
    """
    if os.name != "posix":
        return
    for directory in (data_dir, sessions_dir):
        try:
            if directory.is_dir():
                directory.chmod(0o700)
        except OSError:
            pass
    if not sessions_dir.is_dir():
        return
    try:
        children = list(sessions_dir.iterdir())
    except OSError:
        return
    for path in children:
        if path.name.startswith(LEGACY_DB_NAME):
            try:
                path.chmod(0o600)
            except OSError:
                pass


# Validate directories at startup
if SQLITE_CREDENTIAL_STORAGE:
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        DATA_DIR.chmod(0o700)
    logging.warning(
        "SQLite credential storage is enabled for the separate RBC-Map-SQLite profile."
    )

if not ensure_directories_exist():
    logging.warning(
        "Some directories could not be created. Application may encounter issues."
    )
_secure_data_permissions()


# -----------------------
# Legacy Data Migration
# -----------------------


# Before 1.0.0 the app kept its data next to the script: ``sessions/`` at the
# repository root (0.13.x and earlier) or ``testing/sessions/`` (the former
# 0.13.3.x / 0.14.0 development line). 1.0.0 moved it to DATA_DIR. On Windows,
# pre-1.0 installs also kept data under per-user install directories.
def _legacy_sessions_dirs(is_windows: bool | None = None) -> list[Path]:
    dirs = [
        APP_DIR / "sessions",
        APP_DIR / "testing" / "sessions",
    ]
    if is_windows is None:
        is_windows = os.name == "nt"
    if is_windows:
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            dirs += [
                Path(local_appdata) / "RBC Community Map" / "sessions",
                Path(local_appdata) / "RBCCommunityMap" / "sessions",
            ]
        for var in ("ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(var)
            if root:
                for folder_name in ("RBC-Map", "RBC Community Map"):
                    dirs.append(Path(root) / folder_name / "sessions")
        if local_appdata:
            # UAC file virtualization could redirect pre-1.0 writes here.
            virtual_store = Path(local_appdata) / "VirtualStore"
            for pf in ("Program Files", "Program Files (x86)"):
                for folder_name in ("RBC Community Map", "RBC-Map"):
                    dirs.append(virtual_store / pf / folder_name / "sessions")
    return dirs


LEGACY_SESSIONS_DIRS = _legacy_sessions_dirs()


def _connect_read_only(db_path: Path) -> sqlite3.Connection:
    """Open *db_path* read-only via an encoded file URI (safe for '#', '?', '%')."""
    return sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)


def _count_characters(db_path: Path) -> int | None:
    """Return the number of saved characters in *db_path*.

    Returns 0 for an empty or schema-less database (no ``characters``
    table) and None only when the file cannot be read as SQLite at all.
    """
    try:
        conn = _connect_read_only(db_path)
        try:
            has_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = "
                "'characters'"
            ).fetchone()
            if not has_table:
                return 0
            return conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _mark_migration_done(sessions_dir: Path, note: str) -> None:
    """Record completed migration when the data folder is writable."""
    try:
        (sessions_dir / LEGACY_MIGRATION_MARKER).write_text(
            note + "\n", encoding="utf-8"
        )
    except OSError:
        pass


def _copy_if_absent(src: str, dst: str) -> str:
    """copytree copy function that leaves an existing destination file alone.

    Copies via a ``.migrating`` sibling and an atomic rename so an interrupted
    copy never leaves a truncated file that would look complete next launch.
    """
    if os.path.lexists(dst):
        return dst
    temp = dst + ".migrating"
    shutil.copy2(src, temp)
    os.replace(temp, dst)
    return dst


def migrate_legacy_data(
    sessions_dir: Path = SESSIONS_DIR,
    legacy_dirs: list[Path] | None = None,
) -> str | None:
    """Copy pre-1.0.0 session data into *sessions_dir* once.

    Runs before anything opens the database. It migrates when the new database
    is missing, or exists but holds no saved characters while a legacy
    database does (a 1.0.0 launch before this fix created an empty one). Only
    legacy databases that contain saved characters are considered. The
    replaced database is kept as a ``.pre-migration`` backup. Web profile
    files already present in *sessions_dir* are kept; only missing ones are
    copied.

    A marker file records when the question is settled: after a successful
    migration, or when the new database already holds characters (or cannot
    be read). Once it exists the migration never runs again, so deleting all
    characters later cannot bring the legacy accounts back.

    Legacy files are only read, never modified. The database is copied last,
    through a temporary file and an atomic rename, so a failed migration leaves
    no partial database and is retried on the next launch.

    Returns a message describing what happened, or None if nothing to do.
    Logging is not configured yet when this runs, so the caller logs it.
    """
    if legacy_dirs is None:
        legacy_dirs = LEGACY_SESSIONS_DIRS

    target_db = sessions_dir / LEGACY_DB_NAME
    if (sessions_dir / LEGACY_MIGRATION_MARKER).exists():
        return None
    candidates = [
        d
        for d in legacy_dirs
        if (d / LEGACY_DB_NAME).is_file() and d.resolve() != sessions_dir.resolve()
    ]
    # Only legacy databases that actually hold characters are worth
    # migrating; a newer but empty one must not beat an older populated one.
    populated = [
        d for d in candidates if (_count_characters(d / LEGACY_DB_NAME) or 0) > 0
    ]
    if not populated:
        return None
    source_dir = max(populated, key=lambda d: (d / LEGACY_DB_NAME).stat().st_mtime)
    source_db = source_dir / LEGACY_DB_NAME

    if target_db.exists():
        target_count = _count_characters(target_db)
        if target_count is None or target_count > 0:
            # The new location holds the user's data (or can't be checked
            # safely): keep it and settle the question for good.
            _mark_migration_done(
                sessions_dir, f"kept existing data; legacy at {source_dir}"
            )
            return None

    temp_db = target_db.with_name(LEGACY_DB_NAME + ".migrating")
    try:
        sessions_dir.mkdir(parents=True, exist_ok=True)
        # Web profile data (except Chromium cookie databases) first; the
        # database last. Files already in the new profile are kept.
        shutil.copytree(
            source_dir,
            sessions_dir,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(LEGACY_DB_NAME + "*", "Cookies*"),
            copy_function=_copy_if_absent,
        )
        temp_db.unlink(missing_ok=True)
        src = _connect_read_only(source_db)
        try:
            dst = sqlite3.connect(temp_db)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        if target_db.exists():
            backup = target_db.with_name(LEGACY_DB_NAME + ".pre-migration")
            os.replace(target_db, backup)
        os.replace(temp_db, target_db)
    except (OSError, sqlite3.Error) as exc:
        try:
            temp_db.unlink(missing_ok=True)
        except OSError:
            pass
        return (
            f"Legacy data migration from {source_dir} "
            f"failed; will retry next launch: {exc}"
        )

    _mark_migration_done(sessions_dir, f"migrated from {source_dir}")
    return f"Migrated saved data from {source_dir} to {sessions_dir}"


LEGACY_MIGRATION_MESSAGE = None if SQLITE_CREDENTIAL_STORAGE else migrate_legacy_data()
_secure_data_permissions()


def remove_persistent_browser_cookies(sessions_dir: Path = SESSIONS_DIR) -> None:
    """Remove Chromium cookie stores left by older persistent-cookie builds."""
    for cookie_path in sessions_dir.rglob("Cookies*"):
        try:
            if cookie_path.is_dir():
                shutil.rmtree(cookie_path)
            else:
                cookie_path.unlink()
            logging.info("Removed legacy persistent cookie store %s", cookie_path)
        except OSError as exc:
            logging.warning(
                "Could not remove legacy cookie store %s: %s", cookie_path, exc
            )


# -----------------------
# Logging Setup
# -----------------------


def setup_logging(
    log_dir: os.PathLike | str = LOG_DIR,
    log_level: int = DEFAULT_LOG_LEVEL,
    log_format: str = LOG_FORMAT,
) -> bool:
    """
    Configure file-based logging with daily log files.
    """
    log_filename: str | None = None

    try:
        log_filename = os.path.join(
            str(log_dir),
            datetime.now().strftime("rbc_%Y-%m-%d.log"),
        )

        logger = logging.getLogger()

        # Prevent duplicate handlers if re-initialized
        if logger.handlers:
            logger.handlers.clear()

        if log_filename is None:
            raise OSError("log path unavailable")
        handler = logging.FileHandler(
            log_filename,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter(log_format))
        handler.setLevel(log_level)

        logger.setLevel(log_level)
        logger.addHandler(handler)

        logger.info(
            "Logging initialized. Logs will be written to %s",
            log_filename,
        )
        return True

    except OSError as exc:
        print(
            f"Failed to set up logging to {log_filename or '[unknown]'}: {exc}",
            file=sys.stderr,
        )
        return False
    except Exception as exc:
        print(
            f"Unexpected error during logging setup: {exc}",
            file=sys.stderr,
        )
        return False


def redact_url_query(text: str) -> str:
    """Return ``text`` with everything after the first ``?`` replaced."""
    return text.split("?", 1)[0] + "?[redacted]" if "?" in text else text


class UrlQueryRedactingFilter(logging.Filter):
    """Keep URL query strings out of urllib3's DEBUG request lines.

    urllib3 logs each request's path and query at DEBUG. A theme's texture
    URL, or the legacy update token URL, can carry a token there, so the
    query is redacted before the record reaches the log file (CWE-532).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Remove query strings from request arguments before logging."""
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_url_query(arg) if isinstance(arg, str) else arg
                    for arg in record.args
            )
        return True


logging.getLogger("urllib3.connectionpool").addFilter(UrlQueryRedactingFilter())

# Initialize logging at startup
if not setup_logging(log_level=get_logging_level_from_db()):
    print(
        "Logging setup failed. Continuing without file logging.",
        file=sys.stderr,
    )
    logging.basicConfig(
        level=DEFAULT_LOG_LEVEL,
        format=LOG_FORMAT,
        stream=sys.stderr,
    )

logging.info("Launching app version %s", VERSION_NUMBER)
if LEGACY_MIGRATION_MESSAGE:
    if "failed" in LEGACY_MIGRATION_MESSAGE:
        logging.error(LEGACY_MIGRATION_MESSAGE)
    else:
        logging.info(LEGACY_MIGRATION_MESSAGE)


def save_logging_level_to_db(level: int) -> bool:
    """Persist the selected logging level to the settings table."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO settings (setting_name, setting_value)
                VALUES (?, ?)
                ON CONFLICT(setting_name)
                DO UPDATE SET setting_value = excluded.setting_value
                """,
                ("log_level", str(level)),
            )
            conn.commit()

        logging.info(
            "Log level updated to %s in settings",
            logging.getLevelName(level),
        )
        return True

    except Exception as exc:
        logging.error("Failed to save log level: %s", exc)
        return False


# -----------------------
# SQLite Setup
# -----------------------
LOCATION_INDEX_TABLES = (
    "banks",
    "taverns",
    "transits",
    "userbuildings",
    "placesofinterest",
    "shops",
    "guilds",
)


def ensure_location_indexes(conn: sqlite3.Connection) -> None:
    """Ensure building lookup indexes exist on the current schema tables."""
    for table in LOCATION_INDEX_TABLES:
        conn.execute(
            f'CREATE INDEX IF NOT EXISTS "idx_{table}_location" '
            f"ON `{table}` (`Column`, Row)"
        )


def create_tables(conn: sqlite3.Connection) -> None:
    """Create database tables if they don’t exist."""
    cursor = conn.cursor()
    tables = [
        """CREATE TABLE IF NOT EXISTS banks (
            ID INTEGER PRIMARY KEY,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL,
            Name TEXT DEFAULT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS characters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            password TEXT,
            active_cookie INTEGER DEFAULT NULL
        )
        """,
        """CREATE TABLE IF NOT EXISTS coins (
            character_id INTEGER,
            pocket INTEGER DEFAULT 0,
            bank INTEGER DEFAULT 0,
            FOREIGN KEY (character_id) REFERENCES characters (id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS color_mappings (
            id INTEGER PRIMARY KEY,
            type TEXT NOT NULL,
            color TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS `columns` (
            ID INTEGER PRIMARY KEY,
            Name TEXT NOT NULL,
            Coordinate INTEGER NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS cookies (
            id INTEGER PRIMARY KEY,
            name TEXT,
            value TEXT,
            domain TEXT,
            path TEXT,
            expiration TEXT,
            secure INTEGER,
            httponly INTEGER
        )""",
        """CREATE TABLE IF NOT EXISTS css_profiles (
                    profile_name TEXT PRIMARY KEY
                )""",
        """CREATE TABLE IF NOT EXISTS custom_css (
            profile_name TEXT NOT NULL,
            element TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (profile_name, element),
            FOREIGN KEY (profile_name) REFERENCES css_profiles(profile_name) ON DELETE
            CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS destinations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            character_id INTEGER,
            col INTEGER,
            row INTEGER,
            timestamp TEXT,
            FOREIGN KEY(character_id) REFERENCES characters(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS guilds (
            ID INTEGER PRIMARY KEY,
            Name TEXT NOT NULL UNIQUE,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL,
            next_update TIMESTAMP DEFAULT NULL,
            last_scraped TIMESTAMP DEFAULT NULL,
            learned_at TIMESTAMP DEFAULT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS last_active_character (
            character_id INTEGER,
            FOREIGN KEY (character_id) REFERENCES characters (id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS placesofinterest (
            ID INTEGER PRIMARY KEY,
            Name TEXT NOT NULL,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS powers (
            power_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            guild TEXT NOT NULL,
            cost INTEGER DEFAULT NULL,
            quest_info TEXT,
            skill_info TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS recent_destinations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            character_id INTEGER,
            col INTEGER,
            row INTEGER,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(character_id) REFERENCES characters(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS `rows` (
            ID INTEGER PRIMARY KEY,
            Name TEXT NOT NULL,
            Coordinate INTEGER NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS settings (
            setting_name TEXT PRIMARY KEY,
            setting_value BLOB
        )""",
        """CREATE TABLE IF NOT EXISTS shop_items (
            id INTEGER PRIMARY KEY,
            shop_name TEXT DEFAULT NULL,
            item_name TEXT DEFAULT NULL,
            base_price INTEGER DEFAULT NULL,
            charisma_level_1 INTEGER DEFAULT NULL,
            charisma_level_2 INTEGER DEFAULT NULL,
            charisma_level_3 INTEGER DEFAULT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS shops (
            ID INTEGER PRIMARY KEY,
            Name TEXT NOT NULL UNIQUE,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL,
            next_update TIMESTAMP DEFAULT NULL,
            last_scraped TIMESTAMP DEFAULT NULL,
            learned_at TIMESTAMP DEFAULT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS taverns (
            ID INTEGER PRIMARY KEY,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL,
            Name TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS transits (
            ID INTEGER PRIMARY KEY,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL,
            Name TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS userbuildings (
            ID INTEGER PRIMARY KEY,
            Name TEXT NOT NULL,
            `Column` TEXT NOT NULL,
            Row TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS discord_servers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            invite_link TEXT NOT NULL
        );""",
    ]
    for table_sql in tables:
        try:
            cursor.execute(table_sql)
            logging.debug(f"Created table: {table_sql.split('(')[0].strip()}")
        except sqlite3.Error as e:
            logging.error(f"Failed to create table: {e}")
            raise
    conn.commit()


def insert_initial_data(conn: sqlite3.Connection) -> None:
    """Insert initial data into the database."""
    cursor = conn.cursor()
    initial_data = [
        # INSERT OR IGNORE (not REPLACE): these are user-mutable rows. This runs
        # on every startup, so REPLACE would reset the user's chosen CSS profile,
        # keybinds and theme colors to defaults on each launch. Seed only when a
        # fresh DB is missing the row.
        (
            "INSERT OR IGNORE INTO settings (setting_name, setting_value) "
            "VALUES (?, ?)",
            [
                ("keybind_config", 1),
                ("css_profile", "Default"),
                ("log_level", str(DEFAULT_LOG_LEVEL)),
            ],
        ),
        (
            "INSERT OR IGNORE INTO color_mappings (id, type, color) VALUES (?, ?, ?)",
            [
                (1, "bank", "#0000ff"),
                (2, "tavern", "#887700"),
                (3, "transit", "#880000"),
                (4, "user_building", "#660022"),
                (5, "alley", "#000000"),
                (6, "default", "#888888"),
                (7, "border", "white"),
                (8, "edge", "#0000ff"),
                (9, "shop", "#004488"),
                (10, "guild", "#ff0000"),
                (11, "placesofinterest", "#660022"),
                (12, "background", "#3b3b3b"),
                (13, "text_color", "#dddddd"),
                (14, "button_color", "#55557f"),
                (15, "cityblock", "#0000dd"),
                (16, "intersect", "#008800"),
                (17, "street", "#444444"),
                (18, "button_hover_color", "#666699"),
                (19, "button_pressed_color", "#444466"),
                (20, "button_border_color", "#222244"),
                (21, "graveyard", "#888888"),
            ],
        ),
        (
            "REPLACE INTO `columns` (ID, Name, Coordinate) VALUES (?, ?, ?)",
            [
                ("1", "WCL", "0"),
                ("2", "Western City Limits", "0"),
                ("3", "Aardvark", "2"),
                ("4", "Alder", "4"),
                ("5", "Buzzard", "6"),
                ("6", "Beech", "8"),
                ("7", "Cormorant", "10"),
                ("8", "Cedar", "12"),
                ("9", "Duck", "14"),
                ("10", "Dogwood", "16"),
                ("11", "Eagle", "18"),
                ("12", "Elm", "20"),
                ("13", "Ferret", "22"),
                ("14", "Fir", "24"),
                ("15", "Gibbon", "26"),
                ("16", "Gum", "28"),
                ("17", "Haddock", "30"),
                ("18", "Holly", "32"),
                ("19", "Iguana", "34"),
                ("20", "Ivy", "36"),
                ("21", "Jackal", "38"),
                ("22", "Juniper", "40"),
                ("23", "Kraken", "42"),
                ("24", "Knotweed", "44"),
                ("25", "Lion", "46"),
                ("26", "Larch", "48"),
                ("27", "Mongoose", "50"),
                ("28", "Maple", "52"),
                ("29", "Nightingale", "54"),
                ("30", "Nettle", "56"),
                ("31", "Octopus", "58"),
                ("32", "Olive", "60"),
                ("33", "Pilchard", "62"),
                ("34", "Pine", "64"),
                ("35", "Quail", "66"),
                ("36", "Quince", "68"),
                ("37", "Raven", "70"),
                ("38", "Ragweed", "72"),
                ("39", "Squid", "74"),
                ("40", "Sycamore", "76"),
                ("41", "Tapir", "78"),
                ("42", "Teasel", "80"),
                ("43", "Unicorn", "82"),
                ("44", "Umbrella", "84"),
                ("45", "Vulture", "86"),
                ("46", "Vervain", "88"),
                ("47", "Walrus", "90"),
                ("48", "Willow", "92"),
                ("49", "Yak", "94"),
                ("50", "Yew", "96"),
                ("51", "Zebra", "98"),
                ("52", "Zelkova", "100"),
                ("53", "Amethyst", "102"),
                ("54", "Anguish", "104"),
                ("55", "Beryl", "106"),
                ("56", "Bleak", "108"),
                ("57", "Cobalt", "110"),
                ("58", "Chagrin", "112"),
                ("59", "Diamond", "114"),
                ("60", "Despair", "116"),
                ("61", "Emerald", "118"),
                ("62", "Ennui", "120"),
                ("63", "Flint", "122"),
                ("64", "Fear", "124"),
                ("65", "Gypsum", "126"),
                ("66", "Gloom", "128"),
                ("67", "Hessite", "130"),
                ("68", "Horror", "132"),
                ("69", "Ivory", "134"),
                ("70", "Ire", "136"),
                ("71", "Jet", "138"),
                ("72", "Jaded", "140"),
                ("73", "Kyanite", "142"),
                ("74", "Killjoy", "144"),
                ("75", "Lead", "146"),
                ("76", "Lonely", "148"),
                ("77", "Malachite", "150"),
                ("78", "Malaise", "152"),
                ("79", "Nickel", "154"),
                ("80", "Nervous", "156"),
                ("81", "Obsidian", "158"),
                ("82", "Oppression", "160"),
                ("83", "Pyrites", "162"),
                ("84", "Pessimism", "164"),
                ("85", "Quartz", "166"),
                ("86", "Qualms", "168"),
                ("87", "Ruby", "170"),
                ("88", "Regret", "172"),
                ("89", "Steel", "174"),
                ("90", "Sorrow", "176"),
                ("91", "Turquoise", "178"),
                ("92", "Torment", "180"),
                ("93", "Uranium", "182"),
                ("94", "Unctuous", "184"),
                ("95", "Vauxite", "186"),
                ("96", "Vexation", "188"),
                ("97", "Wulfenite", "190"),
                ("98", "Woe", "192"),
                ("99", "Yuksporite", "194"),
                ("100", "Yearning", "196"),
                ("101", "Zinc", "198"),
                ("102", "Zestless", "200"),
            ],
        ),
        (
            "INSERT OR IGNORE INTO css_profiles (profile_name) VALUES (?)",
            [("Default",)],
        ),
        # Seeded only while Default has no rules (see the loop below): stored
        # rules are read in insertion order, so re-inserting these on every
        # launch would move them after, and overwrite, the user's own edits.
        (
            "INSERT OR IGNORE INTO custom_css (profile_name, element, value) VALUES (?,"
            " ?, ?)",
            [
                ("Default", "BODY", "background-color:#000000;"),
                ("Default", "H1,DIV,BODY,P,A", "font-family:Verdana,Arial,sans-serif;"),
                ("Default", "BODY,H1", "text-align:center;"),
                ("Default", "P,A,TD,DIV,BODY", "color:#dddddd;"),
                ("Default", "P,TD,DIV", "text-align:left;"),
                ("Default", "TD", "vertical-align:top;"),
                ("Default", "TD,DIV,BODY,P", "font-size:small;"),
                ("Default", "FORM", "padding:0px; margin:0px; text-align:center;"),
                ("Default", "H1", "font-size:x-large; color:#ff0000; padding:0 0 0 0;"),
                ("Default", "A", "text-decoration:underline;"),
                (
                    "Default",
                    "UL",
                    "text-align:left; font-size:smaller; padding-left:38px; "
                    "margin-top:3px;",
                ),
                (
                    "Default",
                    "P",
                    "padding:5px 10px 0px 10px; margin:0px; font-weight:bold;",
                ),
                (
                    "Default",
                    "P.ans",
                    "font-style:italic; font-weight:normal; padding:5px 10px 0px 15px; "
                    "margin:0px;",
                ),
                (
                    "Default",
                    "DIV.spacey",
                    "text-align:center; width:450px; padding-top:10px;",
                ),
                ("Default", ".head", "text-align:center; font-weight:bold;"),
                (
                    "Default",
                    "TD.cityblock",
                    "text-align:center; background-color:#0000dd;",
                ),
                (
                    "Default",
                    "TD.intersect",
                    "text-align:center; background-color:#444444; width:150px; "
                    "height:100px; position:relative;",
                ),
                (
                    "Default",
                    "TD.street",
                    "text-align:center; background-color:#444444; width:150px; "
                    "height:100px; position:relative;",
                ),
                (
                    "Default",
                    "TD.city",
                    "text-align:center; border:solid white 1px; width:150px; "
                    "height:100px; position:relative;",
                ),
                (
                    "Default",
                    "SPAN.intersect",
                    "background-color:#008800; border:solid white 1px; padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.transit",
                    "background-color:#880000; border:solid white 1px; padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.arena",
                    "background-color:#ff0000; border:solid white 1px; padding:2px; "
                    "font-weight:bold; color:white;",
                ),
                (
                    "Default",
                    "SPAN.pub",
                    "background-color:#887700; border:solid white 1px; padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.bank",
                    "background-color:#0000ff; border:solid white 1px; padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.shop",
                    "background-color:#004488; border:solid white 1px; padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.grave",
                    "background-color:#888888; border:solid white 1px; color:#222222; "
                    "padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.pk",
                    "background-color:#000066; border:solid white 1px; color:#ffff00; "
                    "padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.lair,SPAN.alchemy",
                    "background-color:#660022; border:solid white 1px; color:#cccccc; "
                    "padding:2px;",
                ),
                (
                    "Default",
                    "SPAN.sever,SPAN.bind",
                    "border:solid red 1px; color:red; padding:2px;",
                ),
                ("Default", "SPAN.vhuman", "color:green; background-color:black;"),
                (
                    "Default",
                    "SPAN.phuman",
                    "color:cyan; background-color:black; font-weight:bold;",
                ),
                (
                    "Default",
                    "SPAN.whuman",
                    "color:brown; background-color:black; font-weight:bold;",
                ),
                ("Default", "SPAN.object", "color:yellow;"),
                (
                    "Default",
                    "UL.possessions",
                    "margin-top:0px; margin-bottom:3px; font-size:small;",
                ),
                (
                    "Default",
                    "#mo",
                    "display:none; position:absolute; left:0; top:0; width:300; "
                    "padding:2px; font:x-small Verdana,Sans-serif; color:black; "
                    "background-color:yellow; border: solid black 1px;",
                ),
                (
                    "Default",
                    "TABLE.textad",
                    "background-color:#002211; border:solid #668877 1px;",
                ),
                ("Default", "TABLE.hiscore", "border:solid #668877 1px;"),
                (
                    "Default",
                    "TABLE.hiscore tr:first-child",
                    "background-color: #004400;",
                ),
                (
                    "Default",
                    "TABLE.hiscore tr:not(:first-child) td",
                    "border-right: solid #668877 1px;",
                ),
                (
                    "Default",
                    "TD.headline",
                    "font-size:8pt; text-align:center; padding:0px 8px 0px 8px;",
                ),
                (
                    "Default",
                    "TD.text",
                    "font-size:7pt; text-align:center; padding:0px 8px 0px 8px;",
                ),
                (
                    "Default",
                    "TD.link",
                    "font-size:6pt; text-align:right; color:#999999; padding:0px 2px "
                    "0px 1px;",
                ),
                ("Default", "TABLE.at", "padding:5px; width:100%;"),
                (
                    "Default",
                    "TABLE.at TD",
                    "background-color:#333333; border:solid white 1px; padding:3px; "
                    "padding-left:5px;",
                ),
                ("Default", "TABLE.at TD.ahead", "font-weight:bold; padding-left:2px;"),
                ("Default", "DIV.asubhead", "font-weight:normal; font-size:80%;"),
                (
                    "Default",
                    "DIV.sb",
                    "overflow:auto; height:80px; border:solid #bbbbbb 1px; "
                    "background-color:#555533;",
                ),
                ("Default", "TABLE.battle", "padding:0px; margin:0px;"),
                (
                    "Default",
                    "TABLE.battle TD",
                    "border:none; padding:0px; margin:0px; text-align:center;",
                ),
                ("Default", "TABLE.battle TD.n,TD.f,TD.e", "width:10px;"),
                ("Default", "TABLE.battle TD.f", "background:white;"),
                ("Default", "FORM.bq", "display:inline;"),
                ("Default", ".pansy", "color:#ff8888;"),
                ("Default", ".cloak", "color:#00ffff;"),
                ("Default", ".rich", "color:#ffff44;"),
                (
                    "Default",
                    ".mh",
                    "border:none; background-color:transparent; "
                    "text-decoration:underline; color:white; padding:0px; cursor:hand;",
                ),
            ],
        ),
        (
            "REPLACE INTO powers (power_id, name, guild, cost, quest_info, skill_info) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    1,
                    "Battle Cloak",
                    "Any Peacekeepers Mission",
                    2000,
                    "None",
                    "Buying a cloak from one of the peace missions will prevent you "
                    "from attacking or being attacked by non-cloaked vampires. The "
                    "cloak enforces a resting rule which limits you to bite only humans"
                    " after being zeroed until you reach 250 BP. Vampires cannot bite "
                    "or attack you during this time. You may still bite and rob "
                    "non-cloaked vampires, as they can do the same to you. Cloaked "
                    "vampires appear blue, and if zeroed, they turn pink.",
                ),
                (
                    2,
                    "Celerity 1",
                    "Travellers Guild 1",
                    4000,
                    "Bring items to 3 pubs, no transits but you can teleport.",
                    "AP regeneration time reduced by 5 minutes per AP (25 minutes/AP).",
                ),
                (
                    3,
                    "Celerity 2",
                    "Travellers Guild 2",
                    8000,
                    "Bring items to 6 pubs, no transits but you can teleport.",
                    "AP regeneration time reduced by 5 minutes per AP (20 minutes/AP).",
                ),
                (
                    4,
                    "Celerity 3",
                    "Travellers Guild 3",
                    17500,
                    "Bring items to 12 pubs, no transits but you can teleport.",
                    "AP regeneration time reduced by 5 minutes per AP (15 minutes/AP).",
                ),
                (
                    5,
                    "Charisma 1",
                    "Allurists Guild 1",
                    1000,
                    'Convince 3 vampires to visit a specific pub and say "VampName sent'
                    ' me".',
                    "Shop prices reduced by 3%.",
                ),
                (
                    6,
                    "Charisma 2",
                    "Allurists Guild 2",
                    3000,
                    'Convince 6 vampires to visit a specific pub and say "VampName sent'
                    ' me".',
                    "Shop prices reduced by 7%.",
                ),
                (
                    7,
                    "Charisma 3",
                    "Allurists Guild 3",
                    5000,
                    'Convince 9 vampires to visit a specific pub and say "VampName sent'
                    ' me".',
                    "Shop prices reduced by 10%, with an additional coin discount on "
                    "each item.",
                ),
                (
                    8,
                    "Locate 1",
                    "Empaths Guild 1",
                    1500,
                    'Visit specific locations, say "Check-Point", and drain 10 BP per '
                    'location.',
                    "You can now determine the distance to a specific vampire.",
                ),
                (
                    9,
                    "Locate 2",
                    "Empaths Guild 2",
                    4000,
                    'Visit specific locations, say "Check-Point", and drain 15 BP per '
                    'location.',
                    "Locate 2 adds directional tracking and some advantages for "
                    "locating close vampires in the shadows.",
                ),
                (
                    10,
                    "Locate 3",
                    "Empaths Guild 3",
                    15000,
                    'Visit specific locations, say "Check-Point", and drain 25 BP per '
                    'location.',
                    "Locate 3 reveals the exact street intersection of the vampire.",
                ),
                (
                    11,
                    "Neutrality 1",
                    "Peacekeepers Mission 1",
                    10000,
                    "None",
                    'Neutrality designates a vampire as "non-violent", restricting '
                    'weapon use but granting Peacekeeper protection. Can be removed at '
                    'the same place and cost.',
                ),
                (
                    12,
                    "Neutrality 2",
                    "Peacekeepers Mission 2",
                    10000,
                    "Additional 500 BP cost at this level.",
                    "Continues non-violent status with Peacekeeper protection.",
                ),
                (
                    13,
                    "Neutrality 3",
                    "Peacekeepers Mission 3",
                    10000,
                    "Additional 1000 BP cost at this level.",
                    "Non-violent status continues, and Vial of Holy Water causes only 1"
                    " BP of damage.",
                ),
                (
                    14,
                    "Perception 1",
                    "Allurists Guild",
                    7500,
                    "Hunt and kill 1 Vampire Hunter within 10 days.",
                    "Allows detection of hunters and potentially coin sounds in vampire"
                    " pockets.",
                ),
                (
                    15,
                    "Perception 2",
                    "Allurists Guild",
                    15000,
                    "Hunt and kill 3 Vampire Hunters within 10 days.",
                    "Detects Paladins and nearby hunters with concentration.",
                ),
                (
                    16,
                    "Second Sight",
                    "Donation Required",
                    "$5",
                    "Visit donation page for $5 or find a sponsor.",
                    "Grants a bonus power of choice from a list, including Celerity-1, "
                    "Stamina-1, Thievery-1, Shadows-1, Telepathy-1, Charisma-1, or "
                    "Locate-1.",
                ),
                (
                    17,
                    "Shadows 1",
                    "Thieves Guild 1",
                    1000,
                    "None",
                    "Allows you to fall into shadows after 3 days of inactivity.",
                ),
                (
                    18,
                    "Shadows 2",
                    "Thieves Guild 2",
                    2000,
                    "None",
                    "Allows you to fall into shadows after 2 days of inactivity.",
                ),
                (
                    19,
                    "Shadows 3",
                    "Thieves Guild 3",
                    4000,
                    "None",
                    "Allows you to fall into shadows after 1 day of inactivity.",
                ),
                (
                    20,
                    "Stamina 1",
                    "Immolators Guild 1",
                    1000,
                    "Walk to a specified location, say code word, lose 500 BP.",
                    "Increases max AP by 10 and adds resistance to scrolls of turning "
                    "(25% chance).",
                ),
                (
                    21,
                    "Stamina 2",
                    "Immolators Guild 2",
                    2500,
                    "Walk to a specified location, say code word, lose 1000 BP.",
                    "Increases max AP by 10 and adds resistance to scrolls of turning "
                    "(50% chance).",
                ),
                (
                    22,
                    "Stamina 3",
                    "Immolators Guild 3",
                    5000,
                    "Walk to a specified location, say code word, lose 1500 BP.",
                    "Increases max AP by 10 and adds resistance to scrolls of turning "
                    "(75% chance).",
                ),
                (
                    23,
                    "Suction 1",
                    "Immolators Guild (ALL)",
                    7500,
                    "Bite 20 vampires with higher BP, spit blood into wineskin.",
                    "Gain ability to drink 2 pints from vampires and up to 4 from "
                    "humans.",
                ),
                (
                    24,
                    "Suction 2",
                    "Immolators Guild (ALL)",
                    15000,
                    "Bite 20 vampires with higher BP, spit blood into wineskin.",
                    "Gain ability to drink 4 pints from vampires and up to 10 from "
                    "humans.",
                ),
                (
                    25,
                    "Surprise",
                    "Empaths Guild (ALL)",
                    20000,
                    "None",
                    "Allows access to overcrowded squares (blue squares), but entry may"
                    " still be limited if it"
                    "s too full.",
                ),
                (
                    26,
                    "Telepathy 1",
                    "Travellers Guild 1",
                    2500,
                    "None",
                    "Allows sending messages to vampires from a distance with an AP "
                    "cost of 10 for unrelated vampires and 5 for sire or childer.",
                ),
                (
                    27,
                    "Telepathy 2",
                    "Travellers Guild 2",
                    5000,
                    "None",
                    "Allows sending messages to vampires from a distance with an AP "
                    "cost of 6 for unrelated vampires and 3 for sire or childer.",
                ),
                (
                    28,
                    "Telepathy 3",
                    "Travellers Guild 3",
                    10000,
                    "None",
                    "Allows sending messages to vampires from a distance with an AP "
                    "cost of 2 for unrelated vampires and 1 for sire or childer.",
                ),
                (
                    29,
                    "Thievery 1",
                    "Thievery Guild 1",
                    2000,
                    "None",
                    "Adds a (rob) option to vampires, allowing you to rob up to 25% of "
                    "their coins.",
                ),
                (
                    30,
                    "Thievery 2",
                    "Thievery Guild 2",
                    5000,
                    "None",
                    "Improves the (rob) option, allowing you to rob up to 50% of a "
                    "vampire"
                    "s coins.",
                ),
                (
                    31,
                    "Thievery 3",
                    "Thievery Guild 3",
                    10000,
                    "None",
                    "Improves the (rob) option further, allowing you to rob up to 75% "
                    "of a vampire"
                    "s coins.",
                ),
                (
                    32,
                    "Thrift 1",
                    "Allurists Guild 1",
                    1000,
                    "Buy 1 Perfect Red Rose from a specified shop.",
                    "5% chance to keep a used item/scroll instead of it burning up.",
                ),
                (
                    33,
                    "Thrift 2",
                    "Allurists Guild 2",
                    3000,
                    "Buy 1 Perfect Red Rose from 3 specified shops.",
                    "10% chance to keep a used item/scroll instead of it burning up.",
                ),
                (
                    34,
                    "Thrift 3",
                    "Allurists Guild 3",
                    10000,
                    "Buy 1 Perfect Red Rose from 6 specified shops.",
                    "15% chance to keep a used item/scroll instead of it burning up.",
                ),
            ],
        ),
        (
            "REPLACE INTO `rows` (ID, Name, Coordinate) VALUES (?, ?, ?)",
            [
                ("1", "NCL", "0"),
                ("2", "Northern City Limits", "0"),
                ("3", "1st", "2"),
                ("4", "2nd", "4"),
                ("5", "3rd", "6"),
                ("6", "4th", "8"),
                ("7", "5th", "10"),
                ("8", "6th", "12"),
                ("9", "7th", "14"),
                ("10", "8th", "16"),
                ("11", "9th", "18"),
                ("12", "10th", "20"),
                ("13", "11th", "22"),
                ("14", "12th", "24"),
                ("15", "13th", "26"),
                ("16", "14th", "28"),
                ("17", "15th", "30"),
                ("18", "16th", "32"),
                ("19", "17th", "34"),
                ("20", "18th", "36"),
                ("21", "19th", "38"),
                ("22", "20th", "40"),
                ("23", "21st", "42"),
                ("24", "22nd", "44"),
                ("25", "23rd", "46"),
                ("26", "24th", "48"),
                ("27", "25th", "50"),
                ("28", "26th", "52"),
                ("29", "27th", "54"),
                ("30", "28th", "56"),
                ("31", "29th", "58"),
                ("32", "30th", "60"),
                ("33", "31st", "62"),
                ("34", "32nd", "64"),
                ("35", "33rd", "66"),
                ("36", "34th", "68"),
                ("37", "35th", "70"),
                ("38", "36th", "72"),
                ("39", "37th", "74"),
                ("40", "38th", "76"),
                ("41", "39th", "78"),
                ("42", "40th", "80"),
                ("43", "41st", "82"),
                ("44", "42nd", "84"),
                ("45", "43rd", "86"),
                ("46", "44th", "88"),
                ("47", "45th", "90"),
                ("48", "46th", "92"),
                ("49", "47th", "94"),
                ("50", "48th", "96"),
                ("51", "49th", "98"),
                ("52", "50th", "100"),
                ("53", "51st", "102"),
                ("54", "52nd", "104"),
                ("55", "53rd", "106"),
                ("56", "54th", "108"),
                ("57", "55th", "110"),
                ("58", "56th", "112"),
                ("59", "57th", "114"),
                ("60", "58th", "116"),
                ("61", "59th", "118"),
                ("62", "60th", "120"),
                ("63", "61st", "122"),
                ("64", "62nd", "124"),
                ("65", "63rd", "126"),
                ("66", "64th", "128"),
                ("67", "65th", "130"),
                ("68", "66th", "132"),
                ("69", "67th", "134"),
                ("70", "68th", "136"),
                ("71", "69th", "138"),
                ("72", "70th", "140"),
                ("73", "71st", "142"),
                ("74", "72nd", "144"),
                ("75", "73rd", "146"),
                ("76", "74th", "148"),
                ("77", "75th", "150"),
                ("78", "76th", "152"),
                ("79", "77th", "154"),
                ("80", "78th", "156"),
                ("81", "79th", "158"),
                ("82", "80th", "160"),
                ("83", "81st", "162"),
                ("84", "82nd", "164"),
                ("85", "83rd", "166"),
                ("86", "84th", "168"),
                ("87", "85th", "170"),
                ("88", "86th", "172"),
                ("89", "87th", "174"),
                ("90", "88th", "176"),
                ("91", "89th", "178"),
                ("92", "90th", "180"),
                ("93", "91st", "182"),
                ("94", "92nd", "184"),
                ("95", "93rd", "186"),
                ("96", "94th", "188"),
                ("97", "95th", "190"),
                ("98", "96th", "192"),
                ("99", "97th", "194"),
                ("100", "98th", "196"),
                ("101", "99th", "198"),
                ("102", "100th", "200"),
            ],
        ),
        (
            "REPLACE INTO shop_items (id, shop_name, item_name, base_price, "
            "charisma_level_1, charisma_level_2, charisma_level_3) VALUES (?, ?, ?, ?, "
            "?, ?, ?)",
            [
                (1, "Discount Magic", "Perfect Dandelion", 35, 33, 32, 31),
                (2, "Discount Magic", "Sprint Potion", 105, 101, 97, 94),
                (3, "Discount Magic", "Perfect Red Rose", 350, 339, 325, 315),
                (4, "Discount Magic", "Scroll of Turning", 350, 339, 325, 315),
                (5, "Discount Magic", "Scroll of Succour", 525, 509, 488, 472),
                (6, "Discount Magic", "Scroll of Bondage", 637, 617, 592, 573),
                (7, "Discount Magic", "Garlic Spray", 700, 678, 651, 630),
                (8, "Discount Magic", "Scroll of Displacement", 700, 678, 651, 630),
                (9, "Discount Magic", "Perfect Black Orchid", 795, 772, 740, 716),
                (10, "Discount Magic", "Scroll of Summoning", 1050, 1018, 976, 945),
                (11, "Discount Magic", "Vial of Holy Water", 1400, 1357, 1302, 1260),
                (12, "Discount Magic", "Wooden Stake", 2800, 2715, 2604, 2520),
                (13, "Discount Magic", "Scroll of Accounting", 3500, 3394, 3255, 3150),
                (
                    14,
                    "Discount Magic",
                    "Scroll of Teleportation",
                    3500,
                    3394,
                    3255,
                    3150,
                ),
                (15, "Discount Magic", "UV Grenade", 3500, 3394, 3255, 3150),
                (
                    16,
                    "Discount Magic",
                    "Ring of Resistance",
                    14000,
                    13579,
                    13020,
                    12600,
                ),
                (17, "Discount Magic", "Diamond Ring", 70000, 67900, 65100, 63000),
                (18, "Discount Potions", "Sprint Potion", 105, 101, 97, 94),
                (19, "Discount Potions", "Garlic Spray", 700, 678, 651, 630),
                (20, "Discount Potions", "Vial of Holy Water", 1400, 1357, 1302, 1260),
                (21, "Discount Potions", "Blood Potion", 30000, 30000, 30000, 30000),
                (22, "Discount Potions", "Necromancer", 25, 25, 25, 25),
                (23, "Discount Scrolls", "Scroll of Turning", 350, 339, 325, 315),
                (24, "Discount Scrolls", "Scroll of Succour", 525, 509, 488, 472),
                (25, "Discount Scrolls", "Scroll of Displacement", 700, 678, 651, 630),
                (26, "Discount Scrolls", "Scroll of Summoning", 1050, 1018, 976, 945),
                (
                    27,
                    "Discount Scrolls",
                    "Scroll of Accounting",
                    3500,
                    3394,
                    3255,
                    3150,
                ),
                (
                    28,
                    "Discount Scrolls",
                    "Scroll of Teleportation",
                    3500,
                    3394,
                    3255,
                    3150,
                ),
                (29, "Dark Desires", "Perfect Dandelion", 50, 48, 46, 45),
                (30, "Dark Desires", "Sprint Potion", 150, 145, 139, 135),
                (31, "Dark Desires", "Perfect Red Rose", 500, 485, 465, 450),
                (32, "Dark Desires", "Scroll of Turning", 500, 485, 465, 450),
                (33, "Dark Desires", "Scroll of Succour", 750, 727, 697, 675),
                (34, "Dark Desires", "Scroll of Bondage", 910, 882, 846, 819),
                (35, "Dark Desires", "Garlic Spray", 1000, 970, 930, 900),
                (36, "Dark Desires", "Scroll of Displacement", 1000, 970, 930, 900),
                (37, "Dark Desires", "Perfect Black Orchid", 1137, 1102, 1057, 1023),
                (38, "Dark Desires", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (39, "Dark Desires", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (40, "Dark Desires", "Wooden Stake", 4000, 3880, 3720, 3600),
                (41, "Dark Desires", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (42, "Dark Desires", "Scroll of Teleportation", 5000, 4850, 4650, 4500),
                (43, "Dark Desires", "UV Grenade", 5000, 4850, 4650, 4500),
                (44, "Dark Desires", "Ring of Resistance", 20000, 19400, 18600, 18000),
                (45, "Dark Desires", "Diamond Ring", 100000, 97000, 93000, 90000),
                (46, "Interesting Times", "Perfect Dandelion", 50, 48, 46, 45),
                (47, "Interesting Times", "Sprint Potion", 150, 145, 139, 135),
                (48, "Interesting Times", "Perfect Red Rose", 500, 485, 465, 450),
                (49, "Interesting Times", "Scroll of Turning", 500, 485, 465, 450),
                (50, "Interesting Times", "Scroll of Succour", 750, 727, 697, 675),
                (51, "Interesting Times", "Scroll of Bondage", 910, 882, 846, 819),
                (52, "Interesting Times", "Garlic Spray", 1000, 970, 930, 900),
                (
                    53,
                    "Interesting Times",
                    "Scroll of Displacement",
                    1000,
                    970,
                    930,
                    900,
                ),
                (
                    54,
                    "Interesting Times",
                    "Perfect Black Orchid",
                    1137,
                    1102,
                    1057,
                    1023,
                ),
                (
                    55,
                    "Interesting Times",
                    "Scroll of Summoning",
                    1500,
                    1455,
                    1395,
                    1350,
                ),
                (56, "Interesting Times", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (57, "Interesting Times", "Wooden Stake", 4000, 3880, 3720, 3600),
                (
                    58,
                    "Interesting Times",
                    "Scroll of Accounting",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (
                    59,
                    "Interesting Times",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (60, "Interesting Times", "UV Grenade", 5000, 4850, 4650, 4500),
                (
                    61,
                    "Interesting Times",
                    "Ring of Resistance",
                    20000,
                    19400,
                    18600,
                    18000,
                ),
                (62, "Interesting Times", "Diamond Ring", 100000, 97000, 93000, 90000),
                (63, "Sparks", "Perfect Dandelion", 50, 48, 46, 45),
                (64, "Sparks", "Sprint Potion", 150, 145, 139, 135),
                (65, "Sparks", "Perfect Red Rose", 500, 485, 465, 450),
                (66, "Sparks", "Scroll of Turning", 500, 485, 465, 450),
                (67, "Sparks", "Scroll of Succour", 750, 727, 697, 675),
                (68, "Sparks", "Scroll of Bondage", 910, 882, 846, 819),
                (69, "Sparks", "Garlic Spray", 1000, 970, 930, 900),
                (70, "Sparks", "Scroll of Displacement", 1000, 970, 930, 900),
                (71, "Sparks", "Perfect Black Orchid", 1137, 1102, 1057, 1023),
                (72, "Sparks", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (73, "Sparks", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (74, "Sparks", "Wooden Stake", 4000, 3880, 3720, 3600),
                (75, "Sparks", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (76, "Sparks", "Scroll of Teleportation", 5000, 4850, 4650, 4500),
                (77, "Sparks", "UV Grenade", 5000, 4850, 4650, 4500),
                (78, "Sparks", "Ring of Resistance", 20000, 19400, 18600, 18000),
                (79, "Sparks", "Diamond Ring", 100000, 97000, 93000, 90000),
                (80, "The Magic Box", "Perfect Dandelion", 50, 48, 46, 45),
                (81, "The Magic Box", "Sprint Potion", 150, 145, 139, 135),
                (82, "The Magic Box", "Perfect Red Rose", 500, 485, 465, 450),
                (83, "The Magic Box", "Scroll of Turning", 500, 485, 465, 450),
                (84, "The Magic Box", "Scroll of Succour", 750, 727, 697, 675),
                (85, "The Magic Box", "Scroll of Bondage", 910, 882, 846, 819),
                (86, "The Magic Box", "Garlic Spray", 1000, 970, 930, 900),
                (87, "The Magic Box", "Scroll of Displacement", 1000, 970, 930, 900),
                (88, "The Magic Box", "Perfect Black Orchid", 1137, 1102, 1057, 1023),
                (89, "The Magic Box", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (90, "The Magic Box", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (91, "The Magic Box", "Wooden Stake", 4000, 3880, 3720, 3600),
                (92, "The Magic Box", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (
                    93,
                    "The Magic Box",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (94, "The Magic Box", "UV Grenade", 5000, 4850, 4650, 4500),
                (95, "The Magic Box", "Ring of Resistance", 20000, 19400, 18600, 18000),
                (96, "The Magic Box", "Diamond Ring", 100000, 97000, 93000, 90000),
                (97, "White Light", "Perfect Dandelion", 50, 48, 46, 45),
                (98, "White Light", "Sprint Potion", 150, 145, 139, 135),
                (99, "White Light", "Perfect Red Rose", 500, 485, 465, 450),
                (100, "White Light", "Scroll of Turning", 500, 485, 465, 450),
                (101, "White Light", "Scroll of Succour", 750, 727, 697, 675),
                (102, "White Light", "Scroll of Bondage", 910, 882, 846, 819),
                (103, "White Light", "Garlic Spray", 1000, 970, 930, 900),
                (104, "White Light", "Scroll of Displacement", 1000, 970, 930, 900),
                (105, "White Light", "Perfect Black Orchid", 1137, 1102, 1057, 1023),
                (106, "White Light", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (107, "White Light", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (108, "White Light", "Wooden Stake", 4000, 3880, 3720, 3600),
                (109, "White Light", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (110, "White Light", "Scroll of Teleportation", 5000, 4850, 4650, 4500),
                (111, "White Light", "UV Grenade", 5000, 4850, 4650, 4500),
                (112, "White Light", "Ring of Resistance", 20000, 19400, 18600, 18000),
                (113, "White Light", "Diamond Ring", 100000, 97000, 93000, 90000),
                (114, "McPotions", "Sprint Potion", 150, 145, 139, 135),
                (115, "McPotions", "Garlic Spray", 1000, 970, 930, 900),
                (116, "McPotions", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (117, "McPotions", "Blood Potion", 30000, 30000, 30000, 30000),
                (118, "McPotions", "Necromancer", 25, 25, 25, 25),
                (119, "Potable Potions", "Sprint Potion", 150, 145, 139, 135),
                (120, "Potable Potions", "Garlic Spray", 1000, 970, 930, 900),
                (121, "Potable Potions", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (122, "Potable Potions", "Blood Potion", 30000, 30000, 30000, 30000),
                (123, "Potable Potions", "Necromancer", 25, 25, 25, 25),
                (124, "Potion Distillery", "Sprint Potion", 150, 145, 139, 135),
                (125, "Potion Distillery", "Garlic Spray", 1000, 970, 930, 900),
                (
                    126,
                    "Potion Distillery",
                    "Vial of Holy Water",
                    2000,
                    1940,
                    1860,
                    1800,
                ),
                (127, "Potion Distillery", "Blood Potion", 30000, 30000, 30000, 30000),
                (128, "Potion Distillery", "Necromancer", 25, 25, 25, 25),
                (129, "Potionworks", "Sprint Potion", 150, 145, 139, 135),
                (130, "Potionworks", "Garlic Spray", 1000, 970, 930, 900),
                (131, "Potionworks", "Vial of Holy Water", 2000, 1940, 1860, 1800),
                (132, "Potionworks", "Blood Potion", 30000, 30000, 30000, 30000),
                (133, "Potionworks", "Necromancer", 25, 25, 25, 25),
                (134, "Silver Apothecary", "Sprint Potion", 150, 145, 139, 135),
                (135, "Silver Apothecary", "Garlic Spray", 1000, 970, 930, 900),
                (
                    136,
                    "Silver Apothecary",
                    "Vial of Holy Water",
                    2000,
                    1940,
                    1860,
                    1800,
                ),
                (137, "Silver Apothecary", "Blood Potion", 30000, 30000, 30000, 30000),
                (138, "Silver Apothecary", "Perfect Dandelion", 50, 48, 46, 45),
                (139, "Silver Apothecary", "Perfect Red Rose", 500, 485, 465, 450),
                (
                    140,
                    "Silver Apothecary",
                    "Perfect Black Orchid",
                    1137,
                    1102,
                    1057,
                    1023,
                ),
                (141, "Silver Apothecary", "Diamond Ring", 100000, 97000, 93000, 90000),
                (142, "Silver Apothecary", "Necromancer", 25, 25, 25, 25),
                (143, "The Potion Shoppe", "Sprint Potion", 150, 145, 139, 135),
                (144, "The Potion Shoppe", "Garlic Spray", 1000, 970, 930, 900),
                (
                    145,
                    "The Potion Shoppe",
                    "Vial of Holy Water",
                    2000,
                    1940,
                    1860,
                    1800,
                ),
                (146, "The Potion Shoppe", "Blood Potion", 30000, 30000, 30000, 30000),
                (147, "The Potion Shoppe", "Necromancer", 25, 25, 25, 25),
                (148, "Hermans Scrolls", "Scroll of Turning", 500, 485, 465, 450),
                (149, "Hermans Scrolls", "Scroll of Succour", 750, 727, 697, 675),
                (150, "Hermans Scrolls", "Scroll of Displacement", 1000, 970, 930, 900),
                (151, "Hermans Scrolls", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (
                    152,
                    "Hermans Scrolls",
                    "Scroll of Accounting",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (
                    153,
                    "Hermans Scrolls",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (154, "Paper and Scrolls", "Scroll of Turning", 500, 485, 465, 450),
                (155, "Paper and Scrolls", "Scroll of Succour", 750, 727, 697, 675),
                (
                    156,
                    "Paper and Scrolls",
                    "Scroll of Displacement",
                    1000,
                    970,
                    930,
                    900,
                ),
                (
                    157,
                    "Paper and Scrolls",
                    "Scroll of Summoning",
                    1500,
                    1455,
                    1395,
                    1350,
                ),
                (
                    158,
                    "Paper and Scrolls",
                    "Scroll of Accounting",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (
                    159,
                    "Paper and Scrolls",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (160, "Scrollmania", "Scroll of Turning", 500, 485, 465, 450),
                (161, "Scrollmania", "Scroll of Succour", 750, 727, 697, 675),
                (162, "Scrollmania", "Scroll of Displacement", 1000, 970, 930, 900),
                (163, "Scrollmania", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (164, "Scrollmania", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (165, "Scrollmania", "Scroll of Teleportation", 5000, 4850, 4650, 4500),
                (166, "Scrolls n Stuff", "Scroll of Turning", 500, 485, 465, 450),
                (167, "Scrolls n Stuff", "Scroll of Succour", 750, 727, 697, 675),
                (168, "Scrolls n Stuff", "Scroll of Displacement", 1000, 970, 930, 900),
                (169, "Scrolls n Stuff", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (
                    170,
                    "Scrolls n Stuff",
                    "Scroll of Accounting",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (
                    171,
                    "Scrolls n Stuff",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (172, "Scrolls R Us", "Scroll of Turning", 500, 485, 465, 450),
                (173, "Scrolls R Us", "Scroll of Succour", 750, 727, 697, 675),
                (174, "Scrolls R Us", "Scroll of Displacement", 1000, 970, 930, 900),
                (175, "Scrolls R Us", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (176, "Scrolls R Us", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (
                    177,
                    "Scrolls R Us",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (178, "Scrollworks", "Scroll of Turning", 500, 485, 465, 450),
                (179, "Scrollworks", "Scroll of Succour", 750, 727, 697, 675),
                (180, "Scrollworks", "Scroll of Displacement", 1000, 970, 930, 900),
                (181, "Scrollworks", "Scroll of Summoning", 1500, 1455, 1395, 1350),
                (182, "Scrollworks", "Scroll of Accounting", 5000, 4850, 4650, 4500),
                (183, "Scrollworks", "Scroll of Teleportation", 5000, 4850, 4650, 4500),
                (184, "Ye Olde Scrolles", "Scroll of Turning", 500, 485, 465, 450),
                (185, "Ye Olde Scrolles", "Scroll of Succour", 750, 727, 697, 675),
                (
                    186,
                    "Ye Olde Scrolles",
                    "Scroll of Displacement",
                    1000,
                    970,
                    930,
                    900,
                ),
                (
                    187,
                    "Ye Olde Scrolles",
                    "Scroll of Summoning",
                    1500,
                    1455,
                    1395,
                    1350,
                ),
                (
                    188,
                    "Ye Olde Scrolles",
                    "Scroll of Accounting",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (
                    189,
                    "Ye Olde Scrolles",
                    "Scroll of Teleportation",
                    5000,
                    4850,
                    4650,
                    4500,
                ),
                (
                    190,
                    "Eternal Aubade of Mystical Treasures",
                    "Perfect Dandelion",
                    55,
                    55,
                    55,
                    55,
                ),
                (
                    191,
                    "Eternal Aubade of Mystical Treasures",
                    "Sprint Potion",
                    165,
                    165,
                    165,
                    165,
                ),
                (
                    192,
                    "Eternal Aubade of Mystical Treasures",
                    "Perfect Red Rose",
                    550,
                    550,
                    550,
                    550,
                ),
                (
                    193,
                    "Eternal Aubade of Mystical Treasures",
                    "Scroll of Succour",
                    825,
                    25,
                    25,
                    25,
                ),
                (
                    194,
                    "Eternal Aubade of Mystical Treasures",
                    "Scroll of Bondage",
                    1001,
                    1001,
                    1001,
                    1001,
                ),
                (
                    195,
                    "Eternal Aubade of Mystical Treasures",
                    "Perfect Black Orchid",
                    1250,
                    1250,
                    1250,
                    1250,
                ),
                (
                    196,
                    "Eternal Aubade of Mystical Treasures",
                    "Gold Dawn to Dusk Tulip",
                    1500,
                    1500,
                    1500,
                    1500,
                ),
                (
                    197,
                    "Eternal Aubade of Mystical Treasures",
                    "Wooden Stake",
                    4400,
                    4400,
                    4400,
                    4400,
                ),
                (
                    198,
                    "Eternal Aubade of Mystical Treasures",
                    "Kitten",
                    10000,
                    10000,
                    10000,
                    10000,
                ),
                (
                    199,
                    "Eternal Aubade of Mystical Treasures",
                    "Wolf Pup",
                    12500,
                    12500,
                    12500,
                    12500,
                ),
                (
                    200,
                    "Eternal Aubade of Mystical Treasures",
                    "Dragons Egg",
                    17499,
                    17499,
                    17499,
                    17499,
                ),
                (
                    201,
                    "Eternal Aubade of Mystical Treasures",
                    "Silver Pocket Watch",
                    20000,
                    20000,
                    20000,
                    20000,
                ),
                (
                    202,
                    "Eternal Aubade of Mystical Treasures",
                    "Crystal Music Box",
                    25000,
                    25000,
                    25000,
                    25000,
                ),
                (
                    203,
                    "Eternal Aubade of Mystical Treasures",
                    "Blood Potion",
                    33000,
                    33000,
                    33000,
                    33000,
                ),
                (
                    204,
                    "Eternal Aubade of Mystical Treasures",
                    "Hand Mirror of Truth",
                    35000,
                    35000,
                    35000,
                    35000,
                ),
                (
                    205,
                    "Eternal Aubade of Mystical Treasures",
                    "Book of Spells",
                    44999,
                    44999,
                    44999,
                    44999,
                ),
                (
                    206,
                    "Eternal Aubade of Mystical Treasures",
                    "Ritual Gown",
                    55000,
                    55000,
                    55000,
                    55000,
                ),
                (
                    207,
                    "Eternal Aubade of Mystical Treasures",
                    "Silver Ruby Dagger",
                    65000,
                    65000,
                    65000,
                    65000,
                ),
                (
                    208,
                    "Eternal Aubade of Mystical Treasures",
                    "Onyx Coffin",
                    75000,
                    75000,
                    75000,
                    75000,
                ),
                (
                    209,
                    "Eternal Aubade of Mystical Treasures",
                    "Platinum Puzzle Rings",
                    115000,
                    115000,
                    115000,
                    115000,
                ),
                (
                    210,
                    "Eternal Aubade of Mystical Treasures",
                    "Diamond Succubus Earrings",
                    125000,
                    125000,
                    125000,
                    125000,
                ),
                (211, "The Cloister of Secrets", "Perfect Dandelion", 55, 55, 55, 55),
                (
                    212,
                    "The Cloister of Secrets",
                    "Perfect Red Rose",
                    550,
                    550,
                    550,
                    550,
                ),
                (
                    213,
                    "The Cloister of Secrets",
                    "Perfect Black Orchid",
                    1250,
                    1250,
                    1250,
                    1250,
                ),
                (
                    214,
                    "The Cloister of Secrets",
                    "Safety Deposit Box Key",
                    11000,
                    11000,
                    11000,
                    11000,
                ),
                (
                    215,
                    "The Cloister of Secrets",
                    "Necklace with Locket",
                    55000,
                    55000,
                    55000,
                    55000,
                ),
                (
                    216,
                    "The Cloister of Secrets",
                    "Flask of Heinous Deceptions",
                    77000,
                    77000,
                    77000,
                    77000,
                ),
                (
                    217,
                    "The Cloister of Secrets",
                    "Amulet of Insidious Illusions",
                    88000,
                    88000,
                    88000,
                    88000,
                ),
                (
                    218,
                    "The Cloister of Secrets",
                    "Golden Ring",
                    99000,
                    99000,
                    99000,
                    99000,
                ),
                (
                    219,
                    "The Cloister of Secrets",
                    "Diamond Ring",
                    110000,
                    110000,
                    110000,
                    110000,
                ),
                (
                    220,
                    "The Cloister of Secrets",
                    "Titanium-Platinum Ring",
                    110000,
                    110000,
                    110000,
                    110000,
                ),
                (221, "Grotto of Deceptions", "Scroll of Turning", 550, 550, 550, 550),
                (
                    222,
                    "Grotto of Deceptions",
                    "Scroll of Teleportation",
                    5500,
                    5500,
                    5500,
                    5500,
                ),
                (
                    223,
                    "Grotto of Deceptions",
                    "Scroll of Displacement",
                    1100,
                    1100,
                    1100,
                    1100,
                ),
                (224, "Grotto of Deceptions", "Scroll of Succour", 825, 825, 825, 825),
                (
                    225,
                    "Grotto of Deceptions",
                    "Vial of Holy Water",
                    2200,
                    2200,
                    2200,
                    2200,
                ),
                (226, "Grotto of Deceptions", "Garlic Spray", 1100, 1100, 1100, 1100),
                (227, "Grotto of Deceptions", "Sprint Potion", 165, 165, 165, 165),
                (228, "Grotto of Deceptions", "Perfect Dandelion", 55, 55, 55, 55),
                (229, "Grotto of Deceptions", "Perfect Red Rose", 550, 550, 550, 550),
                (
                    230,
                    "Grotto of Deceptions",
                    "Perfect Black Orchid",
                    1100,
                    1100,
                    1100,
                    1100,
                ),
                (231, "NightWatch Headquarters", "Memorial Candle", 200, 200, 200, 200),
                (
                    232,
                    "NightWatch Headquarters",
                    "Perfect Red Rose",
                    550,
                    550,
                    550,
                    550,
                ),
                (233, "The Ixora Estate", "Perfect Ixora Cluster", 550, 550, 550, 550),
                (234, "The Ixora Estate", "Perfect Dandelion", 55, 55, 55, 55),
                (
                    235,
                    "The Ixora Estate",
                    "Perfect Black Orchid",
                    1100,
                    1100,
                    1100,
                    1100,
                ),
                (236, "The Ixora Estate", "Perfect Red Rose", 550, 550, 550, 550),
                (237, "The White House", "Perfect Red Rose", 550, 550, 550, 550),
                (
                    238,
                    "The White House",
                    "Perfect Black Orchid",
                    1250,
                    1250,
                    1250,
                    1250,
                ),
                (
                    239,
                    "The White House",
                    "Pewter Celtic Cross",
                    10000,
                    10000,
                    10000,
                    10000,
                ),
                (240, "The White House", "Compass", 11999, 11999, 11999, 11999),
                (241, "The White House", "Pewter Tankard", 15000, 15000, 15000, 15000),
            ],
        ),
        (
            "REPLACE INTO discord_servers (id, name, invite_link) VALUES (?, ?, ?)",
            [
                (1, "RBC Community Map Hub", "https://discord.gg/rKamEZvK6X"),
                (2, "Ab Antiquo Headquarters", "https://discord.gg/AhPEzkJyA4"),
                (3, "Hellfire Club", "https://discord.gg/qZCbbKEt3z"),
                (4, "RB Improvement Group", "https://discord.gg/8ent8jn54u"),
                (5, "RBCH", "https://discord.gg/ktdG9FZ"),
                (
                    6,
                    "Raven Black: Boroughs and Barrios",
                    "https://discord.gg/RTSXJ5tC4d",
                ),
                (7, "RavenBlack Community Center", "https://discord.gg/SVMmGcvNCV"),
                (8, "The Moon over Orion", "https://discord.gg/EArPr7vqHC"),
                (
                    9,
                    "The Ravenblack Historical Society",
                    "https://discord.gg/zqPXpw8sMw",
                ),
                (10, "rêverie", "https://discord.gg/jAVHpGvgCf"),
            ],
        ),
    ]
    for query, data in initial_data:
        if (
                " INTO custom_css " in query
                and cursor.execute(
            "SELECT 1 FROM custom_css WHERE profile_name = 'Default' LIMIT 1"
        ).fetchone()
        ):
            continue  # Keep the user's Default rules and their order.
        try:
            cursor.executemany(query, data)
            logging.debug(
                f"Inserted initial data into: {query.split('INTO ')[1].split(' ')[0]}"
            )
        except sqlite3.Error as e:
            logging.error(
                "Failed to insert data into "
                f"{query.split('INTO ')[1].split(' ')[0]}: {e}"
            )
            raise
    conn.commit()


def migrate_schema(conn: sqlite3.Connection) -> None:
    """
    Migrate the database schema to the latest version.

    Handles sequential migrations:
    - v1 -> v2: Fixes custom_css, guilds, and shops tables.
    - v2 -> v3: Adds active_cookie column to characters table.
    - v3 -> v4: Adds last_scraped column to guilds and shops tables.
    """
    cursor = conn.cursor()
    cursor.execute("PRAGMA user_version")
    version = cursor.fetchone()[0]

    if version < 2:
        logging.info(
            "Applying schema migration: v1 → v2 (fixing custom_css, guilds, and shops)"
        )

        try:
            # --- Step 1: Fix custom_css table ---
            cursor.execute("PRAGMA table_info(custom_css)")
            columns = [col[1] for col in cursor.fetchall()]
            if "profile_name" not in columns:
                logging.info(
                    "custom_css missing profile_name column. Rebuilding custom_css "
                    "table."
                )
                cursor.execute("ALTER TABLE custom_css RENAME TO custom_css_old")
                cursor.execute(
                    """
                                        CREATE TABLE IF NOT EXISTS custom_css (
                                            profile_name TEXT NOT NULL,
                                            element TEXT NOT NULL,
                                            value TEXT NOT NULL,
                                            PRIMARY KEY (profile_name, element),
                                            FOREIGN KEY (profile_name) REFERENCES
                                            css_profiles(profile_name) ON DELETE CASCADE
                                        )
                                    """
                )
                try:
                    # noinspection SqlResolve
                    cursor.execute(
                        """
                                                INSERT INTO custom_css (element, value,
                                                profile_name)
                                                SELECT element, value, 'Default' FROM
                                                custom_css_old
                                            """
                    )
                    logging.info("Migrated old custom_css data successfully.")
                except sqlite3.Error as e:
                    logging.warning(f"Failed to migrate custom_css data: {e}")
                cursor.execute("DROP TABLE IF EXISTS custom_css_old")

            # --- Step 2: Fix guilds table ---
            cursor.execute("PRAGMA index_list(guilds)")
            indexes = cursor.fetchall()
            unique_names = [
                index[1] for index in indexes if index[2]
            ]  # index[2] == 1 means UNIQUE
            if not any("Name" in idx for idx in unique_names):
                logging.info(
                    "guilds table missing UNIQUE constraint on Name. Rebuilding guilds "
                    "table."
                )
                cursor.execute("ALTER TABLE guilds RENAME TO guilds_old")
                cursor.execute(
                    """
                                        CREATE TABLE IF NOT EXISTS guilds (
                                            ID INTEGER PRIMARY KEY,
                                            Name TEXT NOT NULL UNIQUE,
                                            Column TEXT NOT NULL,
                                            Row TEXT NOT NULL,
                                            next_update TIMESTAMP DEFAULT NULL
                                        )
                                    """
                )
                try:
                    # noinspection SqlResolve
                    cursor.execute(
                        """
                                                INSERT INTO guilds (ID, Name, `Column`,
                                                Row, next_update)
                                                SELECT ID, Name, `Column`, `Row`,
                                                next_update FROM guilds_old
                                            """
                    )
                    logging.info("Migrated old guilds data successfully.")
                except sqlite3.Error as e:
                    logging.warning(f"Failed to migrate guilds data: {e}")
                cursor.execute("DROP TABLE IF EXISTS guilds_old")

            # --- Step 3: Fix shops table ---
            cursor.execute("PRAGMA index_list(shops)")
            shops_indexes = cursor.fetchall()
            shops_has_unique_name = any(
                "Name" in idx for idx in shops_indexes if idx[2]
            )

            if not shops_has_unique_name:
                logging.info(
                    "shops table missing UNIQUE constraint on Name. Rebuilding shops "
                    "table."
                )
                cursor.execute("ALTER TABLE shops RENAME TO shops_old")
                cursor.execute(
                    """
                                        CREATE TABLE IF NOT EXISTS shops (
                                            ID INTEGER PRIMARY KEY,
                                            Name TEXT NOT NULL UNIQUE,
                                            Column TEXT NOT NULL,
                                            Row TEXT NOT NULL,
                                            next_update TIMESTAMP DEFAULT NULL
                                        )
                                    """
                )
                try:
                    # noinspection SqlResolve
                    cursor.execute(
                        """
                                                INSERT INTO shops (ID, Name, `Column`,
                                                Row, next_update)
                                                SELECT ID, Name, `Column`, `Row`,
                                                next_update FROM shops_old
                                            """
                    )
                    logging.info("Migrated old shops data successfully.")
                except sqlite3.Error as e:
                    logging.warning(f"Failed to migrate shops data: {e}")
                cursor.execute("DROP TABLE IF EXISTS shops_old")

            # --- Finish migration ---
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
            logging.info("Migration to v2 complete.")

        except sqlite3.Error as e:
            logging.error(f"Migration v2 failed: {e}")
            conn.rollback()
            raise

    if version < 3:
        logging.info(
            "Applying schema migration: v2 → v3 (add active_cookie to characters)"
        )

        try:
            cursor.execute("PRAGMA table_info(characters)")
            columns = [col[1] for col in cursor.fetchall()]
            if "active_cookie" not in columns:
                logging.info(
                    "characters table missing active_cookie column. Adding column."
                )
                cursor.execute(
                    "ALTER TABLE characters ADD COLUMN active_cookie INTEGER DEFAULT "
                    "NULL"
                )
            else:
                logging.info(
                    "characters table already has active_cookie column. Skipping."
                )

            conn.execute("PRAGMA user_version = 3")
            conn.commit()
            logging.info("Migration to v3 complete.")

        except sqlite3.Error as e:
            logging.error(f"Migration v3 failed: {e}")
            conn.rollback()
            raise

    if version < 4:
        logging.info(
            "Applying schema migration: v3 → v4 (add last_scraped to guilds and shops)"
        )

        try:
            # --- Add last_scraped to guilds ---
            cursor.execute("PRAGMA table_info(guilds)")
            guilds_columns = [col[1] for col in cursor.fetchall()]
            if "last_scraped" not in guilds_columns:
                logging.info("guilds table missing last_scraped column. Adding column.")
                cursor.execute(
                    "ALTER TABLE guilds ADD COLUMN last_scraped TEXT DEFAULT NULL"
                )
            else:
                logging.info("guilds table already has last_scraped column. Skipping.")

            # --- Add last_scraped to shops ---
            cursor.execute("PRAGMA table_info(shops)")
            shops_columns = [col[1] for col in cursor.fetchall()]
            if "last_scraped" not in shops_columns:
                logging.info("shops table missing last_scraped column. Adding column.")
                cursor.execute(
                    "ALTER TABLE shops ADD COLUMN last_scraped TEXT DEFAULT NULL"
                )
            else:
                logging.info("shops table already has last_scraped column. Skipping.")

            conn.execute("PRAGMA user_version = 4")
            conn.commit()
            logging.info("Migration to v4 complete.")

        except sqlite3.Error as e:
            logging.error(f"Migration v4 failed: {e}")
            conn.rollback()
            raise


# -----------------------
# CSS Profiles
# -----------------------

CSS_DIR = APP_DIR / "css"
CSS_PROFILE_FILE_PREFIX = "css_profile_file:"
CSS_SEEDED_PREFIX = "css_seeded:"
# Bundled themes offered as available (not active) profiles. Each maps to a
# bare filename inside CSS_DIR and is read from disk, so updates to the shipped
# file reach users who have not edited the theme.
PACKAGED_CSS_PROFILES = {"Fern": "fern.css"}


def read_packaged_css(filename: str | None) -> str | None:
    """Read a bundled theme from CSS_DIR, or return None (logged) if unusable."""
    name = (filename or "").strip()
    if (
            not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or Path(name).name != name
    ):
        logging.warning(
            "Ignoring CSS profile file %r: only bare filenames inside the css folder "
            "are allowed",
            name,
        )
        return None
    try:
        return (CSS_DIR / name).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        logging.warning(
            "CSS profile file %s is unavailable (%s); falling back to stored rules",
            name,
            e,
        )
        return None


def css_profile_file(conn: sqlite3.Connection, profile: str) -> str | None:
    """Return the bundled filename a profile points to, if any."""
    row = conn.execute(
        "SELECT setting_value FROM settings WHERE setting_name = ?",
        (CSS_PROFILE_FILE_PREFIX + profile,),
    ).fetchone()
    return str(row[0]) if row and row[0] else None


def resolve_css_profile(conn: sqlite3.Connection, profile: str) -> str:
    """Return a profile's CSS: its bundled file if mapped and readable, else its stored
    rules.

    Stored rules are read in insertion order (``ORDER BY rowid``) so ``@import``
    statements and later overrides keep their original position (AUD-056).

    The bundled file is used only while the profile still exists and has no
    stored rules. This build never stores rules for a mapped profile, so rules
    beside a mapping were saved by an older build that did not know about the
    mapping, and the user's edits win.
    """
    rules = conn.execute(
        "SELECT element, value FROM custom_css WHERE profile_name = ? ORDER BY rowid",
        (profile,),
    ).fetchall()
    filename = css_profile_file(conn, profile)
    profile_exists = conn.execute(
        "SELECT 1 FROM css_profiles WHERE profile_name = ?", (profile,)
    ).fetchone()
    if filename and profile_exists and not rules:
        css = read_packaged_css(filename)
        if css is not None:
            return css
    return "\n".join(f"{element} {{ {value} }}" for element, value in rules)


def seed_packaged_css_profiles(conn: sqlite3.Connection) -> None:
    """Offer bundled themes once each, without activating or overwriting anything.

    An existing profile with the same name is left alone, and a seeded theme the
    user later deletes is not recreated.
    """
    # Older builds left the active setting on a deleted profile. Repair that
    # first, so a bundled theme seeded under the same name never becomes active
    # (and starts loading its external fonts/images) without the user choosing it.
    conn.execute(
        """
        UPDATE settings SET setting_value = 'Default'
        WHERE setting_name = 'css_profile'
          AND setting_value NOT IN (SELECT profile_name FROM css_profiles)
        """
    )
    for profile, filename in PACKAGED_CSS_PROFILES.items():
        marker = CSS_SEEDED_PREFIX + profile
        if conn.execute(
                "SELECT 1 FROM settings WHERE setting_name = ?", (marker,)
        ).fetchone():
            continue
        if not (CSS_DIR / filename).is_file():
            continue  # Try again on a later launch if the file ships then.
        exists = conn.execute(
            "SELECT 1 FROM css_profiles WHERE profile_name = ?", (profile,)
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO css_profiles (profile_name) VALUES (?)", (profile,)
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (setting_name, setting_value) VALUES "
                "(?, ?)",
                (CSS_PROFILE_FILE_PREFIX + profile, filename),
            )
        conn.execute(
            "INSERT OR REPLACE INTO settings (setting_name, setting_value) VALUES (?, "
            "'1')",
            (marker,),
        )


def ensure_building_revision_triggers(conn: sqlite3.Connection) -> None:
    """Install revision invalidation before any building duplicate cleanup."""
    cursor = conn.cursor()
    building_tables = (
        "banks",
        "taverns",
        "transits",
        "userbuildings",
        "placesofinterest",
    )
    # Older versions replace these tables without updating the
    # marker. Persist invalidation in SQLite so it still runs
    # after a rollback to an older app using the same file.
    # Literal SQL rather than an interpolated table name (CWE-89).
    # The trigger clears the stored revision only when a table is
    # emptied: merging duplicate sightings deletes single rows
    # outside this snapshot path, and that alone must not
    # invalidate the revision the next same-revision refresh
    # compares against.
    revision_triggers = {
        "banks": """CREATE TRIGGER invalidate_building_revision_banks
            AFTER DELETE ON banks
            BEGIN
                DELETE FROM settings
                 WHERE setting_name = 'locations_buildings_last_updated'
                   AND NOT EXISTS (SELECT 1 FROM banks);
            END""",
        "taverns": """CREATE TRIGGER invalidate_building_revision_taverns
            AFTER DELETE ON taverns
            BEGIN
                DELETE FROM settings
                 WHERE setting_name = 'locations_buildings_last_updated'
                   AND NOT EXISTS (SELECT 1 FROM taverns);
            END""",
        "transits": """CREATE TRIGGER invalidate_building_revision_transits
            AFTER DELETE ON transits
            BEGIN
                DELETE FROM settings
                 WHERE setting_name = 'locations_buildings_last_updated'
                   AND NOT EXISTS (SELECT 1 FROM transits);
            END""",
        "userbuildings": """CREATE TRIGGER invalidate_building_revision_userbuildings
            AFTER DELETE ON userbuildings
            BEGIN
                DELETE FROM settings
                 WHERE setting_name = 'locations_buildings_last_updated'
                   AND NOT EXISTS (SELECT 1 FROM userbuildings);
            END""",
        "placesofinterest": """CREATE TRIGGER
        invalidate_building_revision_placesofinterest
            AFTER DELETE ON placesofinterest
            BEGIN
                DELETE FROM settings
                 WHERE setting_name = 'locations_buildings_last_updated'
                   AND NOT EXISTS (SELECT 1 FROM placesofinterest);
            END""",
    }
    # A database written by the previous build already holds
    # these triggers with the unconditional body, so a name
    # check alone would keep the old definition forever.
    # Replace any trigger whose stored text is not this one.
    revision_trigger_drops = {
        "banks": "DROP TRIGGER IF EXISTS invalidate_building_revision_banks",
        "taverns": "DROP TRIGGER IF EXISTS invalidate_building_revision_taverns",
        "transits": "DROP TRIGGER IF EXISTS invalidate_building_revision_transits",
        "userbuildings": (
            "DROP TRIGGER IF EXISTS "
            "invalidate_building_revision_userbuildings"
        ),
        "placesofinterest": (
            "DROP TRIGGER IF EXISTS "
            "invalidate_building_revision_placesofinterest"
        ),
    }
    # DDL alone does not start a transaction in sqlite3. A savepoint makes
    # trigger replacement atomic at startup and nests inside a running sync.
    conn.execute("SAVEPOINT building_revision_triggers")
    try:
        installed_triggers = {
            name: (sql or "")
            for name, sql in cursor.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        for table in building_tables:
            stored_trigger = installed_triggers.get(
                f"invalidate_building_revision_{table}"
            )
            if stored_trigger is not None and "NOT EXISTS" in stored_trigger:
                continue
            if stored_trigger is None:
                # No trigger at all: a build older than this one may
                # have replaced these tables without clearing the
                # revision, so the stored value cannot be trusted.
                cursor.execute(
                    "DELETE FROM settings WHERE setting_name = "
                    "'locations_buildings_last_updated'"
                )
            else:
                # Only the definition is outdated. The stored
                # revision still describes the rows in the table, so
                # keep it: clearing it here would let a
                # same-revision feed replace the tables and drop
                # discoveries the snapshot does not contain.
                cursor.execute(revision_trigger_drops[table])
            cursor.execute(revision_triggers[table])
    except BaseException:
        conn.execute("ROLLBACK TO SAVEPOINT building_revision_triggers")
        conn.execute("RELEASE SAVEPOINT building_revision_triggers")
        raise
    conn.execute("RELEASE SAVEPOINT building_revision_triggers")


def initialize_database(db_path: str | Path = DB_PATH) -> bool:
    """
    Initialize the SQLite database with the required schema and data.

    Args:
        db_path (str, optional): Path to the SQLite database file. Defaults to DB_PATH.

    Returns:
        bool: True if initialization succeeds, False if an error occurs.
    """
    try:
        with sqlite3.connect(db_path) as conn:
            conn.execute("PRAGMA foreign_keys = ON")  # Enable foreign key support
            create_tables(conn)  # Fist create missing tables
            ensure_credential_namespace(conn)
            migrate_schema(conn)  # Then migrate schema
            # Location indexes must be created after migration: rebuilding
            # shops/guilds drops any indexes created beforehand.
            ensure_location_indexes(conn)
            ensure_mover_learned_at(conn)
            ensure_mover_schedule_triggers(conn)
            ensure_building_revision_triggers(conn)
            insert_initial_data(conn)  # THEN populate defaults
            seed_packaged_css_profiles(conn)
            conn.execute(
                """
                INSERT OR IGNORE INTO shops (Name, `Column`, Row)
                SELECT DISTINCT shop_name, 'NA', 'NA'
                FROM shop_items
                WHERE shop_name IS NOT NULL AND TRIM(shop_name) <> ''
                """
            )
            # Guild names are otherwise only known after the first data sync;
            # the guild learners need them before that (AUD-058/072).
            conn.executemany(
                "INSERT OR IGNORE INTO guilds (Name, `Column`, Row) VALUES (?, 'NA', "
                "'NA')",
                [(name,) for name in GUILD_NAMES],
            )
            if expire_moved_locations(conn, utc_now_text()):
                logging.info("Cleared shop/guild locations past their move time")
            # Older seeds and bot data stored some names in other spellings.
            # After expiry, so a spelling whose move time passed is already
            # cleared and the merge keeps a row that is still valid.
            merged = merge_location_name_variants(conn)
            if merged:
                logging.info(
                    "Gave %d location row(s) their real names (AUD-059)", merged
                )
            logging.info(f"Database initialized successfully at {db_path}")
            return True
    except sqlite3.Error as e:
        logging.error(f"Failed to initialize database at {db_path}: {e}")
        return False


# Call database initialization
if not ensure_directories_exist():  # Ensure directories exist first
    logging.error(
        "Required directories could not be created. Aborting database initialization."
    )
elif not initialize_database():
    logging.warning("Database initialization failed. Application may encounter issues.")
_secure_data_permissions()


# -----------------------
# Load Data from Database
# -----------------------


def load_data(load_session: bool = True) -> tuple:
    """
    Load map-related data from the SQLite database.

    When ``load_session`` is true, also loads:
    - keybind configuration
    - active CSS profile
    - last active character
    - most recent destination
    """
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()

            # -----------------------
            # Coordinate Mappings
            # -----------------------

            cursor.execute("SELECT Name, Coordinate FROM columns ORDER BY ID")
            columns = {name: coord for name, coord in cursor.fetchall()}

            cursor.execute("SELECT Name, Coordinate FROM rows ORDER BY ID")
            rows = {name: coord for name, coord in cursor.fetchall()}

            def to_coords(
                street_name: str, street_row: str
            ) -> tuple[int | None, int | None]:
                """Resolve a street pair to map coordinates."""
                if street_name not in columns or street_row not in rows:
                    logging.warning(
                        "Could not resolve coordinates for %s & %s",
                        street_name,
                        street_row,
                    )
                    return None, None
                return columns[street_name] + 1, rows[street_row] + 1

            # -----------------------
            # Banks (string-based)
            # -----------------------

            banks_coordinates: dict[str, tuple[str, str]] = {}
            cursor.execute("SELECT Column, Row FROM banks")
            for col_name, row_name in cursor.fetchall():
                canonical_col = canonical_street_label(col_name)
                canonical_row = canonical_street_label(row_name)
                if canonical_col is None or canonical_row is None:
                    continue
                banks_coordinates[canonical_intersection_label(col_name, row_name)] = (
                    canonical_col,
                    canonical_row,
                )

            # -----------------------
            # Coordinate-Based Entities
            # -----------------------

            taverns_coordinates = {
                name: to_coords(col, row)
                for name, col, row in cursor.execute(
                    "SELECT Name, Column, Row FROM taverns"
                )
            }

            transits_coordinates = {
                name: to_coords(col, row)
                for name, col, row in cursor.execute(
                    "SELECT Name, Column, Row FROM transits"
                )
            }

            user_buildings_coordinates = {
                name: to_coords(col, row)
                for name, col, row in cursor.execute(
                    "SELECT Name, Column, Row FROM userbuildings"
                )
            }

            # -----------------------
            # Color Mappings
            # -----------------------

            color_mappings: dict[str, PySide6.QtGui.QColor] = {}
            for type_, color in cursor.execute(
                    "SELECT type, color FROM color_mappings"
            ):
                qcolor = PySide6.QtGui.QColor(color)
                if not qcolor.isValid():
                    logging.warning(
                        "Invalid color value for '%s': %s",
                        type_,
                        color,
                    )
                    qcolor = PySide6.QtGui.QColor("#000000")
                color_mappings[type_] = qcolor

            # -----------------------
            # Shops & Guilds
            # -----------------------

            shops_coordinates = {
                name: to_coords(col, row)
                for name, col, row in cursor.execute(
                    "SELECT Name, Column, Row FROM shops"
                )
                if col != "NA" and row != "NA"
            }

            guilds_coordinates = {
                name: to_coords(col, row)
                for name, col, row in cursor.execute(
                    "SELECT Name, Column, Row FROM guilds"
                )
                if col != "NA" and row != "NA"
            }

            # -----------------------
            # Points of Interest
            # -----------------------

            places_of_interest_coordinates: dict[str, tuple[int, int]] = {}
            cursor.execute("SELECT Name, Column, Row FROM placesofinterest")

            for name, col, row in cursor.fetchall():
                coords = to_coords(col, row)
                if coords[0] is None or coords[1] is None:
                    logging.warning(
                        "Skipping POI '%s' due to unresolved coordinates (%s, %s)",
                        name,
                        col,
                        row,
                    )
                else:
                    # noinspection PyTypeChecker
                    places_of_interest_coordinates[name] = (
                        int(coords[0]),
                        int(coords[1])
                    )

            # -----------------------
            # Settings
            # -----------------------

            cursor.execute(
                "SELECT setting_value FROM settings WHERE setting_name = "
                "'keybind_config'"
            )
            row = cursor.fetchone()
            keybind_config = int(row[0]) if row else 1

            cursor.execute(
                "SELECT setting_value FROM settings WHERE setting_name = 'css_profile'"
            )
            row = cursor.fetchone()
            current_css_profile = row[0] if row else "Default"

            selected_character = None
            last_destination = None

            if load_session:
                # -----------------------
                # Last Active Character
                # -----------------------
                cursor.execute("SELECT character_id FROM last_active_character LIMIT 1")
                row = cursor.fetchone()

                if row:
                    character_id = row[0]
                    cursor.execute(
                        "SELECT id, name, password FROM characters WHERE id = ?",
                        (character_id,),
                    )
                    char = cursor.fetchone()

                    if char:
                        selected_character = {
                            "id": char[0],
                            "name": char[1],
                            "password": load_character_secret(conn, char[0], char[2]),
                        }

                        cursor.execute(
                            """
                            SELECT col, row
                            FROM destinations
                            WHERE character_id = ?
                            ORDER BY id DESC
                            LIMIT 1
                            """,
                            (character_id,),
                        )
                        dest = cursor.fetchone()
                        if dest:
                            last_destination = (dest[0], dest[1])

            logging.debug("Database data loaded successfully")

            return (
                columns,
                rows,
                banks_coordinates,
                taverns_coordinates,
                transits_coordinates,
                user_buildings_coordinates,
                color_mappings,
                shops_coordinates,
                guilds_coordinates,
                places_of_interest_coordinates,
                keybind_config,
                current_css_profile,
                selected_character,
                last_destination,
            )

    except sqlite3.Error as exc:
        logging.error(
            "Failed to load data from database %s: %s",
            DB_PATH,
            exc,
        )
        raise


# -----------------------
# Webview Cookie Database
# -----------------------


def redact_cookie_value(name: str, value: str) -> str:
    """Return a log-safe version of a cookie value.

    The RavenBlack 'ip' cookie is 'username#password'. We never want the
    password written to the on-disk logs, but the login/logout distinction is
    important when troubleshooting: a login cookie carries a password portion
    while a logout cookie does not. So we keep the username and the '#'
    separator and mask only the password characters:

        login  -> "username#####"   (password present, obfuscated)
        logout -> "username#"        (no password portion)

    Non-'ip' cookies are returned unchanged.
    """
    if name == "ip" and "#" in value:
        username, password = value.split("#", 1)
        return f"{username}#{'#####' if password else ''}"
    return value


def save_cookie_to_db(cookie: QNetworkCookie) -> bool:
    """
    Save or update a single cookie in the SQLite database.

    Cookies are uniquely identified by (name, domain, path).
    """
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()

            name = bytes(cookie.name().data()).decode(errors="replace")
            value = bytes(cookie.value().data()).decode(errors="replace")
            domain = cookie.domain()
            path = cookie.path()

            expiration = (
                cookie.expirationDate().toString(Qt.DateFormat.ISODate)
                if not cookie.isSessionCookie()
                else None
            )

            secure = int(cookie.isSecure())
            httponly = int(cookie.isHttpOnly())
            cursor.execute(
                "SELECT id FROM cookies WHERE name = ? AND domain = ? AND path = ? "
                "ORDER BY id LIMIT 1",
                (name, domain, path),
            )
            row = cursor.fetchone()
            if row:
                cookie_id = row[0]
                cursor.execute(
                    """
                    UPDATE cookies SET value = NULL, expiration = ?, secure = ?,
                    httponly = ?
                    WHERE id = ?
                    """,
                    (expiration, secure, httponly, cookie_id),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO cookies
                        (name, value, domain, path, expiration, secure, httponly)
                    VALUES (?, NULL, ?, ?, ?, ?, ?)
                    """,
                    (name, domain, path, expiration, secure, httponly),
                )
                cookie_id = cursor.lastrowid
                if cookie_id is None:
                    raise sqlite3.IntegrityError("Insert did not return a row ID")
            store_cookie_secret(conn, cookie_id, value)

            conn.commit()

            logging.debug(
                "Saved/updated cookie '%s' for domain '%s'",
                name,
                domain,
            )
            return True

    except (CredentialStoreError, sqlite3.Error) as exc:
        logging.error(
            "Failed to save/update cookie '%s': %s",
            bytes(cookie.name().data()).decode(errors="replace"),
            exc,
        )
        return False


def load_cookies_from_db() -> list[QNetworkCookie]:
    """
    Load all stored cookies from the SQLite database.
    """
    cookies: list[QNetworkCookie] = []

    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, name, value, domain, path, expiration, secure, httponly
                FROM cookies
                """
            )

            for (
                    cookie_id,
                    name,
                    value,
                    domain,
                    path,
                    expiration,
                    secure,
                    httponly,
            ) in cursor.fetchall():
                value = load_cookie_secret(conn, cookie_id, name, domain, path, value)
                if value is None:
                    logging.warning(
                        "Skipping cookie '%s' because its secret is unavailable", name
                    )
                    continue
                cookie = QNetworkCookie(
                    name.encode(),
                    value.encode(),
                )
                cookie.setDomain(domain)
                cookie.setPath(path)

                if expiration:
                    cookie.setExpirationDate(
                        QDateTime.fromString(
                            expiration,
                            Qt.DateFormat.ISODate,
                        )
                    )

                cookie.setSecure(bool(secure))
                cookie.setHttpOnly(bool(httponly))
                cookies.append(cookie)

            vacuum_migrated_secrets(conn)

        logging.debug(
            "Loaded %d cookies from database",
            len(cookies),
        )

    except sqlite3.Error as exc:
        logging.error("Failed to load cookies: %s", exc)

    return cookies


def clear_cookie_db() -> bool:
    """
    Remove all cookies from the SQLite database.
    """
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, name FROM cookies")
            cookie_keys = cursor.fetchall()
            conn.execute("PRAGMA secure_delete = ON")
            cursor.execute("DELETE FROM cookies")
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            for cookie_id, name in cookie_keys if not SQLITE_CREDENTIAL_STORAGE else ():
                try:
                    delete_secret(COOKIE_SECRET_NAMESPACE, cookie_secret_id(cookie_id))
                except CredentialStoreError as exc:
                    logging.error("Failed to delete cookie secret '%s': %s", name, exc)
                    return False

        logging.info("Cleared all cookies from database")
        return True

    except sqlite3.Error as exc:
        logging.error("Failed to clear cookies: %s", exc)
        return False


# -----------------------
# Splash Messages Decorator
# -----------------------

from functools import wraps
from typing import Callable, Any


def splash_message(
    splash_source: Callable[[Any], Any] | Any,
    message: str | None = None,
):
    """
    Decorator to display a startup splash message before executing a method.

    Args:
        splash_source:
            Either a callable (e.g. lambda self: self.splash)
            or a splash instance.
        message:
            Optional explicit message to display. If omitted, the
            function name is used.
    """

    def decorator(func):
        """Wrap a startup step with a progress message."""

        @wraps(func)
        def wrapper(self, *args, **kwargs):
            """Run the startup step even if the splash screen is unavailable."""
            try:
                splash = (
                    splash_source(self) if callable(splash_source) else splash_source
                )

                if splash is not None:
                    # Defensive: ensure Qt object is still valid and visible
                    try:
                        if hasattr(splash, "isHidden") and not splash.isHidden():
                            show_message = getattr(splash, "show_message", None)
                            if callable(show_message):
                                show_message(message or func.__name__)
                    except (RuntimeError, AttributeError):
                        # Splash issues must never block execution
                        pass

            except (RuntimeError, AttributeError):
                # Any splash-related failure must be silent
                pass

            return func(self, *args, **kwargs)

        return wrapper

    return decorator


# -----------------------
# OS-Specific Environment Setup
# -----------------------


def configure_qtwebengine_environment() -> None:
    """
    Apply OS-specific environment variables required for QtWebEngine stability.

    These must be set BEFORE any QtWebEngine components are initialized.
    """
    platform_name = sys.platform

    if platform_name.startswith("linux"):
        # Linux / Proton / containerized environments
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--disable-gpu --disable-gpu-compositing",
        )
        # Virtual machines frequently expose an incomplete GLX/GBM stack.
        # Let Chromium use software rendering instead of failing during view
        # initialization when the host GPU cannot provide a scanout buffer.
        # Keep Qt Quick usable when the VM has no working GLX/EGL context.
        # Disabling the XCB integration entirely also prevents the app's own
        # Qt widgets from rendering, so use Qt's software backend instead.
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        os.environ.setdefault("QT_OPENGL", "software")

    elif platform_name == "darwin":
        # macOS (notably VMware / Parallels GPU instability)
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--disable-gpu",
        )
        os.environ.setdefault(
            "QTWEBENGINE_DICTIONARIES_PATH",
            "/tmp",
        )


# Apply environment configuration immediately at import time
configure_qtwebengine_environment()


# -----------------------
# Startup Data Fetch
# -----------------------


def _fetch_locations_json(timeout: int) -> dict:
    """GET and parse locations.json, raising ValueError on invalid JSON.

    The response's HTTP ``Date`` (the server's own clock) is kept on the
    snapshot under ``SERVER_NOW_KEY``, so its ``last_updated`` is judged
    against server time rather than this machine's clock.
    """
    # This machine's clock when the request leaves. The server's Date is
    # produced after that, so transfer and decode time can only make the
    # offset to the server's clock look larger (moving the local-sighting
    # cutoff earlier, which keeps sightings), never push it later.
    sent_at = datetime.now(timezone.utc)
    json_response = requests.get(UPDATE_LOCATIONS_URL, timeout=timeout)
    json_response.raise_for_status()
    try:
        data = json_response.json()
    except ValueError as exc:
        raise ValueError("Invalid JSON received from locations endpoint") from exc
    if isinstance(data, dict):
        # Only ever set from the response header, never from the feed.
        data.pop(SERVER_NOW_KEY, None)
        data.pop(LOCAL_AT_SERVER_NOW_KEY, None)
        server_now = _response_server_now(json_response)
        if server_now is not None:
            data[SERVER_NOW_KEY] = server_now.strftime(SERVER_NOW_FORMAT)
            data[LOCAL_AT_SERVER_NOW_KEY] = sent_at.strftime(SERVER_NOW_FORMAT)
    return data


# How far ahead of "now" a server timestamp may be and still count as valid.
# "Now" is the API server's clock (its HTTP Date header) when a response
# carried one, otherwise this machine's clock.
SERVER_TIMESTAMP_SKEW = timedelta(minutes=5)
# Snapshot key holding the server's UTC time from the response's Date header.
# The bot never sets this key. The location loader drops it from incoming data.
SERVER_NOW_KEY = "_server_now"
# This machine's UTC time when that header was read, so a local timestamp
# (e.g. a sighting's learned_at) can be compared with server time.
LOCAL_AT_SERVER_NOW_KEY = "_local_at_server_now"
SERVER_NOW_FORMAT = "%Y-%m-%d %H:%M:%S"
# Prefix for a building replay marker whose timestamp was untrusted when
# applied; the prefix keeps it from ever parsing as a revision.
UNTRUSTED_REVISION_PREFIX = "untrusted:"
_SERVER_TIMESTAMP_SHAPE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} UTC", re.ASCII
)


def _parse_server_timestamp(value, now: datetime | None = None) -> datetime | None:
    """Parse the bot's ``last_updated`` value, or return ``None`` if unusable.

    The bot writes ``"%Y-%m-%d %H:%M:%S UTC"``. Anything else, and any value
    further in the future than ``SERVER_TIMESTAMP_SKEW``, is rejected so a bad
    server clock can't be stored as a watermark that blocks later snapshots.
    """
    # strptime accepts unpadded fields ("2026-1-2 0:0:0 UTC"), which would
    # break the fixed-width ordering, so require the exact shape first.
    if not isinstance(value, str) or not _SERVER_TIMESTAMP_SHAPE.fullmatch(value):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return None
    if now is None:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
    if parsed > now + SERVER_TIMESTAMP_SKEW:
        return None
    return parsed


def _response_server_now(response) -> datetime | None:
    """The server's UTC time from an HTTP response's ``Date`` header, or None.

    Returned naive, like the parsed ``last_updated`` values it is compared
    with. A missing or unparseable header falls back to the local clock.
    A cache that reuses a stored response keeps its original ``Date`` and
    reports how long it held it in ``Age``; that age is added, so the result
    is the server's time when the response was received.
    """
    headers = getattr(response, "headers", None)
    raw = headers.get("Date") if headers is not None else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if parsed is None or parsed.tzinfo is None:
        return None
    age = headers.get("Age") if headers is not None else None
    if isinstance(age, str) and age.strip().isdigit():
        try:
            parsed += timedelta(seconds=int(age.strip()))
        except OverflowError:
            return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _snapshot_server_now(data, key: str = SERVER_NOW_KEY) -> datetime | None:
    """The server time recorded on a fetched snapshot, or None."""
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, SERVER_NOW_FORMAT)
    except ValueError:
        return None


def _snapshot_clock_offset(data) -> timedelta:
    """How far the server's clock is ahead of this machine's (zero if unknown)."""
    server_now = _snapshot_server_now(data)
    local_now = _snapshot_server_now(data, LOCAL_AT_SERVER_NOW_KEY)
    if server_now is None or local_now is None:
        return timedelta()
    return server_now - local_now


def _timestamp_advanced(latest_ts, baseline_ts, now: datetime | None = None) -> bool:
    """True only if ``latest_ts`` is present and strictly newer than baseline.

    A missing/blank ``latest_ts`` is never treated as fresh, and an
    equal-or-older timestamp (e.g. a stale cached generation) does not count as
    progress — only a genuinely newer value does. If there is no usable
    baseline (none stored, or an invalid/future value stored by an older
    build), any different timestamp counts, so a bad stored value can't
    suppress a corrected snapshot. A present but invalid ``latest_ts`` that
    differs from the baseline can't prove the data is unchanged, so it counts
    as advanced too; an identical value never does, so a triggered scrape
    keeps polling while the server still reports the pre-trigger value.
    """
    if not latest_ts or latest_ts == baseline_ts:
        return False
    latest = _parse_server_timestamp(latest_ts, now)
    baseline = _parse_server_timestamp(baseline_ts, now)
    if latest is None or baseline is None:
        return True
    return latest > baseline


def _fetch_location_update_v2(
    timeout: int,
    log_prefix: str,
    poll_max_seconds: float,
    known_timestamp: str | None = None,
) -> dict | None | Literal[False]:
    """Tokenless refresh flow: trigger via /refresh, then poll for fresh data.

    Asks the API to refresh (cooldown-gated, no token round-trip). If the API
    reports it actually triggered a scrape, poll locations.json until its
    ``last_updated`` field advances past the pre-trigger value, so we return
    genuinely fresh data instead of guessing with a fixed sleep.
    If response timestamps cannot establish an advance, keep polling until
    the deadline and return the latest available snapshot.

    If the API reports it is cooling down, the bot scraped recently but not
    necessarily since our last write. We compare the server's ``last_updated``
    against ``known_timestamp`` (what we last stored locally): only pull the
    JSON down when the server copy is strictly newer, so a cooldown response
    for data we already hold does not rewrite the DB (and its last_scraped)
    with unchanged rows. An older usable revision is reported as refused.

    Any other status is treated as a failure rather than silently accepting
    whatever is on disk (which would rewrite last_scraped and make stale data
    look current).

    ``poll_max_seconds`` bounds how long we wait for a triggered scrape to land;
    callers on the UI thread pass a small budget to stay responsive.

    Returns the parsed locations JSON, or ``None`` when a cooldown response
    has no update, or ``False`` if its revision is older.
    """
    logging.info("%sRequesting map refresh...", log_prefix)
    resp = requests.post(UPDATE_REFRESH_URL, timeout=timeout)
    resp.raise_for_status()
    info = resp.json()
    server_now = _response_server_now(resp)

    baseline = info.get("last_updated")
    status = info.get("status")

    if status == "cooldown":
        # Bot scraped within the cooldown window. Only pull it down if the
        # server's copy is genuinely newer than what we already stored;
        # otherwise the local DB is already current and a re-write would just
        # churn last_scraped with identical data.
        if _timestamp_advanced(baseline, known_timestamp, server_now):
            logging.info(
                "%sCooldown, but server data is newer (%s > %s); fetching current "
                "locations",
                log_prefix,
                baseline,
                known_timestamp,
            )
            return _fetch_locations_json(timeout)
        if baseline and known_timestamp and baseline != known_timestamp:
            # Both timestamps parsed above: an unusable differing value would
            # have triggered a fetch. The server is strictly behind our copy.
            logging.warning(
                "%sOlder cooldown revision (%s < %s)",
                log_prefix,
                baseline,
                known_timestamp,
            )
            return False
        logging.info(
            "%sCooldown and local data already current (server=%s, local=%s); skipping "
            "fetch",
            log_prefix,
            baseline,
            known_timestamp,
        )
        return None

    if status != "triggered":
        # Unknown / error status: do not accept it as fresh data.
        raise ValueError(f"Unexpected /refresh status: {status!r}")

    logging.info(
        "%sScrape triggered; polling up to %ss for fresh data",
        log_prefix,
        poll_max_seconds,
    )
    deadline = time.monotonic() + poll_max_seconds

    baseline_revision = (
        _parse_server_timestamp(baseline, server_now)
        if server_now is not None
        else None
    )

    def landed(snapshot) -> bool:
        """Check whether the snapshot includes the expected update."""
        snapshot_now = _snapshot_server_now(snapshot)
        if snapshot_now is None:
            return False
        # Without a POST Date, use the GET's server time as a fallback.
        # A slow PC clock must not turn a known baseline into a missing one.
        previous = (
            baseline_revision
            if server_now is not None
            else _parse_server_timestamp(baseline, snapshot_now)
        )
        candidate = _parse_server_timestamp(snapshot.get("last_updated"), snapshot_now)
        return previous is not None and candidate is not None and candidate > previous

    latest = _fetch_locations_json(timeout)
    while not landed(latest) and time.monotonic() < deadline:
        time.sleep(REFRESH_POLL_INTERVAL_SECONDS)
        latest = _fetch_locations_json(timeout)

    if not landed(latest):
        logging.warning(
            "%sTimed out waiting for fresh data; using latest available", log_prefix
        )
    return latest


def _fetch_location_update_legacy(
    sleep_seconds: float, timeout: int, log_prefix: str
) -> dict:
    """Legacy token -> trigger -> blind-sleep -> fetch flow.

    Retained as a fallback for older API servers that do not expose /refresh.
    """
    logging.info("%sRequesting secure token...", log_prefix)
    token_response = requests.get(UPDATE_TOKEN_URL, timeout=timeout)
    token_response.raise_for_status()
    token = token_response.text.strip()
    if not token:
        raise ValueError("Empty token received from server")
    logging.info("%sToken received", log_prefix)

    trigger_url = f"{UPDATE_TRIGGER_URL}?token={token}"
    trigger_response = requests.get(trigger_url, timeout=timeout)
    trigger_response.raise_for_status()
    logging.info(
        "%sBot scrape triggered; waiting %ss for data", log_prefix, sleep_seconds
    )

    # Synchronous delay so the bot has time to finish scraping. The caller's
    # thread context decides whether this blocks the UI (see update_data).
    time.sleep(sleep_seconds)

    return _fetch_locations_json(timeout)


def fetch_location_update(
    sleep_seconds: float = 10,
    timeout: int = HTTP_REQUEST_TIMEOUT,
    log_prefix: str = "",
    poll_max_seconds: float = REFRESH_POLL_MAX_SECONDS,
    known_timestamp: str | None = None,
) -> dict | None | Literal[False]:
    """Refresh locations.json from the bot and return it parsed.

    Prefers the tokenless /refresh endpoint (:func:`_fetch_location_update_v2`),
    which polls for the scrape to actually land rather than blind-sleeping. If
    the server does not expose /refresh yet (older deployments respond 404/405),
    transparently falls back to the legacy token flow. Shared by the startup
    worker and the manual "Update Data" action so the two paths cannot drift.

    Args:
        sleep_seconds: blind wait used only by the legacy fallback path.
        timeout: per-request timeout in seconds.
        log_prefix: prefix for log lines (e.g. "[Startup] ").
        poll_max_seconds: max time to poll for a triggered scrape to land.
            Callers on the UI thread (manual "Update Data") pass a small value
            so the window does not freeze on a slow scrape; the startup worker
            runs off-thread and can use the full default budget.
        known_timestamp: the server ``last_updated`` value already stored
            locally. On a /refresh "cooldown" response the JSON is pulled down
            only when the server's timestamp is strictly newer than this, so
            unchanged data does not needlessly rewrite the DB.

    Returns:
        The parsed locations JSON as a dict, or ``None`` when a cooldown
        response has no update. An older cooldown revision returns ``False``.
        The legacy fallback path always returns a dict.

    Raises:
        requests.RequestException: on any network/HTTP error.
        ValueError: if the token is empty, the JSON body is invalid, or the
            server returns an unrecognized /refresh status.
    """
    try:
        return _fetch_location_update_v2(
            timeout, log_prefix, poll_max_seconds, known_timestamp
        )
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status not in (404, 405):
            raise
        logging.info(
            "%s/refresh unavailable (%s); using legacy token flow", log_prefix, status
        )

    return _fetch_location_update_legacy(sleep_seconds, timeout, log_prefix)


class StartupUpdateWorker(QObject):
    """Fetches fresh location data on startup, off the UI thread.

    Runs :func:`fetch_location_update` inside a ``QThread`` and reports progress
    through the ``started``/``finished`` signals, so the blocking network calls
    and inter-request delay never freeze the main window.
    """

    started = Signal()
    finished = Signal(bool, str)  # (ok, message)

    REQUEST_TIMEOUT = 10  # seconds

    def __init__(self, app_ref):
        super().__init__()
        self.app = app_ref  # reference to RBCCommunityMap

    @pyqtSlot()
    def run(self) -> None:
        """Fetch location data and write it to the DB, emitting result signals."""
        self.started.emit()
        thread = QThread.currentThread()

        try:
            data = fetch_location_update(
                timeout=self.REQUEST_TIMEOUT,
                log_prefix="[Startup] ",
                known_timestamp=self.app.get_locations_last_updated(),
            )

            if thread.isInterruptionRequested():
                self.finished.emit(False, "Startup update canceled")
                return
            ok = True
            if data is None:
                logging.info("[Startup] Local data already current; no update needed")
                msg = "Data already up to date"
            elif data is False or not self.app.update_database_with_json(data):
                ok = False
                msg = (
                    "Location update incomplete: kept newer saved locations. Retry "
                    "after a newer scrape."
                )
                logging.warning("[Startup] %s", msg)
            else:
                logging.info("[Startup] Database updated with fresh bot data")
                msg = "Initial data update completed"

            # Pull crowdsourced non-mover buildings regardless of the locations
            # cooldown (independent data set). Network + DB only here; the UI
            # redraw happens in _on_startup_update_finished on the main thread.
            if not thread.isInterruptionRequested():
                try:
                    self.app.fetch_and_merge_community_buildings(
                        timeout=self.REQUEST_TIMEOUT
                    )
                except Exception as exc:
                    logging.warning(
                        "[Startup] Community buildings merge failed: %s", exc
                    )

            self.finished.emit(ok, msg)

        except requests.RequestException as exc:
            logging.warning(
                "[Startup] Network error during startup update: %s",
                exc,
            )
            self.finished.emit(False, "Startup update failed (network error)")

        except Exception as exc:
            logging.warning(
                "[Startup] Startup update failed: %s",
                exc,
            )
            self.finished.emit(False, "Startup update failed")


# -----------------------
# RBC Community Map Main Class
# -----------------------


class RBCCommunityMap(QMainWindow):
    """
    Main application class for the RBC Community Map.
    """

    # These members are populated by the staged startup helpers.
    columns: dict[str, int]
    rows: dict[str, int]
    banks_coordinates: dict[str, tuple[str, str]]
    taverns_coordinates: dict[str, tuple[int | None, int | None]]
    transits_coordinates: dict[str, tuple[int | None, int | None]]
    shops_coordinates: dict[str, tuple[int | None, int | None]]
    guilds_coordinates: dict[str, tuple[int | None, int | None]]
    places_of_interest_coordinates: dict[str, tuple[int | None, int | None]]
    user_buildings_coordinates: dict[str, tuple[int | None, int | None]]
    keybind_config: int
    current_css_profile: str
    characters: list[dict]
    character_square: tuple[int, int]
    zoom_level: int
    column_start: int
    row_start: int
    zoom_level_changed: bool
    _close_after_startup_update: bool
    _update_data_reload_attempted: bool
    _reporting_terms_outdated: bool
    _manual_route_key: tuple[int | None, tuple[int, int] | None] | None

    website_frame: QWebEngineView
    cookie_store: QWebEngineCookieStore
    web_channel: QWebChannel
    browser_controls_layout: QHBoxLayout
    compass_button: QPushButton
    ap_direction_label: QLabel
    left_frame: QFrame
    minimap_frame: QFrame
    minimap_label: QLabel
    bank_label: QLabel
    transit_label: QLabel
    tavern_label: QLabel
    destination_label: QLabel
    transit_destination_label: QLabel
    combo_columns: QComboBox
    combo_rows: QComboBox
    main_splitter: QSplitter
    _navigation_resize_timer: QTimer
    _movement_shortcuts: list[PySide6.QtGui.QShortcut]
    reporting_action: PySide6.QtGui.QAction
    keybind_wasd_action: PySide6.QtGui.QAction
    keybind_arrow_action: PySide6.QtGui.QAction
    keybind_off_action: PySide6.QtGui.QAction
    log_level_actions: dict[int, PySide6.QtGui.QAction]
    shopping_list_tool: "ShoppingListTool"
    database_viewer: "DatabaseViewer"
    log_viewer: "LogViewer"
    compass_overlay: "CompassOverlay"

    color_mappings: dict[str, PySide6.QtGui.QColor]
    minimap_background_color: PySide6.QtGui.QColor
    minimap_text_colors: dict[str, PySide6.QtGui.QColor]
    minimap_border_colors: dict[str, PySide6.QtGui.QColor]
    minimap_route_colors: dict[str, PySide6.QtGui.QColor]
    minimap_texture_pixmaps: dict[str, PySide6.QtGui.QPixmap]
    minimap_texture_urls: dict[str, str | None]
    minimap_css_overrides: dict

    # (saved, wanted_enabled), emitted by the credit-save thread (see
    # _start_report_credit_save) and handled on the Qt thread.
    report_credit_saved = Signal(bool, bool, int)  # saved, wanted on, save number

    def __init__(self, splash=None):
        super().__init__()

        # -----------------------
        # Core State
        # -----------------------

        self.splash = splash
        self.is_updating_minimap = False
        self.login_needed = True
        self.pending_login = False
        self._pending_login_character = None
        self._login_retry_count = 0
        self._login_request_id = 0
        self.auto_login_enabled = True
        self.webview_loaded = False

        # Compass / routing state
        self.selected_route_label = None
        self.selected_route_description = None
        self.selected_route_path = None
        self.manual_route_selection = False

        # Character / navigation state
        self.character_x = None
        self.character_y = None
        self.selected_character = None
        self.destination = None
        # Webview loadFinished can fire before the first character selection.
        self.pending_character_id_for_map = None
        self._pending_cookie_character = None
        self._pending_cookie_request_id = None

        # Self-learning building cache
        self._seen_buildings: set[tuple[str, str, str]] = set()
        # True while a map reload after a move-time clear or a sync is still owed.
        self._move_expiry_refresh_owed = False
        # Bumped by each sync around its commit; a reload that overlapped one
        # may have read the old rows, so it leaves the reload owed.
        self._map_data_generation = 0

        # Crowdsourced reporting prefs (populated by _init_reporting_prefs()).
        self.location_reporting_enabled = True
        self.client_id = None
        # (enabled, name), always replaced as one tuple so the report thread
        # never sees the flag from one save and the name from another.
        self.report_credit_choice: tuple[bool, str] = (False, "")
        # Held by a report send from its credit check through its POST, and by
        # a credit save while it replaces the choice: once a save returns, no
        # later POST carries the old choice (CWE-367).
        self._report_send_lock = threading.Lock()
        # Serializes credit saves, which run off the Qt thread.
        self._credit_save_lock = threading.Lock()
        self._credit_db_lock = threading.Lock()  # short: only the settings row write
        self._credit_save_thread = None
        self._credit_save_seq = 0  # last credit save the user asked for
        self._credit_applied_seq = 0  # last credit save that finished
        self._credit_commit = (
            0,
            False,
        )  # last committed worker sequence and enabled flag
        self._credit_failed_activation_seq = 0
        self._credit_pending_choice = (False, "")  # what that last Save asked for
        # Guards the save sequence together with the opt-out marker, so an
        # older save can't remove a marker a newer opt-out just wrote.
        self._credit_marker_lock = threading.Lock()
        # True from an opt-out Save until a later opt-in is saved: live reports
        # stay uncredited even if that opt-out's own save was skipped or failed.
        self._credit_opt_out_held = False
        self._reporting_pref_was_unset = False

        # -----------------------
        # Initialization Pipeline
        # -----------------------

        self._init_data()
        self._init_window_properties()
        self._init_web_profile()
        self._init_ui_state()
        self._init_characters()
        self._init_reporting_prefs()
        self._init_ui_components()
        self._finalize_setup()

        # Clear anything that moved while the app was closed and arm the timer
        # for the next move, then fetch fresh locations in the background.
        self.expire_moved_locations_now()
        self._start_startup_update()

    # -----------------------
    # Initialization Steps
    # -----------------------

    @splash_message(lambda self: self.splash, "Configuring window")
    def _init_window_properties(self) -> None:
        try:
            icon_path = IMAGES_DIR / "favicon.ico"
            self.setWindowIcon(PySide6.QtGui.QIcon(str(icon_path)))
            self.setWindowTitle("RBC Community Map")
            # Explicitly request standard window-manager controls.  Some
            # Linux desktop/VM configurations omit maximize/restore unless
            # these hints are present on the top-level window.
            self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
            self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
            self.setWindowFlag(Qt.WindowType.WindowSystemMenuHint, True)
            if IS_ANDROID:
                self.setMinimumSize(0, 0)
            else:
                self.setMinimumSize(900, 600)
            self.setGeometry(100, 100, 1200, 800)
            self.load_theme_settings()
            self.apply_theme()
        except Exception as exc:
            logging.error("Failed to set window properties: %s", exc)
            self.setWindowTitle("RBC Community Map (Fallback)")

    @splash_message(lambda self: self.splash, "Initializing web profile")
    def _init_web_profile(self) -> None:
        try:
            SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
            remove_persistent_browser_cookies()
            self.web_profile = QWebEngineProfile.defaultProfile()
            # QtWebEngine must not persist cookies; credentials are restored
            # explicitly from the OS credential store by setup_cookie_handling.
            self.web_profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
            )
            self.web_profile.setPersistentStoragePath(str(SESSIONS_DIR))
            self.setup_cookie_handling()
        except OSError as exc:
            logging.error(
                "Failed to set up cookie storage at %s: %s",
                SESSIONS_DIR,
                exc,
            )
            # Continue with in-memory cookies

    @splash_message(lambda self: self.splash, "Loading local data")
    def _init_data(self) -> None:
        try:
            (
                self.columns,
                self.rows,
                self.banks_coordinates,
                self.taverns_coordinates,
                self.transits_coordinates,
                self.user_buildings_coordinates,
                self.color_mappings,
                self.shops_coordinates,
                self.guilds_coordinates,
                self.places_of_interest_coordinates,
                self.keybind_config,
                self.current_css_profile,
                self.selected_character,
                self.destination,
            ) = load_data()
        except sqlite3.Error as exc:
            logging.critical("Failed to load initial data: %s", exc)

            self.columns = {}
            self.rows = {}
            self.banks_coordinates = {}
            self.taverns_coordinates = {}
            self.transits_coordinates = {}
            self.user_buildings_coordinates = {}
            self.shops_coordinates = {}
            self.guilds_coordinates = {}
            self.places_of_interest_coordinates = {}
            self.color_mappings = {"default": PySide6.QtGui.QColor("#000000")}
            self.keybind_config = 1
            self.current_css_profile = "Default"
            self.selected_character = None
            self.destination = None

    @splash_message(lambda self: self.splash, "Preparing UI state")
    def _init_ui_state(self) -> None:
        self.zoom_level = 3
        self.load_zoom_level_from_database()
        self.minimap_size = 280
        self.column_start = 0
        self.row_start = 0
        self.destination = None

        self.map_icons = {
            "bank": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "bank.png")),
            "tavern": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "tavern.png")),
            "transit": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "transit.png")),
            "user_building": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "lair.png")),
            "guild": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "guild.png")),
            "shop": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "shop.png")),
            "graveyard": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "graveyard.png")),
            "arena": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "arena.png")),
            "alchemy": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "alchemy.png")),
            "placesofinterest": PySide6.QtGui.QPixmap(
                str(IMAGES_DIR / "place_of_interest.png")
            ),
            "hall_binding": PySide6.QtGui.QPixmap(str(IMAGES_DIR / "hall_binding.png")),
            "hall_severance": PySide6.QtGui.QPixmap(
                str(IMAGES_DIR / "hall_severance.png")
            ),
        }

    @splash_message(lambda self: self.splash, "Loading characters")
    def _init_characters(self) -> None:
        self.characters = []
        self.character_list = QListWidget()
        self.selected_character = None

        self.load_characters()
        if not self.characters and not IS_ANDROID:
            self.firstrun_character_creation()

    @splash_message(lambda self: self.splash, "Loading preferences")
    def _init_reporting_prefs(self) -> None:
        """Load the crowdsourced-reporting opt-in and anonymous client id.

        Runs before the UI is built so the Settings-menu toggle can reflect the
        stored choice. If the preference has never been set (true first run, or
        upgrade from a version without it), ``_reporting_pref_was_unset`` is
        flagged so :meth:`_finalize_setup` can ask the user once.
        """
        self.load_location_reporting_setting()
        self.client_id = self._get_or_create_client_id()
        self.report_credit_choice = self._load_report_credit()

    @splash_message(lambda self: self.splash, "Building interface")
    def _init_ui_components(self) -> None:
        self.setup_ui_components()
        self.setup_console_logging()

    @splash_message(lambda self: self.splash, "Finalizing startup")
    def _finalize_setup(self) -> None:
        if IS_ANDROID:
            # Show from the Qt event loop, not a direct Python call. On older
            # Android versions the first paint waits for the Java UI thread to
            # create the EGL surface, while the Java UI thread can be inside a
            # QtWebView JavaScript result callback that needs the GIL. A direct
            # call holds the GIL and deadlocks the app (ANR). A queued slot call
            # runs with the GIL free.
            QMetaObject.invokeMethod(
                self, "showMaximized", Qt.ConnectionType.QueuedConnection
            )
        else:
            self.show()

        if (
            IS_ANDROID
            and not self.characters
            and not getattr(self, "_android_first_run_prompted", False)
        ):
            self._android_first_run_prompted = True
            QTimer.singleShot(300, self._android_first_run_flow)

        # First-run (or first upgrade) opt-in for sharing discovered locations.
        # Deferred until the window is shown so the dialog has a visible parent.
        # On Android with no characters, ask for a character first.
        if self._reporting_pref_was_unset and not (
            IS_ANDROID and not self.characters
        ):
            QTimer.singleShot(0, self.prompt_first_run_reporting_choice)

        if self.selected_character and self.destination:
            self.update_minimap()

        self.load_last_active_character()
        self.setup_keybindings()

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if hasattr(self, "website_frame"):
            self.website_frame.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        css = self.load_current_css()
        self.apply_custom_css(css)

    def _android_first_run_flow(self) -> None:
        """Android: ask for the first character, then the sharing choice."""
        if not self.characters:
            self.firstrun_character_creation()
        if getattr(self, "_reporting_pref_was_unset", False):
            QTimer.singleShot(0, self.prompt_first_run_reporting_choice)

    def _start_startup_update(self) -> None:
        """
        Start the background startup data update worker.
        """
        try:
            self._close_after_startup_update = False
            self.startup_worker = StartupUpdateWorker(self)
            self.startup_thread = QThread(self)

            self.startup_worker.moveToThread(self.startup_thread)
            self.startup_thread.started.connect(self.startup_worker.run)
            self.startup_worker.finished.connect(self._on_startup_update_finished)

            self.startup_worker.finished.connect(self.startup_thread.quit)
            self.startup_worker.finished.connect(self.startup_worker.deleteLater)
            self.startup_thread.finished.connect(self._on_startup_thread_finished)
            self.startup_thread.finished.connect(self.startup_thread.deleteLater)

            self.startup_thread.start()
            logging.debug("Startup update worker launched")

        except Exception as e:
            logging.error(f"Failed to start startup update worker: {e}")

    def closeEvent(self, event) -> None:
        """Defer closing while the startup worker is still running."""
        # The last window must stay open until its worker has finished. Leaving
        # the Qt event loop sooner can destroy a running child QThread.
        thread = getattr(self, "startup_thread", None)
        if thread is not None and thread.isRunning():
            event.ignore()
            if not self._close_after_startup_update:
                self._close_after_startup_update = True
                thread.requestInterruption()
                self._set_status("Closing after the startup update stops…")
            return
        super().closeEvent(event)

    @pyqtSlot()
    def _on_startup_thread_finished(self) -> None:
        self.startup_thread = None
        self.startup_worker = None
        if self._close_after_startup_update:
            self.close()

    def resizeEvent(self, event) -> None:
        """Keep the navigation panel usable as the window is resized."""
        super().resizeEvent(event)
        if IS_ANDROID:
            self._apply_android_layout_mode()
            if getattr(self, "_mobile_docked", False):
                # Keep the pinned panel at its planned width after a resize;
                # the first layout pass can see a smaller window size.
                total = max(1, self.mobile_splitter.width() or self.width())
                panel = max(200, min(320, int(total * 0.20)))
                self.mobile_map_scroll.setMinimumWidth(panel)
                sizes = self.mobile_splitter.sizes()
                if abs(sizes[0] - panel) > 4:
                    self.mobile_splitter.setSizes(
                        [panel, max(200, total - panel)]
                    )
        self._update_navigation_sizes()

    @staticmethod
    def _screen_is_large(screen) -> bool:
        """True when a screen's short side is at least 600 logical px."""
        if screen is None:
            return False
        try:
            geometry = screen.availableGeometry()
        except Exception:
            return False
        return min(geometry.width(), geometry.height()) >= 600

    def _android_large_screen(self) -> bool:
        """True on an Android tablet or an external monitor (DeX)."""
        if not IS_ANDROID:
            return False
        screen = None
        try:
            handle = self.windowHandle()
            if handle is not None:
                screen = handle.screen()
            if screen is None:
                screen = self.screen()
        except Exception:
            screen = None
        if screen is not None:
            return self._screen_is_large(screen)
        return min(self.width(), self.height()) >= 600

    def _update_android_large_screen_actions(self) -> None:
        """Show the touch pad and pin options only on large screens."""
        if not IS_ANDROID:
            return
        large = self._android_large_screen()
        for attr in ("pin_map_action", "touch_pad_action"):
            action = getattr(self, attr, None)
            if action is not None:
                action.setVisible(large)

        changed = large != getattr(self, "_android_large_screen_state", None)
        self._android_large_screen_state = large
        if changed:
            QTimer.singleShot(0, self.update_web_nav_lines)

    def _android_dock_ok(self) -> bool:
        """True for an Android tablet or DeX monitor in landscape."""
        if not IS_ANDROID:
            return False
        width, height = self.width(), self.height()
        # Only large screens can pin the map: tablets and DeX monitors.
        if not self._android_large_screen():
            return False
        if not getattr(self, "pin_map_landscape", True):
            return False
        return width > height

    def _apply_map_panel_compact(self, compact: bool) -> None:
        """Tablet landscape: use desktop-like compact map panel controls."""
        if not IS_ANDROID:
            return
        go_button = getattr(self, "_map_go_button", None)
        if go_button is not None:
            go_button.setFixedSize(44, 24) if compact else go_button.setFixedSize(64, 56)
            button_font = go_button.font()
            button_font.setPointSize(8 if compact else 12)
            go_button.setFont(button_font)
        for button in getattr(self, "_map_action_buttons", []):
            button.setFixedHeight(24 if compact else 56)
            button_font = button.font()
            button_font.setPointSize(8 if compact else 12)
            button.setFont(button_font)
        set_destination = getattr(self, "_map_set_destination_button", None)
        if set_destination is not None:
            set_destination.setText("Set Dest." if compact else "Set Destination")
        for button in getattr(self, "_map_character_buttons", []):
            if compact:
                button.setMinimumHeight(24)
                button.setMaximumHeight(24)
            else:
                button.setMinimumHeight(56)
                button.setMaximumHeight(16777215)
            button_font = button.font()
            button_font.setPointSize(8 if compact else 12)
            button.setFont(button_font)
        style_template = getattr(self, "_map_label_style", "")
        if style_template:
            style = style_template
            if compact:
                style = style.replace("padding: 5px;", "padding: 1px;").replace(
                    "font-size: 12px;", "font-size: 10px;"
                )
            for label, color in getattr(self, "_map_info_labels", []):
                label.setStyleSheet(style.format(color=color))
                label.setMinimumHeight(14 if compact else 32)
        info_layout = getattr(self, "_map_info_layout", None)
        if info_layout is not None:
            info_layout.setSpacing(2 if compact else 5)
        left_layout = getattr(self, "_left_layout", None)
        if left_layout is not None:
            if compact:
                left_layout.setContentsMargins(3, 3, 3, 3)
                left_layout.setSpacing(2)
            else:
                left_layout.setContentsMargins(5, 5, 5, 5)
                left_layout.setSpacing(4)
        dropdown = getattr(self, "_map_dropdown_label", None)
        if dropdown is not None:
            dropdown.setStyleSheet(
                "font-size: 9px; padding: 0px;"
                if compact
                else "font-size: 12px; padding: 5px;"
            )
        if hasattr(self, "character_list"):
            self.character_list.setMinimumHeight(24 if compact else 0)
            # Show about three rows on Android so finger taps and swipes work.
            self.character_list.setMaximumHeight(104 if compact else 16777215)
            # The compact list scrolls inside, so keep its scroll bar visible.
            if compact:
                self.character_list.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOn
                )
                self.character_list.setStyleSheet(
                    "QScrollBar:vertical { width: 12px; background: #3a3a3a;"
                    " margin: 0px; }"
                    "QScrollBar::handle:vertical { background: #c8c8c8;"
                    " min-height: 14px; border-radius: 3px; }"
                    "QScrollBar::add-line:vertical,"
                    " QScrollBar::sub-line:vertical { height: 0px; }"
                    "QScrollBar::add-page:vertical,"
                    " QScrollBar::sub-page:vertical { background: #3a3a3a; }"
                )
            else:
                self.character_list.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded
                )
                self.character_list.setStyleSheet("")
        if hasattr(self, "character_list"):
            # Let a finger drag the list itself in the narrow docked panel.
            try:
                if compact:
                    QScroller.grabGesture(
                        self.character_list.viewport(),
                        QScroller.ScrollerGestureType.TouchGesture,
                    )
                else:
                    QScroller.ungrabGesture(self.character_list.viewport())
            except Exception as exc:
                logging.debug("Character list scroller setup skipped: %s", exc)
        for combo, short_text, long_text in (
            (getattr(self, "combo_columns", None), "Column", "Select Column"),
            (getattr(self, "combo_rows", None), "Row", "Select Row"),
        ):
            if combo is None:
                continue
            # The narrow docked panel needs shorter combo boxes to fit across.
            combo.setMinimumContentsLength(3 if compact else 6)
            if combo.itemText(0) in (short_text, long_text):
                combo.setItemText(0, short_text if compact else long_text)

    def _apply_android_layout_mode(self, force: bool = False) -> None:
        """Dock the map on the left on tablet landscape; single page otherwise."""
        if not IS_ANDROID or not hasattr(self, "mobile_splitter"):
            return
        self._update_android_large_screen_actions()
        docked = self._android_dock_ok()
        if (
            not force
            and getattr(self, "_mobile_layout_ready", False)
            and docked == getattr(self, "_mobile_docked", False)
        ):
            return
        self._mobile_layout_ready = True
        self._mobile_docked = docked
        webview_container = self.mobile_webview_container
        map_scroll = self.mobile_map_scroll
        game_bar = getattr(self, "mobile_game_bar", None)
        if docked:
            # Tablet landscape: map panel pinned left, game page on the right.
            # The panel is narrow (about 20% of the screen) and its controls use
            # compact heights so the whole panel fits without scrolling.
            self._mobile_map_visible = True
            self._reset_mobile_map_width()
            self._mobile_compact_map = True
            self._apply_map_panel_compact(True)
            webview_container.setVisible(True)
            map_scroll.setVisible(True)
            if hasattr(self, "mobile_map_button"):
                self.mobile_map_button.setVisible(False)
            if game_bar is not None:
                game_bar.setVisible(False)
            total = max(1, self.mobile_splitter.width() or self.width())
            panel = max(200, min(320, int(total * 0.20)))
            self.mobile_map_scroll.setMinimumWidth(panel)
            self.mobile_splitter.setSizes([panel, max(200, total - panel)])
            map_scroll.verticalScrollBar().setValue(0)
            QTimer.singleShot(0, self._update_navigation_sizes)
            QTimer.singleShot(150, self._update_navigation_sizes)
            self.update_minimap()
        else:
            # Portrait or phone: one page at a time, start on the game page.
            if hasattr(self, "mobile_map_scroll"):
                self.mobile_map_scroll.setMinimumWidth(0)
            self._mobile_map_visible = False
            self._mobile_compact_map = False
            self._reset_mobile_map_width()
            self._apply_map_panel_compact(False)
            map_scroll.setVisible(False)
            webview_container.setVisible(True)
            if hasattr(self, "mobile_map_button"):
                self.mobile_map_button.setVisible(True)
                self.mobile_map_button.setText("GPS")
            if game_bar is not None:
                game_bar.setVisible(True)
            QTimer.singleShot(0, self._update_navigation_sizes)
            QTimer.singleShot(120, self._update_navigation_sizes)

    def _update_navigation_sizes(self) -> None:
        """Scale the minimap to the available navigation-panel space."""
        if not hasattr(self, "left_frame") or not hasattr(self, "minimap_label"):
            return

        panel_width = max(0, self.left_frame.width() - 16)
        panel_height = max(0, self.left_frame.height())
        if IS_ANDROID:
            # Phones: the minimap fills the screen width (the map panel scrolls
            # vertically, so it does not need to leave room for the controls).
            # Use the scroll viewport width, not left_frame.width(): a wide
            # child must never make the map wider than the screen.
            if hasattr(self, "mobile_map_scroll"):
                panel_width = max(0, self.mobile_map_scroll.viewport().width() - 16)
            compact_map = getattr(self, "_mobile_compact_map", False)
            if compact_map and hasattr(self, "mobile_map_scroll"):
                # Tablet landscape (pinned or full-screen map page): every
                # section matches the narrow column width and the whole panel
                # fits on screen without scrolling, so the map fills the
                # column width like the other controls.
                if not getattr(self, "_mobile_docked", False):
                    # Unpinned full-screen map page: center a narrow column.
                    viewport = self.mobile_map_scroll.viewport()
                    column = max(200, min(320, int(self.width() * 0.20)))
                    column = min(column, max(160, viewport.width()))
                    self.mobile_map_scroll.setWidgetResizable(False)
                    self.mobile_map_scroll.setAlignment(
                        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                    )
                    self.left_frame.setFixedSize(column, max(200, viewport.height()))
                    panel_width = max(0, column - 16)
                target_size = max(120, panel_width)
            else:
                target_size = max(160, panel_width)
        else:
            # Keep the square minimap readable while leaving room for the controls
            # below it. The panel itself follows the window height automatically.
            target_size = min(280, panel_width, max(160, panel_height // 3))
            target_size = max(160, target_size)
        if target_size == self.minimap_size:
            return

        self.minimap_size = target_size
        self.minimap_frame.setFixedSize(target_size, target_size)
        self.minimap_label.setFixedSize(target_size, target_size)
        self.update_minimap()

    def _schedule_navigation_resize(self) -> None:
        """Debounce minimap redraws while the navigation splitter is dragged."""
        if hasattr(self, "_navigation_resize_timer"):
            self._navigation_resize_timer.start(75)

    def expire_moved_locations_now(self) -> None:
        """Clear locations past their move time, then time the next expiry."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                # Take the write lock before reading the clock: if a sync holds
                # the database across a move time, the check must use the time
                # after the wait, not before it.
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                now = utc_now_text()
                cleared = expire_moved_locations(conn, now)
                conn.commit()
                upcoming = next_move_time(conn, now)
        except sqlite3.Error as e:
            # e.g. the database stayed locked. The clear may already have been
            # committed, so the map reload is owed too; try again shortly
            # rather than leaving the single-shot timer unarmed.
            logging.warning(f"Move-time expiry skipped; retrying shortly: {e}")
            self._move_expiry_refresh_owed = True
            self._schedule_move_expiry(None, retry=True)
            return
        if cleared:
            logging.info("Shops/guilds moved; cleared their old locations")
        # Reload the map after a clear, or if an earlier reload failed, so the
        # in-memory map (used by Power Reference) never keeps cleared spots.
        # The reload stays owed until one actually succeeds.
        if cleared or getattr(self, "_move_expiry_refresh_owed", False):
            if not self._reload_owed_map():
                logging.warning(
                    "Map still shows cleared locations; retrying the reload shortly"
                )
        self._schedule_move_expiry(
            upcoming, retry=getattr(self, "_move_expiry_refresh_owed", False)
        )

    def _owe_map_reload(self) -> None:
        """Keep a failed reload after a committed discovery owed, and retry it.

        A later sighting of the same square only updates ``learned_at``, so it
        would not reload again; the debt is settled by the expiry pass instead,
        which reloads while ``_move_expiry_refresh_owed`` is set.
        """
        logging.warning("Map reload after a discovery failed; retrying shortly")
        with MAP_DATA_LOCK:
            self._move_expiry_refresh_owed = True
        # A running expiry timer fires within MOVE_EXPIRY_RECHECK_MS anyway and
        # its pass settles the debt; restarting it would push back a sooner move.
        timer = getattr(self, "_move_expiry_timer", None)
        if timer is not None and timer.isActive():
            return
        self._schedule_move_expiry(None, retry=True)

    def _reload_owed_map(self) -> bool:
        """Reload the in-memory map; settle the owed reload only if it is current.

        A sync on the startup worker may commit while this reads. It bumps
        ``_map_data_generation`` before and after its commit, so a reload that
        overlapped it (and may hold the old rows) leaves the reload owed for the
        next pass. Returns whether the reload itself succeeded.
        """
        generation = getattr(self, "_map_data_generation", 0)
        try:
            reloaded = self.refresh_map_data_from_db() is not False
        except Exception as e:
            logging.warning(f"Map reload failed: {e}")
            reloaded = False
        # Compare and settle in one step, so a sync that commits and re-marks the
        # reload in between can't have its newer debt erased.
        with MAP_DATA_LOCK:
            self._move_expiry_refresh_owed = not (
                    reloaded and getattr(self, "_map_data_generation", 0) == generation
            )
        return reloaded

    def _schedule_move_expiry(self, upcoming: str | None, retry: bool = False) -> None:
        """Fire expire_moved_locations_now just after the next move time.

        ``retry`` re-checks after MOVE_EXPIRY_RECHECK_MS even without a known
        move time, after a database error or a failed map reload.
        """
        timer = getattr(self, "_move_expiry_timer", None)
        if timer is None:
            timer = self._move_expiry_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self.expire_moved_locations_now)
        timer.stop()
        delay_ms = None
        if upcoming:
            try:
                move_at = datetime.strptime(upcoming, MOVE_TIME_FORMAT).replace(
                    tzinfo=timezone.utc
                )
                delay_ms = (
                    int((move_at - datetime.now(timezone.utc)).total_seconds() * 1000)
                    + 1000
                )
            except ValueError:
                logging.warning(
                    "Unreadable move time %r; expiry timer not set", upcoming
                )
        if delay_ms is None and not retry:
            return
        # Qt timers count awake time only (a sleeping laptop pauses them), so
        # re-check the wall clock at least every minute rather than waiting the
        # whole interval; each check re-arms the timer. A retry waits at most a
        # minute, or less if a move is due sooner.
        wait = (
            MOVE_EXPIRY_RECHECK_MS
            if delay_ms is None
            else min(delay_ms, MOVE_EXPIRY_RECHECK_MS)
        )
        timer.start(max(1000, wait))

    def _on_startup_update_finished(self, ok: bool, msg: str):
        if getattr(self, "_close_after_startup_update", False):
            return
        # Refresh any UI that depends on DB state (no heavy work here)
        try:
            if hasattr(self, "refresh_all_dropdowns"):
                self.refresh_all_dropdowns()
        except Exception as e:
            # A dropdown failure must not skip the map reload or the expiry re-arm.
            logging.warning(f"Post-startup dropdown refresh error: {e}")
        try:
            # Reload building/coordinate mappings so freshly written locations and
            # crowdsourced buildings appear without a restart (runs on UI thread).
            # Even a refused locations snapshot can accompany new community buildings.
            self._reload_owed_map()  # stays owed (and is retried) unless current
            # The sync may carry a new move time; re-arm the expiry timer.
            self.expire_moved_locations_now()
        except Exception as e:
            logging.warning(f"Post-startup refresh error: {e}")
        self._set_status(("✅ " if ok else "❌ ") + msg)

    def _set_status(self, text: str):
        if (
                hasattr(self, "statusBar")
                and callable(getattr(self, "statusBar"))
                and self.statusBar()
        ):
            self.statusBar().showMessage(text, 5000)
        elif hasattr(self, "infobar_label"):
            self.infobar_label.setText(text)
        else:
            print(text)

    @staticmethod
    def load_current_css() -> str:
        """Load CSS for the current profile from the database."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'css_profile'"
                )
                result = cursor.fetchone()
                profile = result[0] if result else "Default"
                return resolve_css_profile(conn, profile)
        except sqlite3.Error as e:
            logging.error(f"Failed to load CSS: {e}")
            return ""

    # -----------------------
    # Keybindings
    # -----------------------

    @staticmethod
    def load_keybind_config() -> int:
        """
        Load keybind configuration from the database.

        Returns:
            int: Keybind mode (0=Off, 1=WASD, 2=Arrows)
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'keybind_config'"
                )
                row = cursor.fetchone()
                return int(row[0]) if row else 1
        except sqlite3.Error as exc:
            logging.error("Failed to load keybind config: %s", exc)
            return 1

    @staticmethod
    def load_touch_pad_enabled() -> bool:
        """Load the Android on-screen movement pad setting (default on)."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                row = conn.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'android_touch_pad'"
                ).fetchone()
                if row is None:
                    return True
                return str(row[0]) != "0"
        except sqlite3.Error as exc:
            logging.error("Failed to load touch pad setting: %s", exc)
            return True

    def on_touch_pad_toggled(self, enabled: bool) -> None:
        """Android: turn the on-screen movement pad on or off and save it."""
        self.touch_pad_enabled = bool(enabled)
        try:
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO settings (setting_name, setting_value)
                    VALUES ('android_touch_pad', ?)
                    """,
                    ("1" if enabled else "0",),
                )
                conn.commit()
        except sqlite3.Error as exc:
            logging.error("Failed to save touch pad setting: %s", exc)
        logging.info("Android on-screen movement pad: %s", "on" if enabled else "off")
        self.update_web_nav_lines()
        # The menu popup may still hold focus when the action fires; repeat
        # the page update shortly after so the pad appears/disappears at once.
        QTimer.singleShot(150, self.update_web_nav_lines)
        QTimer.singleShot(600, self.update_web_nav_lines)

    @staticmethod
    def load_pin_map_enabled() -> bool:
        """Load the Android tablet pin-map-in-landscape setting (default on)."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                row = conn.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'android_pin_map_landscape'"
                ).fetchone()
                if row is None:
                    return True
                return str(row[0]) != "0"
        except sqlite3.Error as exc:
            logging.error("Failed to load pin map setting: %s", exc)
            return True

    def on_pin_map_toggled(self, enabled: bool) -> None:
        """Android: pin the map panel left in tablet landscape, or not."""
        self.pin_map_landscape = bool(enabled)
        try:
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO settings (setting_name, setting_value)
                    VALUES ('android_pin_map_landscape', ?)
                    """,
                    ("1" if enabled else "0",),
                )
                conn.commit()
        except sqlite3.Error as exc:
            logging.error("Failed to save pin map setting: %s", exc)
        logging.info(
            "Android pin map panel in landscape: %s", "on" if enabled else "off"
        )
        self._apply_android_layout_mode(force=True)
        QTimer.singleShot(150, self._update_navigation_sizes)
        QTimer.singleShot(600, self._update_navigation_sizes)

    def setup_keybindings(self) -> None:
        """Set up movement keybindings based on current keybind_config."""
        self.clear_existing_keybindings()

        if self.keybind_config == 0:
            logging.info("Keybindings disabled")
            return

        movement_configs = {
            1: {  # WASD
                Qt.Key.Key_W: 1,
                Qt.Key.Key_A: 3,
                Qt.Key.Key_S: 7,
                Qt.Key.Key_D: 5,
            },
            2: {  # Arrows
                Qt.Key.Key_Up: 1,
                Qt.Key.Key_Left: 3,
                Qt.Key.Key_Down: 7,
                Qt.Key.Key_Right: 5,
            },
        }

        keymap = movement_configs.get(self.keybind_config)
        if not keymap:
            logging.warning("Unknown keybind mode: %s", self.keybind_config)
            return

        self._movement_shortcuts = []

        for key, move_index in keymap.items():
            shortcut = PySide6.QtGui.QShortcut(
                PySide6.QtGui.QKeySequence(key),
                self,
                context=Qt.ShortcutContext.ApplicationShortcut,
            )
            shortcut.activated.connect(lambda idx=move_index: self.move_character(idx))
            self._movement_shortcuts.append(shortcut)

        logging.debug(
            "Registered %d movement keybindings",
            len(self._movement_shortcuts),
        )

    def clear_existing_keybindings(self) -> None:
        """Remove previously registered movement shortcuts."""
        shortcuts = getattr(self, "_movement_shortcuts", [])
        for shortcut in shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()

        self._movement_shortcuts = []

    def move_character(self, move_index: int) -> None:
        """
        Move character using injected JavaScript, unless focus is on an input widget.
        """
        widget = QApplication.focusWidget()
        if isinstance(widget, (QLineEdit, QComboBox)):
            return

        if not hasattr(self, "website_frame") or not self.website_frame.page():
            logging.warning("Cannot move character: website_frame not ready")
            return

        js_code = f"""
            (function() {{
                const table = document.querySelector('table table');
                if (!table) return 'No table';
                const spaces = Array.from(table.querySelectorAll('td'));
                if (spaces.length !== 9) return 'Invalid grid';
                const target = spaces[{move_index}];
                if (!target) return 'Invalid target';
                const form = target.querySelector(
                    'form[action="/blood.pl"][method="POST"]'
                );
                if (!form) return 'No form';
                form.submit();
                return 'Move submitted';
            }})();
        """

        self.website_frame.page().runJavaScript(
            js_code,
            lambda result: logging.debug("Move result: %s", result),
        )
        self.website_frame.setFocus()

    def toggle_keybind_config(self, mode: int) -> None:
        """Switch keybinding mode and persist to database."""
        if mode not in (0, 1, 2):
            logging.warning("Invalid keybind mode: %s", mode)
            return

        self.keybind_config = mode

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO settings (setting_name, setting_value)
                    VALUES ('keybind_config', ?)
                    """,
                    (mode,),
                )
                conn.commit()
        except sqlite3.Error as exc:
            logging.error("Failed to save keybind config: %s", exc)
            return

        self.setup_keybindings()
        self.update_keybind_menu()

        mode_text = {0: "Off", 1: "WASD", 2: "Arrow Keys"}[mode]
        QMessageBox.information(self, "Keybind Config", f"Switched to {mode_text}")

    def update_keybind_menu(self) -> None:
        """Update keybinding menu checkmarks."""
        if not all(
                hasattr(self, attr)
                        for attr in (
                        "keybind_wasd_action",
                        "keybind_arrow_action",
                        "keybind_off_action",
                )
        ):
            return

        self.keybind_wasd_action.setChecked(self.keybind_config == 1)
        self.keybind_arrow_action.setChecked(self.keybind_config == 2)
        self.keybind_off_action.setChecked(self.keybind_config == 0)

    # -----------------------
    # Load and Apply Customized UI Theme
    # -----------------------

    def load_theme_settings(self) -> None:
        """
        Load theme colors from DB into self.color_mappings.
        DB is the canonical store.
        """
        try:
            # Ensure dict exists
            self.color_mappings = {}

            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                cur.execute("SELECT type, color FROM color_mappings")
                rows = cur.fetchall()

            for key, color in rows:
                qcolor = PySide6.QtGui.QColor(color)
                if not qcolor.isValid():
                    logging.warning(f"Invalid theme color in DB for '{key}': {color}")
                    qcolor = PySide6.QtGui.QColor("#000000")
                self.color_mappings[key] = qcolor

            logging.debug(f"Loaded {len(rows)} theme entries from color_mappings.")
        except Exception as e:
            logging.exception(f"Failed to load theme from DB: {e}")
            # Keep a minimal fallback so apply_theme never crashes
            self.color_mappings = {
                "background": PySide6.QtGui.QColor("#3b3b3b"),
                "text_color": PySide6.QtGui.QColor("#dddddd"),
            }

        # Overlay the minimap building/map colors from the active game CSS so
        # the minimap matches how the map looks in-game (falls back to the RBC
        # default palette), then derive the whole-app UI theme from the same CSS.
        self.apply_minimap_colors_from_css()
        self.apply_ui_theme_from_css()

    @staticmethod
    def _css_color(value: str) -> PySide6.QtGui.QColor:
        """Convert common CSS colors to a QColor, including rgb()/rgba()."""
        value = value.strip()
        rgb = re.fullmatch(r"rgba?\(([^()]*)\)", value, re.IGNORECASE)
        if rgb:
            components = rgb.group(1)
            if "," in components:
                parts = [part.strip() for part in components.split(",")]
            else:
                channels, slash, alpha = components.partition("/")
                parts = channels.split()
                if len(parts) != 3:
                    return PySide6.QtGui.QColor()
                if slash:
                    parts.append(alpha.strip())

            if len(parts) not in (3, 4):
                return PySide6.QtGui.QColor()

            def channel(token: str, *, opacity: bool = False) -> int:
                """Scale percentages and fractional alpha to an eight-bit channel."""
                if token.endswith("%"):
                    level = float(token[:-1]) / 100
                elif opacity:
                    level = float(token)
                else:
                    level = float(token) / 255
                return round(max(0, min(255, level * 255)))

            if not all(re.fullmatch(r"[+-]?(?:\d*\.\d+|\d+)%?", t) for t in parts):
                return PySide6.QtGui.QColor()
            return PySide6.QtGui.QColor(
                channel(parts[0]),
                channel(parts[1]),
                channel(parts[2]),
                channel(parts[3], opacity=True) if len(parts) == 4 else 255,
            )
        return PySide6.QtGui.QColor(value)

    @staticmethod
    def _css_background_color(css: str, selector: str) -> str | None:
        """Return the CSS background-color declared for ``selector`` in ``css``.

        Parses each ``<selector-list> { ... }`` rule, so a grouped selector such
        as ``SPAN.lair,SPAN.alchemy { ... }`` still matches ``span.lair``.
        Returns the last matching ``background-color`` (later rules win), or
        ``None`` if none is declared. Values remain in CSS form so Qt can
        handle hex, rgb/rgba, named colors, and ``transparent``.
        """
        if not css or not selector:
            return None
        want = selector.strip().lower()
        found = None
        for rule in re.finditer(r"([^{}]+)\{([^}]*)\}", css):
            selectors = [s.strip().lower() for s in rule.group(1).split(",")]
            if want in selectors:
                cm = re.search(
                    r"background-color\s*:\s*([^;]+)", rule.group(2), re.IGNORECASE
                )
                if cm:
                    value = cm.group(1).strip()
                    color = RBCCommunityMap._css_color(value)
                    if color.isValid():
                        found = color.name(PySide6.QtGui.QColor.NameFormat.HexArgb)
        return found

    @staticmethod
    def _css_property_color(css: str, selector: str, property_name: str) -> str | None:
        """Return the last usable color from a CSS color/border property."""
        value = None
        for rule in re.finditer(r"([^{}]+)\{([^}]*)\}", css or ""):
            selectors = [s.strip().lower() for s in rule.group(1).split(",")]
            if selector.strip().lower() not in selectors:
                continue
            # Lookbehind so "color" does not match inside "background-color"
            # (or "border-color"), which would make text/border colors wrongly
            # inherit the fill color (e.g. green-on-green, invisible labels).
            declaration = re.search(
                rf"(?<![\w-]){re.escape(property_name)}\s*:\s*([^;]+)",
                rule.group(2),
                re.IGNORECASE,
            )
            if not declaration:
                continue
            raw = declaration.group(1).strip()
            if property_name.lower() == "border":
                candidates = re.findall(
                    r"(?:#[0-9a-fA-F]{3,8}|rgba?\([^)]*\)|\b[a-z]+\b)",
                    raw,
                    re.IGNORECASE,
                )
                raw = next(
                    (
                        candidate
                        for candidate in candidates
                        if RBCCommunityMap._css_color(candidate).isValid()
                    ),
                    raw,
                )
            color = RBCCommunityMap._css_color(raw)
            if color.isValid():
                value = color.name(PySide6.QtGui.QColor.NameFormat.HexArgb)
        return value

    @staticmethod
    def _css_background_image(css: str, selector: str) -> str | None:
        """Return the last background-image URL declared for a selector."""
        found = None
        for rule in re.finditer(r"([^{}]+)\{([^}]*)\}", css or ""):
            selectors = [s.strip().lower() for s in rule.group(1).split(",")]
            if selector.strip().lower() not in selectors:
                continue
            match = re.search(
                r"background-image\s*:\s*url\(\s*['\"]?([^'\")]+)",
                rule.group(2),
                re.IGNORECASE,
            )
            if match:
                found = match.group(1).strip()
        return found

    def apply_minimap_colors_from_css(self, textures: bool = True) -> None:
        """Set the minimap's building/map colors from the active CSS.

        For each mapped element (see CSS_MINIMAP_SELECTORS) the color is taken
        from the currently active custom CSS if it declares one, otherwise from
        the RBC default palette (DEFAULT_MINIMAP_COLORS). Elements with no
        game-CSS equivalent (guild, alley, ...) keep their theme value.

        ``textures=False`` recomputes colors only and keeps the already-loaded
        texture pixmaps, so callers that refresh map data (rather than change
        the theme) do not re-download remote background images on the UI
        thread.
        """
        try:
            css = self.load_current_css() or ""
        except (sqlite3.Error, OSError, ValueError):
            css = ""
        if not isinstance(getattr(self, "color_mappings", None), dict):
            self.color_mappings = {}
        background = self._css_background_color(
            css, CSS_MINIMAP_SELECTORS["background"]
        )
        # The game page is black even when a custom profile omits an explicit
        # body background rule; transparent Fern grid cells must therefore sit
        # on black, not on Qt's light-gray widget default.
        self.minimap_background_color = PySide6.QtGui.QColor(background or "#000000")
        self.minimap_text_colors = {}
        self.minimap_border_colors = {}
        if textures:
            self.minimap_texture_pixmaps = {}
            self.minimap_texture_urls = {}
        else:
            self.minimap_texture_pixmaps = getattr(self, "minimap_texture_pixmaps", {})
            self.minimap_texture_urls = getattr(self, "minimap_texture_urls", {})
        try:
            with sqlite3.connect(DB_PATH) as conn:
                row = conn.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'minimap_css_overrides'"
                ).fetchone()
            stored_overrides = json.loads(row[0]) if row and row[0] else {}
            if not isinstance(stored_overrides, dict):
                stored_overrides = {}
        except (sqlite3.Error, json.JSONDecodeError, TypeError):
            stored_overrides = {}
        stored_overrides.update(getattr(self, "minimap_css_overrides", {}))
        self.minimap_css_overrides = stored_overrides
        for key, default_hex in DEFAULT_MINIMAP_COLORS.items():
            selector = CSS_MINIMAP_SELECTORS.get(key)
            hex_val = self._css_background_color(css, selector) if selector else None
            self.color_mappings[key] = PySide6.QtGui.QColor(hex_val or default_hex)
            if key in stored_overrides:
                override = PySide6.QtGui.QColor(stored_overrides[key])
                if override.isValid():
                    self.color_mappings[key] = override
            if selector:
                text = self._css_property_color(css, selector, "color")
                border = self._css_property_color(
                    css, selector, "border-color"
                ) or self._css_property_color(css, selector, "border")
                self.minimap_text_colors[key] = PySide6.QtGui.QColor(text or "white")
                self.minimap_border_colors[key] = PySide6.QtGui.QColor(
                    border or "white"
                )
                image_url = self._css_background_image(css, selector)
                self._update_minimap_texture(key, image_url, textures)
        self.minimap_route_colors = {
            "tavern": PySide6.QtGui.QColor(self.color_mappings["tavern"]),
            "bank": PySide6.QtGui.QColor(self.color_mappings["bank"]),
            "transit": PySide6.QtGui.QColor(self.color_mappings["transit"]),
        }
        self.minimap_route_colors["direct"] = self._complementary_color(
            self.minimap_route_colors["tavern"]
        )
        self.minimap_route_colors["transit_route"] = self._complementary_color(
            self.minimap_route_colors["transit"]
        )
        if (
                str(getattr(self, "current_css_profile", "Default")).strip().lower()
                == "default"
        ):
            self.minimap_route_colors["direct"] = PySide6.QtGui.QColor("green")
            self.minimap_route_colors["transit_route"] = PySide6.QtGui.QColor(
                170, 0, 170
            )
        if hasattr(self, "destination_label"):
            direct = self.minimap_route_colors["direct"].name()
            transit_route = self.minimap_route_colors["transit_route"].name()
            self.bank_label.setStyleSheet(
                f"background-color:{self.minimap_route_colors['bank'].name()}; "
                "color:white; "
                "font-weight:bold; padding:5px; border:2px solid black; font-size:12px;"
            )
            self.transit_label.setStyleSheet(
                f"background-color:{self.minimap_route_colors['transit'].name()}; "
                "color:white; "
                "font-weight:bold; padding:5px; border:2px solid black; font-size:12px;"
            )
            self.tavern_label.setStyleSheet(
                f"background-color:{self.minimap_route_colors['tavern'].name()}; "
                "color:white; "
                "font-weight:bold; padding:5px; border:2px solid black; font-size:12px;"
            )
            self.destination_label.setStyleSheet(
                f"background-color:{direct}; color:white; font-weight:bold; "
                "padding:5px; border:2px solid black; font-size:12px;"
            )
            self.transit_destination_label.setStyleSheet(
                f"background-color:{transit_route}; color:white; font-weight:bold; "
                "padding:5px; border:2px solid black; font-size:12px;"
            )

    @staticmethod
    def _download_minimap_texture(image_url: str) -> bytes | None:
        """Fetch a CSS background image for the minimap, or None.

        The URL comes from a theme, which may be a loaded .css file, so only
        https images are fetched and the body is capped at
        MINIMAP_TEXTURE_MAX_BYTES; the read runs on the UI thread (CWE-400).
        Log lines leave the URL out: a theme URL may carry a token.
        """
        try:
            scheme = urlparse(image_url).scheme.lower()
        except ValueError:
            # e.g. "https://[bad/x.png"; skip the texture, keep applying the theme.
            logging.debug("Minimap texture skipped: malformed URL")
            return None
        if scheme != "https":
            logging.debug("Minimap texture skipped: not https")
            return None

        def refuse_redirect(redirect_response, *_args, **_kwargs):
            """Reject redirects before the HTTP client follows them."""
            # Response hooks run before requests handles a redirect, which
            # would read the whole redirect body, even with allow_redirects
            # off, before the cap below applies. A redirect could also drop
            # to http.
            if redirect_response.is_redirect:
                redirect_response.close()
                raise requests.RequestException("redirect refused")
            return redirect_response

        try:
            with requests.get(
                    image_url,
                    timeout=5,
                    stream=True,
                    allow_redirects=False,
                    hooks={"response": refuse_redirect},
            ) as response:
                if not response.ok or response.is_redirect:
                    return None
                content_type = response.headers.get("Content-Type", "")
                if content_type and not content_type.lower().startswith("image/"):
                    logging.debug("Minimap texture skipped: not an image")
                    return None
                declared = response.headers.get("Content-Length", "")
                # A digit string can still fail int() (e.g. too many digits);
                # then fall back to the streamed-byte cap below.
                try:
                    declared_bytes = (
                        int(declared)
                        if declared.isascii() and declared.isdigit()
                        else None
                    )
                except ValueError:
                    declared_bytes = None
                if (
                        declared_bytes is not None
                        and declared_bytes > MINIMAP_TEXTURE_MAX_BYTES
                ):
                    logging.debug("Minimap texture skipped: too large")
                    return None
                chunks, total = [], 0
                for chunk in response.iter_content(chunk_size=65536):
                    total += len(chunk)
                    if total > MINIMAP_TEXTURE_MAX_BYTES:
                        logging.debug("Minimap texture skipped: too large")
                        return None
                    chunks.append(chunk)
                return b"".join(chunks)
        except (requests.RequestException, OSError) as exc:
            # The exception text can include the URL; log only its type.
            logging.debug("Minimap texture unavailable: %s", type(exc).__name__)
            return None

    def _update_minimap_texture(
        self, key: str, image_url: str | None, textures: bool
    ) -> None:
        """Keep the minimap texture cache in step with the active CSS.

        ``textures=True`` (a theme change) downloads the image. ``textures=False``
        (a map-data refresh) reuses the cached pixmap while its URL is unchanged.
        It drops the pixmap when the theme changed without a reload. This keeps
        stale art from pairing with new colors, and the UI thread never blocks on
        downloads.
        """
        if textures:
            self.minimap_texture_urls[key] = image_url
            if not image_url:
                return
            content = self._download_minimap_texture(image_url)
            if content is not None:
                pixmap = PySide6.QtGui.QPixmap()
                if pixmap.loadFromData(content):
                    self.minimap_texture_pixmaps[key] = pixmap
            return
        if image_url != self.minimap_texture_urls.get(key):
            self.minimap_texture_pixmaps.pop(key, None)
            self.minimap_texture_urls[key] = image_url

    @staticmethod
    def _complementary_color(color: PySide6.QtGui.QColor) -> PySide6.QtGui.QColor:
        """Return a readable hue-opposite color while preserving saturation/value."""
        # noinspection PyTypeChecker
        h, s, v, a = color.getHsv()
        return PySide6.QtGui.QColor.fromHsv(
            (h + 180) % 360 if h >= 0 else 0, max(s, 180), max(v, 180), a
        )

    @staticmethod
    def _blend(
        c1: PySide6.QtGui.QColor, c2: PySide6.QtGui.QColor, t: float
    ) -> PySide6.QtGui.QColor:
        """Linear blend from c1 toward c2 by t in [0, 1]."""
        return PySide6.QtGui.QColor(
            round(c1.red() * (1 - t) + c2.red() * t),
            round(c1.green() * (1 - t) + c2.green() * t),
            round(c1.blue() * (1 - t) + c2.blue() * t),
        )

    @staticmethod
    def _readable_text(bg: PySide6.QtGui.QColor) -> PySide6.QtGui.QColor:
        """Return black or white, whichever is more readable on ``bg``."""
        lum = (0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()) / 255.0
        return (
            PySide6.QtGui.QColor("#000000")
            if lum > 0.55
            else PySide6.QtGui.QColor("#e6e6e6")
        )

    def apply_ui_theme_from_css(self) -> None:
        """Derive the whole-app UI theme from the active game CSS.

        Pulls the window background from ``body``'s background, body text color
        from ``body``/``p``/``td``, and an accent from the ``h1`` heading (RBC's
        red title by default). Button/surface shades are derived by blending so
        the app always stays readable regardless of the loaded profile. Falls
        back to the RBC default palette. These feed :meth:`apply_theme`.
        """
        try:
            css = self.load_current_css() or ""
        except (sqlite3.Error, OSError, ValueError):
            css = ""
        if not isinstance(getattr(self, "color_mappings", None), dict):
            self.color_mappings = {}
        bg_hex = self._css_background_color(css, "body")
        text_hex = (
            self._css_property_color(css, "body", "color")
            or self._css_property_color(css, "p", "color")
            or self._css_property_color(css, "td", "color")
        )
        accent_hex = self._css_property_color(css, "h1", "color")

        bg = PySide6.QtGui.QColor(bg_hex or "#000000")
        text = PySide6.QtGui.QColor(text_hex or "#dddddd")
        accent = PySide6.QtGui.QColor(accent_hex or "#ff0000")
        self.color_mappings["background"] = bg
        self.color_mappings["text_color"] = text
        self.color_mappings["accent"] = accent
        self.color_mappings["button_color"] = self._blend(bg, text, 0.20)
        # User overrides win over the CSS/default UI palette (same store the
        # minimap uses), so a hand-picked background/text/button/accent sticks.
        overrides = getattr(self, "minimap_css_overrides", None) or {}
        for key in (
                "background",
                "text_color",
                "button_color",
                "accent",
                "button_border_color",
                "button_hover_color",
                "button_pressed_color",
        ):
            if key in overrides:
                qc = PySide6.QtGui.QColor(overrides[key])
                if qc.isValid():
                    self.color_mappings[key] = qc

    @staticmethod
    def _poi_style_key(name: str) -> str:
        """Map known POI names to the same CSS class used by the game page."""
        normalized = name.strip().lower()
        if "binding" in normalized:
            return "bind"
        if "severance" in normalized:
            return "sever"
        if "grave" in normalized:
            return "graveyard"
        if any(token in normalized for token in ("arena", "battle arena")):
            return "placesofinterest"
        if any(
                token in normalized
                        for token in ("alchemy", "cloister", "aubade", "hospital")
        ):
            return "alchemy"
        return "placesofinterest"

    def save_theme_settings(self) -> bool:
        """
        Save current color mappings to the color_mappings table in the database.

        Returns:
            bool: True if saved successfully, False otherwise.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.executemany(
                    """
                    INSERT INTO color_mappings (type, color)
                    VALUES (?, ?)
                    ON CONFLICT(type) DO UPDATE SET color = excluded.color
                    """,
                    [(key, color.name()) for key, color in self.color_mappings.items()],
                )
                cursor.execute(
                    "INSERT INTO settings (setting_name, setting_value) VALUES (?, ?) "
                    "ON CONFLICT(setting_name) DO UPDATE SET setting_value = "
                    "excluded.setting_value",
                    (
                        "minimap_css_overrides",
                        json.dumps(getattr(self, "minimap_css_overrides", {})),
                    ),
                )
                conn.commit()
                logging.debug("Theme settings saved to color_mappings table.")
                return True
        except sqlite3.Error as e:
            logging.error(f"Failed to save theme to color_mappings: {e}")
            return False

    def apply_theme(self) -> None:
        """Apply current theme settings to the application's stylesheet."""
        try:
            bg = self.color_mappings.get("background", PySide6.QtGui.QColor("#2b2b2b"))
            text = self.color_mappings.get(
                "text_color", PySide6.QtGui.QColor("#dddddd")
            )
            btn = self.color_mappings.get(
                "button_color", PySide6.QtGui.QColor("#444444")
            )
            accent = self.color_mappings.get("accent", PySide6.QtGui.QColor("#ff0000"))

            # Button border: subtle by default (a shade lifted from the bg);
            # only an explicit user override uses a bold color. Accent is kept
            # for hover, not the resting outline.
            border = self.color_mappings.get("button_border_color") or self._blend(
                bg, text, 0.35
            )

            bg_color, text_color, btn_color, acc = (
                bg.name(),
                text.name(),
                btn.name(),
                accent.name(),
            )
            border_h = border.name()
            btn_text = self._readable_text(btn).name()
            acc_text = self._readable_text(accent).name()
            field_bg = self._blend(bg, text, 0.10).name()
            # A slightly stronger line than the button border, used to outline
            # the main panels so the minimap edge reads distinctly from the app.
            section_border = self._blend(bg, text, 0.55).name()

            stylesheet = (
                f"QWidget {{ background-color: {bg_color}; color: {text_color}; }}"
                f"QFrame#leftFrame, QFrame#minimapFrame, "
                f"QFrame#infoFrame, QFrame#characterFrame {{"
                f" border: 1px solid {section_border}; }}"
                f"QPushButton {{ background-color: {btn_color}; color: {btn_text};"
                f" border: 1px solid {border_h}; border-radius: 4px; "
                f"padding: 3px 6px; }}"
                f"QPushButton:hover {{ background-color: {acc}; color: {acc_text}; }}"
                f"QLabel {{ color: {text_color}; }}"
                f"QMenuBar, QMenu {{ background-color: {bg_color}; "
                f"color: {text_color}; }}"
                f"QMenuBar::item:selected, QMenu::item:selected {{ "
                f"background-color: {acc}; color: {acc_text}; }}"
                f"QLineEdit, QComboBox, QListWidget, QTextEdit, QSpinBox {{"
                f" background-color: {field_bg}; color: {text_color}; "
                f"border: 1px solid {btn_color}; }}"
                f"QTableWidget, QTableView, QTreeWidget {{"
                f" background-color: {field_bg}; color: {text_color}; "
                f"gridline-color: {btn_color}; border: 1px solid {btn_color}; }}"
                f"QHeaderView::section, QTableCornerButton::section {{"
                f" background-color: {btn_color}; color: {btn_text}; "
                f"border: 1px solid {border_h}; padding: 3px; }}"
                f"QListWidget::item:selected, QTableWidget::item:selected, "
                f"QTreeWidget::item:selected {{"
                f" background-color: {btn_color}; color: {btn_text}; }}"
                f"QAbstractItemView {{ background-color: {field_bg}; "
                f"color: {text_color}; selection-background-color: {btn_color}; "
                f"selection-color: {btn_text}; }}"
                f"QComboBox QAbstractItemView {{ background-color: {field_bg}; "
                f"color: {text_color}; selection-background-color: {btn_color}; "
                f"selection-color: {btn_text}; }}"
                f"QTabWidget::pane {{ border: 1px solid {border_h}; }}"
                f"QTabBar::tab {{ background-color: {btn_color}; "
                f"color: {btn_text}; border: 1px solid {border_h}; "
                f"padding: 5px 8px; }}"
                f"QTabBar::tab:selected {{ background-color: {acc}; "
                f"color: {acc_text}; }}"
                f"QTextEdit {{ selection-background-color: {btn_color}; "
                f"selection-color: {btn_text}; }}"
            )
            self.setStyleSheet(stylesheet)
            self._refresh_android_nav_icons()
            logging.debug("Theme applied successfully")
        except Exception as e:
            logging.error(f"Failed to apply theme: {e}")
            self.setStyleSheet("")  # Reset to default on failure

    def change_theme(self) -> None:
        """
        Open theme customization dialog and apply/save selected theme.

        Assumes ThemeCustomizationDialog is defined elsewhere with exec() and
        color_mappings.
        """
        dialog = ThemeCustomizationDialog(self, color_mappings=self.color_mappings)
        if dialog.exec():
            self.color_mappings = dialog.color_mappings
            overrides = dict(getattr(self, "minimap_css_overrides", {}))
            overrides.update(
                {
                    key: self.color_mappings[key].name()
                    for key in dialog.changed_minimap_elements
                    if key in self.color_mappings
                }
            )
            self.minimap_css_overrides = overrides
            self.apply_theme()
            self.apply_minimap_colors_from_css()
            if self.save_theme_settings():
                logging.info("Theme updated and saved")
            else:
                logging.warning("Theme applied but not saved due to database error")

    # -----------------------
    # Cookie Handling
    # -----------------------

    def setup_cookie_handling(self) -> None:
        """
        Set up cookie handling by connecting the QWebEngineProfile's cookie store and
        loading saved cookies.
        """
        self.cookie_store = self.web_profile.cookieStore()
        self.cookie_store.cookieAdded.connect(self.on_cookie_added)
        self.load_cookies()
        logging.debug("Cookie handling initialized")

    def load_cookies(self) -> None:
        """
        Load cookies from the 'cookies' table and inject them into the
        QWebEngineProfile.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, name, domain, path, value, expiration, secure, httponly"
                    " FROM cookies"
                )
                cookies = cursor.fetchall()

                for (
                        cookie_id,
                        name,
                        domain,
                        path,
                        value,
                        expiration,
                        secure,
                        httponly,
                ) in cookies:
                    value = load_cookie_secret(
                        conn, cookie_id, name, domain, path, value
                    )
                    if value is None:
                        logging.warning(
                            "Skipping cookie '%s' because its secret is unavailable",
                            name,
                        )
                        continue
                    cookie = QNetworkCookie(name.encode(), value.encode())
                    cookie.setDomain(domain)
                    cookie.setPath(path)
                    cookie.setSecure(bool(secure))
                    cookie.setHttpOnly(bool(httponly))
                    if expiration:
                        try:
                            # Handle both string (ISO) and int (epoch) expiration
                            # formats
                            if isinstance(expiration, str):
                                # noinspection PyUnresolvedReferences
                                cookie.setExpirationDate(
                                    QDateTime.fromString(
                                        expiration, Qt.DateFormat.ISODate
                                    )
                                )
                            elif isinstance(expiration, int):
                                cookie.setExpirationDate(
                                    QDateTime.fromSecsSinceEpoch(expiration)
                                )
                            else:
                                logging.warning(
                                    "Invalid expiration type for cookie "
                                    f"'{name}': {type(expiration)}"
                                )
                        except ValueError as e:
                            logging.warning(
                                "Failed to parse expiration "
                                f"'{expiration}' for cookie '{name}': {e}"
                            )
                    self.cookie_store.setCookie(cookie, QUrl(f"https://{domain}"))
                vacuum_migrated_secrets(conn)
                logging.debug(f"Loaded {len(cookies)} cookies from database")
        except sqlite3.Error as e:
            logging.error(f"Failed to load cookies: {e}")

    @staticmethod
    def on_cookie_added(cookie: QNetworkCookie) -> None:
        """Associate cookies from the browser with the matching account."""
        name = bytes(cookie.name().data()).decode()
        value = bytes(cookie.value().data()).decode()
        domain = cookie.domain().lstrip(".")  # Normalize domain
        path = cookie.path()

        if domain != "quiz.ravenblack.net":
            return

        if name == "stamp":
            return  # skip churn cookie

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()

                # IP cookies are account-specific. Reuse the row already linked to
                # that character; other cookies are keyed by their metadata.
                username = (
                    value.split("#", 1)[0] if name == "ip" and "#" in value else None
                )
                if name == "ip":
                    if not username:
                        return
                    _, password = value.split("#", 1)
                    if not password.strip():
                        logging.debug("Ignoring logout cookie for '%s'", username)
                        return
                    cursor.execute(
                        "SELECT active_cookie FROM characters WHERE name = ?",
                        (username,),
                    )
                    existing = cursor.fetchone()
                    if existing and existing[0] is None:
                        existing = None
                    if (
                            existing is None
                            and not cursor.execute(
                        "SELECT 1 FROM characters WHERE name = ?", (username,)
                    ).fetchone()
                    ):
                        logging.warning(
                            "Ignoring IP cookie for unknown character '%s'", username
                        )
                        return
                else:
                    cursor.execute(
                        """
                        SELECT id FROM cookies
                        WHERE name = ? AND domain = ? AND path = ?
                        ORDER BY id LIMIT 1
                    """,
                        (name, domain, path),
                    )
                    existing = cursor.fetchone()

                if existing:
                    new_cookie_id = existing[0]
                    cursor.execute(
                        """
                        UPDATE cookies SET value = NULL, expiration = ?, secure = ?,
                        httponly = ?
                        WHERE id = ?
                    """,
                        (
                            cookie.expirationDate().toString(Qt.DateFormat.ISODate)
                            if not cookie.isSessionCookie()
                            else None,
                            int(cookie.isSecure()),
                            int(cookie.isHttpOnly()),
                            new_cookie_id,
                        ),
                    )
                    logging.debug("Updated cookie '%s'", name)
                else:
                    cursor.execute(
                        """
                        INSERT INTO cookies (name, value, domain, path, expiration,
                        secure, httponly)
                        VALUES (?, NULL, ?, ?, ?, ?, ?)
                    """,
                        (
                            name,
                            domain,
                            path,
                            cookie.expirationDate().toString(Qt.DateFormat.ISODate)
                            if not cookie.isSessionCookie()
                            else None,
                            int(cookie.isSecure()),
                            int(cookie.isHttpOnly()),
                        ),
                    )
                    new_cookie_id = cursor.lastrowid
                    if new_cookie_id is None:
                        raise sqlite3.IntegrityError("Insert did not return a row ID")
                    logging.debug("Saved cookie '%s'", name)

                store_cookie_secret(conn, new_cookie_id, value)
                conn.commit()
                logging.debug(
                    f"Saved cookie '{name}' (ID {new_cookie_id}) for domain '{domain}'"
                )

                # If it's an ip cookie, consider linking to character
                if name == "ip" and "#" in value:
                    username, password = value.split("#", 1)
                    is_login = bool(password.strip())

                    logging.debug(
                        f"Captured IP cookie for user '{username}' — "
                        f"{'login' if is_login else 'logout'} state."
                    )

                    # Update character only if this is a login cookie
                    if is_login:
                        cursor.execute(
                            """
                            UPDATE characters SET active_cookie = ? WHERE name = ?
                        """,
                            (new_cookie_id, username),
                        )
                        conn.commit()
                        logging.debug(
                            "Set active_cookie for character "
                            f"'{username}' to cookie ID {new_cookie_id}"
                        )

        except (CredentialStoreError, sqlite3.Error) as e:
            logging.error(f"Error saving cookie '{name}': {e}")

    @staticmethod
    def set_ip_cookie(name: str, password: str):
        """Set the login cookie for the supplied character."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()

                value = f"{name}#{password}"
                domain = "quiz.ravenblack.net"
                path = "/"

                # Keep a separate row/keyring entry for each character.
                cursor.execute(
                    """
                    SELECT active_cookie FROM characters WHERE name = ?
                """,
                    (name,),
                )
                row = cursor.fetchone()

                if row and row[0] is not None:
                    cookie_id = row[0]
                    cursor.execute(
                        "UPDATE cookies SET value = NULL WHERE id = ?", (cookie_id,)
                    )
                else:
                    cursor.execute(
                        """
                        INSERT INTO cookies (name, value, domain, path, expiration,
                        secure, httponly)
                        VALUES (?, NULL, ?, ?, ?, ?, ?)
                    """,
                        (
                            "ip",
                            domain,
                            path,
                            QDateTime.currentDateTime()
                            .addDays(30)
                            .toString(Qt.DateFormat.ISODate),
                            0,
                            0,
                        ),
                    )
                    cookie_id = cursor.lastrowid
                    if cookie_id is None:
                        raise sqlite3.IntegrityError("Insert did not return a row ID")

                store_cookie_secret(conn, cookie_id, value)

                # Set this cookie as active, clear others
                cursor.execute("UPDATE characters SET active_cookie = NULL")
                cursor.execute(
                    "UPDATE characters SET active_cookie = ? WHERE name = ?",
                    (cookie_id, name),
                )
                conn.commit()
                logging.debug(f"Set active_cookie ID {cookie_id} for {name}")

        except (CredentialStoreError, sqlite3.Error) as e:
            logging.error(f"Failed to insert 'ip' cookie for {name}: {e}")

    # -----------------------
    # UI Setup
    # -----------------------

    def setup_ui_components(self):
        """
        Set up the main user interface for the RBC Community Map application.

        This method initializes and arranges the key components of the user interface,
        including the minimap, browser controls, and character management.
        """

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout()
        central_widget.setLayout(main_layout)

        self.create_menu_bar()

        # Initialize the QWebEngineView before setting up the browser controls
        self.website_frame = QWebEngineView(self.web_profile)
        # Track navigation types so pages shown again with Back/Forward are not
        # learned from (see process_html).
        self.website_frame.setPage(
            NavigationTrackingPage(self.web_profile, self.website_frame)
        )

        # Disable GPU-related features
        self.website_frame.settings().setAttribute(
            QWebEngineSettings.WebAttribute.WebGLEnabled, False
        )
        self.website_frame.settings().setAttribute(
            QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, False
        )
        self.website_frame.settings().setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled, True
        )
        self.website_frame.loadFinished.connect(self.on_webview_load_finished)
        self.website_frame.setUrl(QUrl("https://quiz.ravenblack.net/blood.pl"))

        # Add Keybindings
        self.setup_keybindings()

        # Browser controls layout
        self.browser_controls_layout = QHBoxLayout()

        # Back button. On Android the standard dark arrow icon is hard to see
        # on the dark toolbar, so draw a light arrow in the theme text color
        # with a larger touch target.
        back_button = QPushButton()
        self.back_button = back_button
        if IS_ANDROID:
            back_button.setIcon(self._android_nav_icon(False))
            back_button.setToolTip("Back")
            back_button.setFixedSize(44, 44)
        else:
            back_button.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack)
            )
            back_button.setFixedSize(30, 30)
        back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        back_button.setIconSize(QSize(30, 30))
        back_button.setStyleSheet("background-color: transparent; border: none;")
        back_button.clicked.connect(self.website_frame.back)
        self.browser_controls_layout.addWidget(back_button)

        # Forward button
        forward_button = QPushButton()
        self.forward_button = forward_button
        if IS_ANDROID:
            forward_button.setIcon(self._android_nav_icon(True))
            forward_button.setToolTip("Forward")
            forward_button.setFixedSize(44, 44)
        else:
            forward_button.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowForward)
            )
            forward_button.setFixedSize(30, 30)
        forward_button.setCursor(Qt.CursorShape.PointingHandCursor)
        forward_button.setIconSize(QSize(30, 30))
        forward_button.setStyleSheet("background-color: transparent; border: none;")
        forward_button.clicked.connect(self.website_frame.forward)
        self.browser_controls_layout.addWidget(forward_button)

        refresh_button = QPushButton()
        refresh_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload)
        )
        refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_button.setIconSize(QSize(30, 30))
        if IS_ANDROID:
            refresh_button.setFixedSize(44, 44)
        else:
            refresh_button.setFixedSize(30, 30)
        refresh_button.setStyleSheet("background-color: transparent; border: none;")
        refresh_button.clicked.connect(
            lambda: self.website_frame.setUrl(
                QUrl("https://quiz.ravenblack.net/blood.pl")
            )
        )
        self.browser_controls_layout.addWidget(refresh_button)

        if IS_ANDROID:
            self.mobile_map_button = QPushButton("GPS")
            self.mobile_map_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mobile_map_button.setMinimumHeight(44)
            self.mobile_map_button.clicked.connect(self.toggle_mobile_map)
            self.browser_controls_layout.addWidget(self.mobile_map_button)

            # Phones and tablets have no visible menu bar, so a Menu button
            # opens the same File/Settings/Tools/Resources/Help actions.
            self.mobile_menu_button = QPushButton("Menu")
            self.mobile_menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mobile_menu_button.setMinimumHeight(44)
            self.mobile_menu_button.setToolTip("Open the app menu")
            self.mobile_menu_button.clicked.connect(self.show_mobile_menu)
            self.browser_controls_layout.addWidget(self.mobile_menu_button)

        if not IS_ANDROID:
            self.browser_controls_layout.addStretch(1)

        # AP and compass container
        ap_compass_container = QWidget()
        ap_compass_layout = QHBoxLayout(ap_compass_container)
        ap_compass_layout.setContentsMargins(0, 0, 0, 0)
        ap_compass_layout.setSpacing(10)

        # Compass Icon Button
        self.compass_button = QPushButton()
        self.compass_button.setIcon(
            PySide6.QtGui.QIcon(PySide6.QtGui.QPixmap(str(IMAGES_DIR / "compass.png")))
        )
        self.compass_button.setIconSize(QSize(28, 28))  # Adjust as needed
        self.compass_button.setFixedSize(34, 34)
        self.compass_button.setStyleSheet(
            "background-color: transparent; border: none;"
        )
        self.compass_button.setToolTip("Open Compass Overlay")
        self.compass_button.clicked.connect(self.show_compass_overlay)
        ap_compass_layout.addWidget(self.compass_button)

        # AP Direction Label
        self.ap_direction_label = QLabel()
        self.ap_direction_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.ap_direction_label.setStyleSheet(
            "color: white; font-weight: bold; font-size: 12pt;"
        )
        ap_compass_layout.addWidget(self.ap_direction_label)

        if IS_ANDROID:
            # On Android the compass line gets its own row below the buttons,
            # so a long direction text cannot push the toolbar past the
            # screen edge. The label wraps inside the row.
            self.ap_direction_label.setWordWrap(True)
            self.ap_direction_label.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
            ap_compass_container.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            mobile_compass_row = QHBoxLayout()
            mobile_compass_row.setContentsMargins(4, 0, 4, 0)
            mobile_compass_row.addWidget(ap_compass_container)
        else:
            self.browser_controls_layout.addWidget(ap_compass_container)
            self.browser_controls_layout.addStretch(1)

        # Ko-Fi button with a programmatically generated icon
        kofi_button = QPushButton()
        kofi_icon = PySide6.QtGui.QPixmap(30, 30)
        kofi_icon.fill(Qt.GlobalColor.transparent)
        painter = PySide6.QtGui.QPainter(kofi_icon)
        painter.setRenderHint(PySide6.QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(PySide6.QtGui.QPen(Qt.GlobalColor.black, 2))
        painter.setBrush(
            PySide6.QtGui.QBrush(PySide6.QtGui.QColor(0, 188, 212))
        )  # Ko-Fi teal color
        painter.drawEllipse(5, 5, 20, 20)
        painter.setPen(PySide6.QtGui.QPen(Qt.GlobalColor.white, 2))
        painter.drawText(kofi_icon.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, "K")
        painter.end()
        kofi_button.setIcon(PySide6.QtGui.QIcon(kofi_icon))
        kofi_button.setIconSize(QSize(30, 30))
        kofi_button.setToolTip("Support me on Ko-fi")
        # noinspection PyUnresolvedReferences
        kofi_button.setCursor(Qt.CursorShape.PointingHandCursor)
        kofi_button.setFlat(True)
        kofi_button.clicked.connect(
            lambda: open_external_url("https://ko-fi.com/jelollis")
        )

        # Set spacing between buttons to make them closer together
        # Add spacing and the Ko-fi button to the end of the toolbar
        self.browser_controls_layout.setSpacing(5)
        self.browser_controls_layout.addStretch(1)
        self.browser_controls_layout.addWidget(kofi_button)

        # Create a container widget for the webview and controls
        webview_container = QWidget()
        webview_layout = QVBoxLayout(webview_container)
        webview_layout.setContentsMargins(0, 0, 0, 0)
        webview_layout.addLayout(self.browser_controls_layout)
        if IS_ANDROID:
            webview_layout.addLayout(mobile_compass_row)
        webview_layout.addWidget(self.website_frame)

        # Main layout for map and controls
        map_layout = QHBoxLayout()
        map_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addLayout(map_layout, stretch=1)

        # Left layout containing the minimap and control buttons
        left_layout = QVBoxLayout()
        left_layout.setContentsMargins(5, 5, 5, 5)
        left_layout.setSpacing(4)
        self._left_layout = left_layout
        left_frame = QFrame()
        left_frame.setObjectName("leftFrame")
        left_frame.setFrameShape(QFrame.Shape.Box)
        left_frame.setMinimumWidth(270)
        left_frame.setMaximumWidth(480)
        if IS_ANDROID:
            left_frame.setMinimumWidth(0)
            left_frame.setMaximumWidth(16777215)
        left_frame.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
        )
        left_frame.setLayout(left_layout)
        self.left_frame = left_frame

        if IS_ANDROID:
            # Phones have no menu bar, so put the way back to the game at the
            # top of the map panel. The whole bar is hidden when the map panel
            # is pinned beside the game (tablet landscape).
            self.mobile_game_bar = QWidget()
            mobile_top_bar = QHBoxLayout(self.mobile_game_bar)
            mobile_top_bar.setContentsMargins(0, 0, 0, 0)
            game_button = QPushButton("← Game")
            game_button.setMinimumHeight(56)
            game_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            game_button.clicked.connect(self.toggle_mobile_map)
            mobile_top_bar.addWidget(game_button)
            left_layout.addWidget(self.mobile_game_bar)

        # Minimap setup
        minimap_frame = QFrame()
        minimap_frame.setObjectName("minimapFrame")
        minimap_frame.setFrameShape(QFrame.Shape.Box)
        if not IS_ANDROID:
            minimap_frame.setFixedSize(self.minimap_size, self.minimap_size)
        self.minimap_frame = minimap_frame
        minimap_layout = QVBoxLayout()
        minimap_layout.setContentsMargins(0, 0, 0, 0)
        minimap_frame.setLayout(minimap_layout)

        # Label to display the minimap
        self.minimap_label = QLabel()
        self.minimap_label.setFixedSize(self.minimap_size, self.minimap_size)
        self.minimap_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.minimap_label.setStyleSheet("background-color: lightgrey;")
        minimap_layout.addWidget(self.minimap_label)
        left_layout.addWidget(minimap_frame)

        # Information frame to display nearest locations and AP costs
        info_frame = QFrame()
        info_frame.setObjectName("infoFrame")
        info_frame.setFrameShape(QFrame.Shape.Box)
        info_frame.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        info_layout = QVBoxLayout()
        info_layout.setSpacing(5)
        self._map_info_layout = info_layout
        info_frame.setLayout(info_layout)
        left_layout.addWidget(info_frame)

        # Common style for each info label with padding, border, and smaller font size
        label_style = """
            background-color: {color};
            color: white;
            font-weight: bold;
            padding: 5px;
            border: 2px solid black;
            font-size: 12px;
        """

        # Closest Bank Info
        self.bank_label = QLabel("Bank")
        self.bank_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.bank_label.setStyleSheet(label_style.format(color="blue"))
        self.bank_label.setWordWrap(True)
        self.bank_label.setMinimumHeight(32)
        self.bank_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        info_layout.addWidget(self.bank_label)

        # Closest Transit Info
        self.transit_label = QLabel("Transit")
        self.transit_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.transit_label.setStyleSheet(label_style.format(color="red"))
        self.transit_label.setWordWrap(True)
        self.transit_label.setMinimumHeight(32)
        self.transit_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        info_layout.addWidget(self.transit_label)

        # Closest Tavern Info
        self.tavern_label = QLabel("Tavern")
        self.tavern_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.tavern_label.setStyleSheet(label_style.format(color="orange"))
        self.tavern_label.setWordWrap(True)
        self.tavern_label.setMinimumHeight(32)
        self.tavern_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        info_layout.addWidget(self.tavern_label)

        # Set Destination Info
        self.destination_label = QLabel("Set Destination")
        self.destination_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.destination_label.setStyleSheet(label_style.format(color="green"))
        self.destination_label.setWordWrap(True)
        self.destination_label.setMinimumHeight(32)
        self.destination_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        info_layout.addWidget(self.destination_label)

        # Transit-Based AP for Set Destination Info
        self.transit_destination_label = QLabel("Set Destination - Transit Route")
        self.transit_destination_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.transit_destination_label.setStyleSheet(label_style.format(color="purple"))
        self.transit_destination_label.setWordWrap(True)
        self.transit_destination_label.setMinimumHeight(32)
        self.transit_destination_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        info_layout.addWidget(self.transit_destination_label)
        self._map_info_labels = [
            (self.bank_label, "blue"),
            (self.transit_label, "red"),
            (self.tavern_label, "orange"),
            (self.destination_label, "green"),
            (self.transit_destination_label, "purple"),
        ]
        self._map_label_style = label_style

        # ComboBox and Go Button
        combo_go_layout = QHBoxLayout()
        combo_go_layout.setSpacing(5)

        # --- Editable, searchable COLUMN ComboBox (Android picks from the list) ---
        self.combo_columns = QComboBox()
        self.combo_columns.setEditable(not IS_ANDROID)
        self.combo_columns.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo_columns.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if IS_ANDROID:
            # Long street names must not make the combo wider than the screen.
            self.combo_columns.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            self.combo_columns.setMinimumContentsLength(6)
            self.combo_columns.setMinimumWidth(0)
        self.combo_columns.addItem("Select Column")  # Placeholder
        column_names = visible_street_names(self.columns)
        self.combo_columns.addItems(column_names)
        self.combo_columns.setCurrentIndex(0)
        column_model = self.combo_columns.model()
        if isinstance(column_model, PySide6.QtGui.QStandardItemModel):
            column_model.item(0).setEnabled(False)  # Disable placeholder

        column_completer = QCompleter(column_names)
        column_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.combo_columns.setCompleter(column_completer)

        # Install event filters for clearing behavior
        column_edit = self.combo_columns.lineEdit()
        if column_edit is not None:
            column_edit.installEventFilter(self)
        self.combo_columns.installEventFilter(self)
        self._combo_popup_filter = AndroidComboPopupFilter(self)
        self.combo_columns.installEventFilter(self._combo_popup_filter)

        # --- Editable, searchable ROW ComboBox (Android picks from the list) ---
        self.combo_rows = QComboBox()
        self.combo_rows.setEditable(not IS_ANDROID)
        self.combo_rows.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo_rows.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if IS_ANDROID:
            self.combo_rows.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            self.combo_rows.setMinimumContentsLength(6)
            self.combo_rows.setMinimumWidth(0)
        self.combo_rows.addItem("Select Row")
        row_names = visible_street_names(self.rows)
        self.combo_rows.addItems(row_names)
        self.combo_rows.setCurrentIndex(0)
        row_model = self.combo_rows.model()
        if isinstance(row_model, PySide6.QtGui.QStandardItemModel):
            row_model.item(0).setEnabled(False)

        row_completer = QCompleter(row_names)
        row_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.combo_rows.setCompleter(row_completer)

        row_edit = self.combo_rows.lineEdit()
        if row_edit is not None:
            row_edit.installEventFilter(self)
        self.combo_rows.installEventFilter(self)
        self.combo_rows.installEventFilter(self._combo_popup_filter)

        self._map_combos = [self.combo_columns, self.combo_rows]

        # Go Button
        go_button = QPushButton("Go")
        if IS_ANDROID:
            go_button.setFixedSize(64, 56)
        else:
            go_button.setFixedSize(25, 25)
        go_button.clicked.connect(self.go_to_location)
        self._map_go_button = go_button
        self._map_action_buttons = []
        self._map_character_buttons = []

        # Layout assembly
        combo_go_layout.addWidget(self.combo_columns)
        combo_go_layout.addWidget(self.combo_rows)
        combo_go_layout.addWidget(go_button)

        # Label for dropdowns to indicate their function
        dropdown_label = QLabel("Recenter Minimap to Location")
        dropdown_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dropdown_label.setStyleSheet("font-size: 12px; padding: 5px;")
        self._map_dropdown_label = dropdown_label
        left_layout.addWidget(dropdown_label)

        left_layout.addLayout(combo_go_layout)

        # Zoom and action buttons. Each expands to share the panel width evenly
        # (so a long label like "Set Destination" is not clipped) and uses a
        # slightly smaller point size to fit three-across in the 300px column.
        def _make_action_button(label: str) -> QPushButton:
            button = QPushButton(label)
            button.setFixedHeight(56 if IS_ANDROID else 25)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button_font = button.font()
            button_font.setPointSize(12 if IS_ANDROID else 8)
            button.setFont(button_font)
            self._map_action_buttons.append(button)
            return button

        zoom_layout = QHBoxLayout()
        zoom_layout.setContentsMargins(0, 0, 0, 0)
        zoom_layout.setSpacing(4)

        zoom_in_button = _make_action_button("Zoom in")
        zoom_in_button.clicked.connect(self.zoom_in)
        zoom_layout.addWidget(zoom_in_button)

        zoom_out_button = _make_action_button("Zoom out")
        zoom_out_button.clicked.connect(self.zoom_out)
        zoom_layout.addWidget(zoom_out_button)

        set_destination_button = _make_action_button("Set Destination")
        set_destination_button.clicked.connect(self.open_set_destination_dialog)
        self._map_set_destination_button = set_destination_button
        zoom_layout.addWidget(set_destination_button)

        left_layout.addLayout(zoom_layout)

        # Layout for refresh, discord, and website buttons
        action_layout = QHBoxLayout()
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(4)

        refresh_button = _make_action_button("Refresh")
        refresh_button.clicked.connect(
            lambda: self.website_frame.setUrl(
                QUrl("https://quiz.ravenblack.net/blood.pl")
            )
        )
        action_layout.addWidget(refresh_button)

        discord_button = _make_action_button("Discord")
        discord_button.clicked.connect(self.open_discord)
        action_layout.addWidget(discord_button)

        website_button = _make_action_button("Website")
        website_button.clicked.connect(self.open_website)
        action_layout.addWidget(website_button)

        left_layout.addLayout(action_layout)

        # Character list frame
        character_frame = QFrame()
        character_frame.setObjectName("characterFrame")
        character_frame.setFrameShape(QFrame.Shape.Box)
        character_layout = QVBoxLayout()
        character_frame.setLayout(character_layout)

        character_list_label = QLabel("Character List")
        character_layout.addWidget(character_list_label)

        if IS_ANDROID:
            self.character_list.setMinimumWidth(0)
        self.character_list.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.character_list.itemClicked.connect(self.on_character_selected)
        character_layout.addWidget(self.character_list)

        character_buttons_layout = QHBoxLayout()
        new_button = QPushButton("New")
        new_button.clicked.connect(self.add_new_character)
        modify_button = QPushButton("Modify")
        modify_button.clicked.connect(self.modify_character)
        delete_button = QPushButton("Delete")
        delete_button.clicked.connect(self.delete_character)
        if IS_ANDROID:
            # Share the row width evenly: fixed widths would be wider than a
            # phone screen and clip the right side of the map panel.
            for btn in (new_button, modify_button, delete_button):
                btn.setMinimumHeight(56)
                btn.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
                )
            self._map_character_buttons = [new_button, modify_button, delete_button]
        else:
            for btn in (new_button, modify_button, delete_button):
                btn.setFixedSize(75, 25)
        character_buttons_layout.addWidget(new_button)
        character_buttons_layout.addWidget(modify_button)
        character_buttons_layout.addWidget(delete_button)
        character_layout.addLayout(character_buttons_layout)

        left_layout.addWidget(character_frame, stretch=1)

        # Let the user resize the navigation width while the panel height and
        # browser area follow the window geometry automatically.
        if IS_ANDROID:
            # Android uses one splitter for both modes:
            # - portrait / phone: one child is visible at a time; the Map/Game
            #   button switches between the game page and the map panel.
            # - tablet landscape: both are visible, with the map panel pinned
            #   on the left like the desktop layout.
            # The map panel scrolls so the full-width map can be larger than
            # the screen height.
            self.mobile_webview_container = webview_container
            self.mobile_splitter = QSplitter(Qt.Orientation.Horizontal)
            self.mobile_splitter.setChildrenCollapsible(False)
            self.mobile_map_scroll = QScrollArea()
            self.mobile_map_scroll.setWidgetResizable(True)
            self.mobile_map_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.mobile_map_scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            # Make the vertical scroll bar easy to see and drag on touch screens.
            self.mobile_map_scroll.verticalScrollBar().setStyleSheet(
                "QScrollBar:vertical { width: 12px; background: #3a3a3a;"
                " margin: 0px; }"
                "QScrollBar::handle:vertical { background: #c8c8c8;"
                " min-height: 14px; border-radius: 3px; }"
                "QScrollBar::add-line:vertical,"
                " QScrollBar::sub-line:vertical { height: 0px; }"
                "QScrollBar::add-page:vertical,"
                " QScrollBar::sub-page:vertical { background: #3a3a3a; }"
            )
            # QtWidgets does not drag-scroll a QScrollArea on touch by itself.
            # QScroller adds finger scrolling so the controls below the map
            # can be reached on a phone.
            QScroller.grabGesture(
                self.mobile_map_scroll.viewport(),
                QScroller.ScrollerGestureType.TouchGesture,
            )
            self.mobile_map_scroll.setWidget(left_frame)
            self.mobile_splitter.addWidget(self.mobile_map_scroll)
            self.mobile_splitter.addWidget(webview_container)
            self.mobile_splitter.setStretchFactor(0, 0)
            self.mobile_splitter.setStretchFactor(1, 1)
            self.mobile_map_scroll.setVisible(False)
            webview_container.setVisible(True)
            self._mobile_map_visible = False
            self._mobile_docked = False
            self._navigation_resize_timer = QTimer(self)
            self._navigation_resize_timer.setSingleShot(True)
            self._navigation_resize_timer.timeout.connect(
                self._update_navigation_sizes
            )
            self.mobile_splitter.splitterMoved.connect(
                lambda *_args: self._schedule_navigation_resize()
            )
            map_layout.addWidget(self.mobile_splitter)
            QTimer.singleShot(0, self._apply_android_layout_mode)
        else:
            splitter = QSplitter(Qt.Orientation.Horizontal)
            splitter.setChildrenCollapsible(False)
            splitter.addWidget(left_frame)
            splitter.addWidget(webview_container)
            splitter.setStretchFactor(0, 0)
            splitter.setStretchFactor(1, 1)
            splitter.setSizes([300, 900])
            self.main_splitter = splitter
            self._navigation_resize_timer = QTimer(self)
            self._navigation_resize_timer.setSingleShot(True)
            self._navigation_resize_timer.timeout.connect(
                self._update_navigation_sizes
            )
            splitter.splitterMoved.connect(
                lambda *_args: self._schedule_navigation_resize()
            )
            map_layout.addWidget(splitter)

        # Make sure the webview expands to fill the remaining space
        self.website_frame.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._update_navigation_sizes()

        # Directly process coins from HTML within `process_html`
        if self.selected_character:
            connection = sqlite3.connect(DB_PATH)
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT id FROM characters WHERE name = ?",
                    (self.selected_character["name"],),
                )
                character_row = cursor.fetchone()
                if character_row:
                    character_id = character_row[0]
                    self.selected_character["id"] = character_id
                    logging.info(
                        f"Character ID {character_id} set for "
                        f"{self.selected_character['name']}."
                    )
                else:
                    logging.error(
                        f"Character '{self.selected_character['name']}' "
                        "not found in the database."
                    )
            except sqlite3.Error as e:
                logging.error(f"Failed to retrieve character ID: {e}")
            finally:
                connection.close()

                self.show()
                self.update_minimap()

    # -----------------------
    # Browser Controls Setup
    # -----------------------

    def exit_application(self) -> None:
        """Exit the app. On Android closing the window alone is not enough."""
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()
        if IS_ANDROID:
            logging.info("Exit requested; stopping the Android process")
            QTimer.singleShot(300, lambda: os._exit(0))

    def go_back(self):
        """Navigate the web browser back to the previous page."""
        self.website_frame.back()

    def go_forward(self):
        """Navigate the web browser forward to the next page."""
        self.website_frame.forward()

    def refresh_page(self):
        """Refresh the current page displayed in the web browser."""
        self.website_frame.reload()

    def create_menu_bar(self) -> None:
        """
        Create the menu bar with File, Settings, Tools, and Help menus.
        """
        menu_bar = self.menuBar()

        # File menu
        file_menu = menu_bar.addMenu("File")
        save_webpage_action = PySide6.QtGui.QAction("Save Webpage Screenshot", self)
        save_webpage_action.triggered.connect(self.save_webpage_screenshot)
        file_menu.addAction(save_webpage_action)

        save_app_action = PySide6.QtGui.QAction("Save App Screenshot", self)
        save_app_action.triggered.connect(self.save_app_screenshot)
        file_menu.addAction(save_app_action)

        exit_action = PySide6.QtGui.QAction("Exit", self)
        exit_action.triggered.connect(self.exit_application)
        file_menu.addAction(exit_action)

        # Settings menu
        settings_menu = menu_bar.addMenu("Settings")
        self.settings_menu = settings_menu

        theme_action = PySide6.QtGui.QAction("Change Theme", self)
        theme_action.triggered.connect(self.change_theme)
        settings_menu.addAction(theme_action)

        css_customization_action = PySide6.QtGui.QAction("CSS Customization", self)
        css_customization_action.triggered.connect(self.open_css_customization_dialog)
        settings_menu.addAction(css_customization_action)

        # Crowdsourced location sharing (opt-in; persisted to settings).
        self.reporting_action = PySide6.QtGui.QAction(
            "Contribute Discovered Locations", self, checkable=True
        )
        self.reporting_action.setChecked(bool(self.location_reporting_enabled))
        self.reporting_action.toggled.connect(self.on_reporting_action_toggled)
        settings_menu.addAction(self.reporting_action)

        zoom_in_action = PySide6.QtGui.QAction("Zoom In", self)
        zoom_in_action.triggered.connect(self.zoom_in_browser)
        settings_menu.addAction(zoom_in_action)

        zoom_out_action = PySide6.QtGui.QAction("Zoom Out", self)
        zoom_out_action.triggered.connect(self.zoom_out_browser)
        settings_menu.addAction(zoom_out_action)

        if IS_ANDROID:
            # Optional: pin the map panel on the left in tablet landscape.
            self.pin_map_landscape = self.load_pin_map_enabled()
            self.pin_map_action = PySide6.QtGui.QAction(
                "Pin Map Panel (Landscape)", self, checkable=True
            )
            self.pin_map_action.setChecked(bool(self.pin_map_landscape))
            self.pin_map_action.toggled.connect(self.on_pin_map_toggled)
            settings_menu.addAction(self.pin_map_action)

        if IS_ANDROID:
            # Android has no keyboard keybindings: show only the touch pad
            # toggle, directly in Settings, and no Keybindings submenu.
            self.touch_pad_enabled = self.load_touch_pad_enabled()
            self.touch_pad_action = PySide6.QtGui.QAction(
                "On-screen Movement Pad", self, checkable=True
            )
            self.touch_pad_action.setChecked(bool(self.touch_pad_enabled))
            self.touch_pad_action.toggled.connect(self.on_touch_pad_toggled)
            settings_menu.addAction(self.touch_pad_action)
        else:
            # Keybindings Submenu
            keybindings_menu = settings_menu.addMenu("Keybindings")
            self.keybind_wasd_action = PySide6.QtGui.QAction(
                "WASD", self, checkable=True
            )
            self.keybind_wasd_action.triggered.connect(
                lambda: self.toggle_keybind_config(1)
            )

            self.keybind_arrow_action = PySide6.QtGui.QAction(
                "Arrow Keys", self, checkable=True
            )
            self.keybind_arrow_action.triggered.connect(
                lambda: self.toggle_keybind_config(2)
            )

            self.keybind_off_action = PySide6.QtGui.QAction(
                "Off", self, checkable=True
            )
            self.keybind_off_action.triggered.connect(
                lambda: self.toggle_keybind_config(0)
            )

            keybindings_menu.addAction(self.keybind_wasd_action)
            keybindings_menu.addAction(self.keybind_arrow_action)
            keybindings_menu.addAction(self.keybind_off_action)

            # Update checkmark based on current keybind setting
            self.update_keybind_menu()

        # Logging Level Submenu
        log_level_menu = settings_menu.addMenu("Logging Level")
        self.log_level_menu = log_level_menu

        self.log_level_actions = {}

        log_levels = [
            ("DEBUG", logging.DEBUG),
            ("INFO", logging.INFO),
            ("WARNING", logging.WARNING),
            ("ERROR", logging.ERROR),
            ("CRITICAL", logging.CRITICAL),
            ("OFF", logging.CRITICAL + 10),  # OFF = disables all logging
        ]

        for name, level in log_levels:
            action = PySide6.QtGui.QAction(name, self, checkable=True)
            action.triggered.connect(lambda checked, lvl=level: self.set_log_level(lvl))
            log_level_menu.addAction(action)
            self.log_level_actions[level] = action

        self.update_log_level_menu()

        # Tools menu
        tools_menu = menu_bar.addMenu("Tools")

        database_viewer_action = PySide6.QtGui.QAction("Database Viewer", self)
        database_viewer_action.triggered.connect(self.open_database_viewer)
        tools_menu.addAction(database_viewer_action)

        shopping_list_action = PySide6.QtGui.QAction("Shopping List Generator", self)
        shopping_list_action.triggered.connect(self.open_shopping_list_tool)
        tools_menu.addAction(shopping_list_action)

        damage_calculator_action = PySide6.QtGui.QAction("Damage Calculator", self)
        damage_calculator_action.triggered.connect(self.open_damage_calculator_tool)
        tools_menu.addAction(damage_calculator_action)

        power_reference_action = PySide6.QtGui.QAction("Power Reference Tool", self)
        power_reference_action.triggered.connect(self.open_powers_dialog)
        tools_menu.addAction(power_reference_action)

        logs_action = PySide6.QtGui.QAction("View Logs", self)
        logs_action.triggered.connect(self.open_log_viewer)
        tools_menu.addAction(logs_action)

        # Resources
        resources_menu = menu_bar.addMenu("Resources")

        avitd_action = PySide6.QtGui.QAction("AVITD", self)
        avitd_action.triggered.connect(
            lambda: open_external_url("https://aviewinthedark.net/")
        )
        resources_menu.addAction(avitd_action)

        rb_wiki_action = PySide6.QtGui.QAction("RB Wiki", self)
        rb_wiki_action.triggered.connect(
            lambda: open_external_url("https://ravenblack.city/")
        )
        resources_menu.addAction(rb_wiki_action)

        # Help menu
        help_menu = menu_bar.addMenu("Help")

        faq_action = PySide6.QtGui.QAction("FAQ", self)
        faq_action.triggered.connect(
            lambda: open_external_url("https://quiz.ravenblack.net/faq.pl")
        )
        help_menu.addAction(faq_action)

        how_to_play_action = PySide6.QtGui.QAction("How to Play", self)
        how_to_play_action.triggered.connect(
            lambda: open_external_url("https://quiz.ravenblack.net/bloodhowto.html")
        )
        help_menu.addAction(how_to_play_action)

        about_action = PySide6.QtGui.QAction("About", self)
        about_action.triggered.connect(self.show_about_dialog)
        help_menu.addAction(about_action)

        credits_action = PySide6.QtGui.QAction("Credits", self)
        credits_action.triggered.connect(self.show_credits_dialog)
        help_menu.addAction(credits_action)

        report_issue_action = PySide6.QtGui.QAction("Report an Issue", self)
        report_issue_action.triggered.connect(
            lambda: open_external_url("https://github.com/JELollis/RBC-Map/issues/new")
        )
        help_menu.addAction(report_issue_action)

        view_help_action = PySide6.QtGui.QAction("View Help", self)
        view_help_action.setShortcut(PySide6.QtGui.QKeySequence("F1"))
        view_help_action.triggered.connect(self.open_help_file)
        help_menu.addAction(view_help_action)

    def zoom_in_browser(self):
        """Zoom in on the web page displayed in the QWebEngineView."""
        self.website_frame.setZoomFactor(self.website_frame.zoomFactor() + 0.1)
        self.update_web_nav_lines()

    def zoom_out_browser(self):
        """Zoom out on the web page displayed in the QWebEngineView."""
        self.website_frame.setZoomFactor(self.website_frame.zoomFactor() - 0.1)
        self.update_web_nav_lines()

    # -----------------------
    # Error Logging
    # -----------------------

    def _android_nav_icon(self, forward: bool) -> PySide6.QtGui.QIcon:
        """Draw a light Back/Forward arrow in the current theme text color."""
        size = 30
        pixmap = PySide6.QtGui.QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        color = getattr(self, "color_mappings", {}).get("text_color")
        if not isinstance(color, PySide6.QtGui.QColor) or not color.isValid():
            color = PySide6.QtGui.QColor("#dddddd")
        painter = PySide6.QtGui.QPainter(pixmap)
        painter.setRenderHint(PySide6.QtGui.QPainter.RenderHint.Antialiasing)
        pen = PySide6.QtGui.QPen(color, 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if forward:
            painter.drawLine(6, 15, 24, 15)
            painter.drawLine(17, 8, 24, 15)
            painter.drawLine(24, 15, 17, 22)
        else:
            painter.drawLine(24, 15, 6, 15)
            painter.drawLine(13, 8, 6, 15)
            painter.drawLine(6, 15, 13, 22)
        painter.end()
        return PySide6.QtGui.QIcon(pixmap)

    def _refresh_android_nav_icons(self) -> None:
        """Re-draw the Android Back/Forward arrows after a theme change."""
        if not IS_ANDROID:
            return
        if getattr(self, "back_button", None) is not None:
            self.back_button.setIcon(self._android_nav_icon(False))
        if getattr(self, "forward_button", None) is not None:
            self.forward_button.setIcon(self._android_nav_icon(True))

    @staticmethod
    def _copy_menu_actions(target: QMenu, source: QMenu) -> None:
        """Copy the actions of a menu bar menu into a popup QMenu."""
        for action in source.actions():
            submenu = action.menu()
            if submenu is not None:
                child = QMenu(action.text(), target)
                RBCCommunityMap._copy_menu_actions(child, submenu)
                target.addMenu(child)
            elif action.isSeparator():
                target.addSeparator()
            else:
                target.addAction(action)

    def _build_mobile_menu(self) -> QMenu:
        """Build the Android popup menu from the hidden menu bar."""
        menu = QMenu(self)
        for bar_action in self.menuBar().actions():
            source = bar_action.menu()
            if source is None:
                continue
            submenu = QMenu(bar_action.text(), menu)
            self._copy_menu_actions(submenu, source)
            menu.addMenu(submenu)
        return menu

    def show_mobile_menu(self) -> None:
        """Android: open the app menu below the toolbar Menu button."""
        menu = self._build_mobile_menu()
        self._mobile_menu = menu
        button = getattr(self, "mobile_menu_button", None)
        if button is not None:
            menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
        else:
            menu.popup(self.cursor().pos())

    def _android_tablet_landscape_geometry(self) -> bool:
        """True on a large Android screen in landscape (pin setting ignored)."""
        if not IS_ANDROID:
            return False
        width, height = self.width(), self.height()
        return width > height and self._android_large_screen()

    def _reset_mobile_map_width(self) -> None:
        """Let the map panel fill its container again."""
        if not hasattr(self, "mobile_map_scroll"):
            return
        self.mobile_map_scroll.setMinimumWidth(0)
        self.mobile_map_scroll.setWidgetResizable(True)
        self.mobile_map_scroll.setAlignment(Qt.AlignmentFlag(0))
        frame = getattr(self, "left_frame", None)
        if frame is not None:
            frame.setMinimumWidth(0)
            frame.setMaximumWidth(16777215)
            frame.setMinimumHeight(0)
            frame.setMaximumHeight(16777215)

    def toggle_mobile_map(self):
        """Android: switch between the game page and the map panel."""
        if not hasattr(self, "mobile_splitter"):
            return
        if getattr(self, "_mobile_docked", False):
            # Tablet landscape: both pages are always visible.
            return
        if self._mobile_map_visible:
            self._mobile_map_visible = False
            self._mobile_compact_map = False
            self._reset_mobile_map_width()
            self._apply_map_panel_compact(False)
            self.mobile_map_scroll.setVisible(False)
            self.mobile_webview_container.setVisible(True)
            self.mobile_map_button.setText("GPS")
            QTimer.singleShot(0, self._update_navigation_sizes)
        else:
            self._mobile_map_visible = True
            # Tablet landscape: the full-screen map page uses the same narrow,
            # compact column as the pinned panel (no scrolling).
            self._mobile_compact_map = self._android_tablet_landscape_geometry()
            self._apply_map_panel_compact(self._mobile_compact_map)
            if not self._mobile_compact_map:
                self._reset_mobile_map_width()
            self.mobile_map_scroll.setVisible(True)
            self.mobile_webview_container.setVisible(False)
            self.mobile_map_scroll.verticalScrollBar().setValue(0)
            self.mobile_map_button.setText("Game")
            # Layout the map page first, then fit the map to the full width.
            QTimer.singleShot(0, self._update_navigation_sizes)
            QTimer.singleShot(120, self._update_navigation_sizes)
            self.update_minimap()

    def setup_console_logging(self):
        """
        Set up console logging within the web engine view by connecting the web channel
        to handle JavaScript console messages.
        """
        self.web_channel = QWebChannel(self.website_frame.page())
        self.website_frame.page().setWebChannel(self.web_channel)
        self.web_channel.registerObject("qtHandler", self)

    def inject_console_logging(self):
        """
        Inject JavaScript into the web page to capture console logs and send them to
        PyQt,
        enabling logging of JavaScript console messages within the Python application.
        """
        script = """
            (function() {
                var console_log = console.log;
                console.log = function(message) {
                    console_log(message);
                    if (typeof qtHandler !== 'undefined' &&
                    qtHandler.handleConsoleMessage) {
                        qtHandler.handleConsoleMessage(message);
                    }
                };
            })();
        """
        self.website_frame.page().runJavaScript(script)

    # -----------------------
    # Menu Control Items
    # -----------------------

    @staticmethod
    def get_default_screenshot_path(suffix: str) -> str:
        """Build a timestamped screenshot path with the supplied suffix."""
        pictures_dir = os.path.join(os.path.expanduser("~"), "Pictures", "RBC Map")
        os.makedirs(pictures_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        default_filename = f"{timestamp}_{suffix}.png"
        return os.path.join(pictures_dir, default_filename)

    def save_webpage_screenshot(self):
        """
        Save the current webpage as a screenshot to Pictures/RBC Map with a timestamped
        filename.
        """
        default_path = self.get_default_screenshot_path("webpage")
        file_name, _ = QFileDialog.getSaveFileName(
            self,
            "Save Webpage Screenshot",
            default_path,
            "PNG Files (*.png);;All Files (*)",
        )
        if file_name:
            self.website_frame.grab().save(file_name)

    def save_app_screenshot(self):
        """
        Save the current application window as a screenshot to Pictures/RBC Map with a
        timestamped filename.
        """
        default_path = self.get_default_screenshot_path("app")
        file_name, _ = QFileDialog.getSaveFileName(
            self,
            "Save App Screenshot",
            default_path,
            "PNG Files (*.png);;All Files (*)",
        )
        if file_name:
            self.grab().save(file_name)

    def open_shopping_list_tool(self):
        """
        Opens the ShoppingListTool, using the currently selected character from
        character_list.
        If no character is selected, it displays an error message.
        """
        # Get the currently selected character from the QListWidget (character_list)
        current_item = self.character_list.currentItem()

        if current_item:
            character_name = current_item.text()
        else:
            # Show an error message if no character is selected
            QMessageBox.warning(
                self,
                "No Character Selected",
                "Please select a character from the list.",
            )
            return

        # Open the ShoppingListTool with the selected character and unified database
        # path
        self.shopping_list_tool = ShoppingListTool(
            character_name,
            DB_PATH,
            parent=self,
            color_mappings=self.color_mappings,
        )
        self.shopping_list_tool.show()

    def open_damage_calculator_tool(self):
        """
        Opens the Damage Calculator dialog within RBCCommunityMap.
        """
        # Initialize the DamageCalculator dialog with the SQLite database connection
        connection = sqlite3.connect(DB_PATH)
        damage_calculator = DamageCalculator(
            connection, parent=self, color_mappings=self.color_mappings
        )

        # Set the default selection in the combobox to 'No Charisma'
        damage_calculator.charisma_dropdown.setCurrentIndex(
            0
        )  # Index 0 corresponds to 'No Charisma'

        # Show the DamageCalculator dialog as a modal
        damage_calculator.exec()

        # Close the database connection after use
        connection.close()

    def display_shopping_list(self, shopping_list):
        """
        Display the shopping list in a dialog.
        """
        shopping_list_text = "\n".join(
            f"{entry['shop']} - {entry['item']} - "
            f"{entry['quantity']}x - {entry['total_cost']} coins"
                for entry in shopping_list
        )
        total_cost = sum(entry["total_cost"] for entry in shopping_list)
        shopping_list_text += f"\n\nTotal Coins - {total_cost}"
        # noinspection PyArgumentList
        QMessageBox.information(
            self, "Damage Calculator Shopping List", shopping_list_text
        )

    def open_powers_dialog(self):
        """
        Opens the Powers Dialog and ensures character coordinates are passed correctly.
        """
        powers_dialog = PowersDialog(
            self, self.character_x, self.character_y, DB_PATH
        )  # Ensure correct parameters
        powers_dialog.exec()

    def open_css_customization_dialog(self):
        """Open the CSS customization dialog."""
        dialog = CSSCustomizationDialog(self)
        dialog.exec()

    def update_log_level_menu(self) -> None:
        """
        Update the check state of log level actions based on current level from DB.
        """
        current_level = get_logging_level_from_db()
        for level, action in self.log_level_actions.items():
            action.setChecked(level == current_level)

    def set_log_level(self, level: int) -> None:
        """
        Set the log level and persist it in the database.
        """
        try:
            save_logging_level_to_db(level)

            logger = logging.getLogger()
            logger.setLevel(level)
            for handler in logger.handlers:
                handler.setLevel(
                    level
                )  # <- This ensures file logging follows new level

            self.update_log_level_menu()
            logging.info(f"Log level set to {logging.getLevelName(level)}")

        except Exception as e:
            logging.error(f"Failed to set log level: {e}")

    def open_help_file(self):
        """
        Open the appropriate help file depending on the OS.
        - Windows: .chm file
        - macOS/Linux: .html file
        """
        help_dir = APP_DIR / "docs" / "help"
        windows = platform.system() == "Windows"
        filename = "RBC Community Map Help.chm" if windows else "RBC_Map_Help.html"
        help_path = help_dir / filename
        if not help_path.is_file():
            QMessageBox.warning(
                self, "Help File Missing", f"Could not find help file:\n{help_path}"
            )
        elif windows:
            os.startfile(str(help_path))
        else:
            webbrowser.open(help_path.as_uri())

    # -----------------------
    # Character Management
    # -----------------------

    def load_characters(self):
        """Populate the character list from stored accounts."""
        connection = None
        try:
            connection = sqlite3.connect(DB_PATH)
            cursor = connection.cursor()
            cursor.execute("SELECT id, name, password FROM characters")
            character_data = cursor.fetchall()
            self.characters = [
                {
                    "id": char_id,
                    "name": name,
                    "password": load_character_secret(connection, char_id, password),
                }
                for char_id, name, password in character_data
            ]
            vacuum_migrated_secrets(connection)

            self.character_list.clear()
            for character in self.characters:
                item = QListWidgetItem(character["name"])
                item.setData(Qt.ItemDataRole.UserRole, character["id"])  # 🔥 Attach ID!
                self.character_list.addItem(item)

            logging.debug(
                f"Loaded {len(self.characters)} characters from the database."
            )
            if not self.characters:
                logging.warning("No characters found in the database.")
                self.selected_character = None

        except sqlite3.Error as e:
            logging.error(f"Failed to load characters from database: {e}")
            QMessageBox.critical(self, "Error", f"Failed to load characters: {e}")
            self.characters = []
            self.selected_character = None
        finally:
            if connection:
                connection.close()

    def save_characters(self):
        """Persist the current character list."""
        connection = None
        try:
            connection = sqlite3.connect(DB_PATH)
            cursor = connection.cursor()
            for character in self.characters:
                if character.get("password"):
                    stored_password = store_character_secret(
                        character["id"], character["password"]
                    )
                    cursor.execute(
                        "UPDATE characters SET name = ?, password = ? WHERE id = ?",
                        (character["name"], stored_password, character["id"]),
                    )
                else:
                    # Preserve the legacy value when the keyring is unavailable;
                    # never turn an unknown credential into NULL during a save.
                    cursor.execute(
                        "UPDATE characters SET name = ? WHERE id = ?",
                        (character["name"], character["id"]),
                    )
            connection.commit()
            logging.debug("Characters saved successfully.")
        except CredentialStoreError as e:
            logging.error(f"Failed to save character credentials: {e}")
            QMessageBox.critical(self, "Credential Storage Error", str(e))
        except sqlite3.Error as e:
            logging.error(f"Failed to save characters to database: {e}")
            QMessageBox.critical(self, "Error", f"Failed to save characters: {e}")
        finally:
            if connection:
                connection.close()

    def on_character_selected(self, item):
        """
        Handle character selection: set the selected character, load cookie,
        and trigger login + destination load after webview reload.
        """
        character_name = item.text()
        selected_character = next(
            (char for char in self.characters if char["name"] == character_name), None
        )

        if selected_character is None:
            logging.error(f"Character selection failed: {character_name}")
            return

        logging.debug(f"Selected character: {character_name}")
        self.selected_character = selected_character

        # Ensure character has ID
        if "id" not in selected_character:
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT id FROM characters WHERE name = ?", (character_name,)
                    )
                    row = cursor.fetchone()
                    if row:
                        selected_character["id"] = row[0]
            except sqlite3.Error as e:
                logging.error(
                    f"Failed to retrieve character ID for '{character_name}': {e}"
                )
                return

        # Final ID check before proceeding
        character_id = selected_character.get("id")
        if not isinstance(character_id, int) or not character_id:
            logging.error(f"Character '{character_name}' has no valid ID.")
            return

        # Mark destination and login to be handled on next page load
        self.pending_character_id_for_map = character_id
        self._queue_password_login(character_name)
        self.save_last_active_character(character_id)
        self.load_last_destination_for_character(character_id)
        self.update_minimap()

        # Inject cookie and trigger page reload
        self.switch_to_character(character_name)

    def switch_to_character(self, character_name: str) -> None:
        """
        Switch to the selected character by loading its saved IP cookie into the
        WebEngine.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT c.active_cookie, k.name, k.domain, k.path, k.value
                    FROM characters c
                    JOIN cookies k ON c.active_cookie = k.id
                    WHERE c.name = ?
                """,
                    (character_name,),
                )
                row = cursor.fetchone()

                if not row:
                    logging.error(
                        f"No saved login cookie found for character '{character_name}'."
                    )
                    self._pending_cookie_character = None
                    self._pending_cookie_request_id = None
                    self._queue_password_login(character_name)
                    self.website_frame.setUrl(
                        QUrl("https://quiz.ravenblack.net/blood.pl?action=logout")
                    )
                    return

                cookie_id, cookie_name, cookie_domain, cookie_path, stored_value = row
                cookie_value = load_cookie_secret(
                    conn,
                    cookie_id,
                    cookie_name,
                    cookie_domain,
                    cookie_path,
                    stored_value,
                )
                if cookie_value is None:
                    logging.error(
                        "No credential-store value found for cookie ID %s", cookie_id
                    )
                    self._pending_cookie_character = None
                    self._pending_cookie_request_id = None
                    self._queue_password_login(character_name)
                    self.website_frame.setUrl(
                        QUrl("https://quiz.ravenblack.net/blood.pl?action=logout")
                    )
                    return

                ip_cookie = QNetworkCookie(b"ip", cookie_value.encode())
                ip_cookie.setDomain("quiz.ravenblack.net")
                ip_cookie.setPath("/")
                ip_cookie.setExpirationDate(QDateTime.currentDateTime().addDays(30))

                self.pending_login = False
                self._pending_login_character = None
                self._login_retry_count = 0
                self._login_request_id += 1
                self._pending_cookie_character = character_name
                self._pending_cookie_request_id = self._login_request_id
                self.cookie_store.setCookie(
                    ip_cookie, QUrl("https://quiz.ravenblack.net")
                )
                logging.debug(
                    f"Injected saved 'ip' cookie ID {cookie_id} for {character_name}."
                )

                # Reload page after injecting cookie
                self.website_frame.setUrl(QUrl("https://quiz.ravenblack.net/blood.pl"))

        except (CredentialStoreError, sqlite3.Error) as e:
            logging.error(f"Failed to switch character '{character_name}': {e}")

    def _handle_cookie_login_page(
        self, request_id: int, character_name: str, is_login_form: bool
    ) -> None:
        """Fall back to password login when a saved cookie was rejected."""
        if (
                request_id != self._pending_cookie_request_id
                or character_name != self._pending_cookie_character
        ):
            return

        self._pending_cookie_character = None
        self._pending_cookie_request_id = None
        if is_login_form:
            logging.info(
                "Saved cookie was rejected for '%s'; using password login",
                character_name,
            )
            self._queue_password_login(character_name)
            self.login_selected_character()

    def _queue_password_login(self, character_name: str) -> None:
        """Queue a password login and invalidate all earlier async attempts."""
        self._login_request_id += 1
        self.pending_login = True
        self._pending_login_character = character_name
        self._login_retry_count = 0
        self._pending_cookie_character = None
        self._pending_cookie_request_id = None

    def login_selected_character(self, request_id=None) -> None:
        """Autofill and submit the RavenBlack login form for the selected character.

        Injects a small JavaScript snippet into the loaded page that populates the
        username/password fields and submits the login form. Values are embedded
        with ``json.dumps`` so a name or password cannot break out of the JS string
        literals. No-ops safely when auto-login is disabled, no character is
        selected, or the webview is not ready.
        """
        try:
            # Default to True so a missing attribute doesn't silently disable login.
            if not getattr(self, "auto_login_enabled", True):
                logging.info("Auto-login disabled; skipping login injection.")
                return

            if not getattr(self, "pending_login", False):
                logging.debug("No pending password login; skipping login injection.")
                return

            if request_id is not None and request_id != self._login_request_id:
                logging.debug("Ignoring stale auto-login request %s", request_id)
                return

            if not getattr(self, "selected_character", None):
                logging.debug("No selected character; skipping login.")
                return

            if (
                    not hasattr(self, "website_frame")
                    or not self.website_frame
                    or not self.website_frame.page()
            ):
                logging.debug("website_frame not ready; skipping login.")
                return

            logging.debug("Logging in selected character via JS injection...")

            name = self.selected_character.get("name")
            password = self.selected_character.get("password")

            if not name or not password:
                logging.debug(
                    "Selected character missing name/password; skipping login."
                )
                return

            pending_name = getattr(self, "_pending_login_character", None)
            if self.pending_login and pending_name and pending_name != name:
                logging.debug(
                    "Ignoring stale auto-login request for '%s'", pending_name
                )
                return

            # Embed credentials via json.dumps so they are always valid, escaped
            # JS string literals (guards against quotes/backslashes in the values).
            import json

            js = f"""
            (function() {{
                try {{
                    const u = {json.dumps(name)};
                    const p = {json.dumps(password)};
                    const login = {LOGIN_FORM_FINDER_JS};
                    if (!login) return "Login fields not found";
                    const {{form, user, pass}} = login;
                    user.value = u;
                    pass.value = p;
                    form.submit();
                    return "Login submitted";
                }} catch (e) {{
                    return "Login JS error: " + e;
                }}
            }})();
            """
            request_id = self._login_request_id

            def handle_login_result(result):
                """Handle the result of the browser login script."""
                # noinspection PyTypeChecker
                if request_id != self._login_request_id:
                    logging.debug(
                        "Ignoring stale auto-login result for request %s", request_id
                    )
                    return
                if not self.pending_login or self._pending_login_character != name:
                    logging.debug(
                        "Ignoring auto-login result for inactive character '%s'", name
                    )
                    return
                logging.debug(f"Login result: {result}")
                if result in ("Login submitted", "Login clicked"):
                    self.pending_login = False
                    self._pending_login_character = None
                    self._login_retry_count = 0
                elif self.pending_login and self._login_retry_count < 10:
                    self._login_retry_count += 1

                    def retry_login(pending_request_id=request_id):
                        """Retry the pending login after the delay."""
                        self.login_selected_character(pending_request_id)

                    QTimer.singleShot(500, retry_login)
                elif self.pending_login:
                    logging.warning(
                        "Login form was not ready before the auto-login retry limit"
                    )

            self.website_frame.page().runJavaScript(js, handle_login_result)
        except Exception as e:
            logging.exception(f"login_selected_character failed: {e}")

    def firstrun_character_creation(self):
        """
        Handles the first-run character creation, saving the character credential in the
        OS store,
        initializing default coin values in the coins table, and setting this character
        as the last active.
        Then injects login form to let the server issue a valid IP cookie.
        """
        logging.debug("First-run character creation.")
        dialog = CharacterDialog(self, color_mappings=self.color_mappings)

        if dialog.exec():
            name = dialog.name_edit.text()
            password = dialog.password_edit.text()
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "INSERT INTO characters (name, password) VALUES (?, ?)",
                        (name, password if SQLITE_CREDENTIAL_STORAGE else None),
                    )
                    character_id = cursor.lastrowid
                    if character_id is None:
                        raise sqlite3.IntegrityError("Insert did not return a row ID")
                    store_character_secret(character_id, password)
                    cursor.execute(
                        "INSERT INTO coins (character_id, pocket, bank) VALUES (?, 0, "
                        "0)",
                        (character_id,),
                    )
                    conn.commit()

                    self.save_last_active_character(character_id)

                    # Add to in-memory list and UI
                    character = {"name": name, "password": password, "id": character_id}
                    self.characters.append(character)
                    item = QListWidgetItem(name)
                    item.setData(Qt.ItemDataRole.UserRole, character_id)
                    self.character_list.addItem(item)

                    # Select and login to generate cookie
                    self.selected_character = character
                    self.character_list.setCurrentRow(self.character_list.count() - 1)
                    self._queue_password_login(name)
                    if hasattr(self, "website_frame"):
                        self.website_frame.setUrl(
                            QUrl("https://quiz.ravenblack.net/blood.pl")
                        )

                    logging.debug(
                        f"First-run character '{name}' created and login initiated."
                    )

            except (CredentialStoreError, sqlite3.Error) as e:
                logging.error(f"Failed to create character '{name}': {e}")
                QMessageBox.critical(
                    self, "Credential Storage Error", f"Failed to create character: {e}"
                )
        else:
            if IS_ANDROID:
                logging.info(
                    "Character creation cancelled; continuing without a character."
                )
            else:
                sys.exit("No characters added. Exiting the application.")

    def add_new_character(self):
        """
        Add a new character, logout current user, log in new character.
        """
        logging.debug("Adding a new character.")
        dialog = CharacterDialog(
            self, color_mappings=self.color_mappings
        )

        if not dialog.exec():
            return  # User canceled or closed

        name = dialog.name_edit.text().strip()
        password = dialog.password_edit.text().strip()

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO characters (name, password) VALUES (?, ?)",
                    (name, password if SQLITE_CREDENTIAL_STORAGE else None),
                )
                character_id = cursor.lastrowid
                if character_id is None:
                    raise sqlite3.IntegrityError("Insert did not return a row ID")
                store_character_secret(character_id, password)
                cursor.execute(
                    "INSERT INTO coins (character_id, pocket, bank) VALUES (?, 0, 0)",
                    (character_id,),
                )
                conn.commit()

                character = {"id": character_id, "name": name, "password": password}
                self.characters.append(character)
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, character_id)
                self.character_list.addItem(item)

                self.selected_character = character
                self.character_list.setCurrentRow(self.character_list.count() - 1)
                self.save_last_active_character(character_id)
                self.pending_character_id_for_map = character_id
                self._queue_password_login(name)
                self.destination = None

                logging.debug(
                    f"New character '{name}' added and "
                    "selected. Logging out current user..."
                )

                # 🚪 Force logout and prepare for JS login
                self.website_frame.setUrl(
                    QUrl("https://quiz.ravenblack.net/blood.pl?action=logout")
                )
                # Redraw after starting logout so a redraw failure cannot strand the old
                # session.
                self.update_minimap()

                # The load-finished handler retries until the login form is ready.

        except (CredentialStoreError, sqlite3.Error) as e:
            logging.error(f"Failed to add character '{name}': {e}")
            QMessageBox.critical(
                self, "Credential Storage Error", f"Failed to add character: {e}"
            )

    def modify_character(self):
        """
        Modify the selected character's details, with validation to prevent blank
        name/password.
        """
        current_item = self.character_list.currentItem()
        if not current_item:
            logging.warning("No character selected for modification.")
            return

        name = current_item.text()
        character = next(
            (char for char in self.characters if char["name"] == name), None
        )
        if not character:
            logging.warning(f"Character '{name}' not found for modification.")
            return

        logging.debug(f"Modifying character: {name}")
        dialog = CharacterDialog(
            self, character, color_mappings=self.color_mappings
        )

        if not dialog.exec():
            return  # User canceled

        new_name = dialog.name_edit.text().strip()
        new_password = dialog.password_edit.text().strip()

        if not new_name or not new_password:
            QMessageBox.warning(
                self, "Validation Error", "Character name and password cannot be empty."
            )
            return  # 🚨 Do not proceed if fields are blank

        old_password = None
        secret_changed = False
        password_changed = new_password != character.get("password")
        active_cookie_id = None
        try:
            if not SQLITE_CREDENTIAL_STORAGE:
                old_password = get_secret(
                    CHARACTER_SECRET_NAMESPACE, character_secret_id(character["id"])
                )
            # Lock the database before changing the keyring so a failed write
            # cannot leave the keyring ahead of the committed character row.
            with sqlite3.connect(DB_PATH, timeout=10) as conn:
                conn.execute("BEGIN IMMEDIATE")
                active_cookie_row = conn.execute(
                    "SELECT active_cookie FROM characters WHERE id = ?",
                    (character["id"],),
                ).fetchone()
                active_cookie_id = active_cookie_row[0] if active_cookie_row else None
                stored_password = store_character_secret(character["id"], new_password)
                secret_changed = not SQLITE_CREDENTIAL_STORAGE
                conn.execute(
                    """
                    UPDATE characters SET name = ?, password = ?,
                        active_cookie = CASE WHEN ? THEN NULL ELSE active_cookie END
                    WHERE id = ?
                """,
                    (new_name, stored_password, password_changed, character["id"]),
                )
                if (
                        SQLITE_CREDENTIAL_STORAGE
                        and password_changed
                        and active_cookie_id is not None
                ):
                    conn.execute(
                        "UPDATE cookies SET value = NULL WHERE id = ?",
                        (active_cookie_id,),
                    )
                conn.commit()

            if (
                    password_changed
                    and active_cookie_id is not None
                    and not SQLITE_CREDENTIAL_STORAGE
            ):
                try:
                    delete_secret(
                        COOKIE_SECRET_NAMESPACE,
                        cookie_secret_id(int(active_cookie_id or 0)),
                    )
                except CredentialStoreError as cleanup_error:
                    logging.warning(
                        "Password changed for '%s', but old cookie cleanup failed: %s",
                        new_name,
                        cleanup_error,
                    )

            # Update in-memory character and UI
            character["name"] = new_name
            character["password"] = new_password
            self.selected_character = character
            current_item.setText(new_name)

            logging.debug(f"Character '{new_name}' modified successfully.")

        except (CredentialStoreError, sqlite3.Error) as e:
            if secret_changed:
                try:
                    if old_password is None:
                        delete_secret(
                            CHARACTER_SECRET_NAMESPACE,
                            character_secret_id(character["id"]),
                        )
                    else:
                        set_secret(
                            CHARACTER_SECRET_NAMESPACE,
                            character_secret_id(character["id"]),
                            old_password,
                        )
                except CredentialStoreError as restore_error:
                    logging.error(
                        "Failed to restore character %s password after rejected edit: "
                        "%s",
                        character["id"],
                        restore_error,
                    )
            logging.error(f"Failed to modify character '{name}': {e}")
            QMessageBox.critical(
                self, "Credential Storage Error", f"Failed to modify character: {e}"
            )

    def delete_character(self):
        """Delete the selected character from the list."""
        current_item = self.character_list.currentItem()
        if not current_item:
            logging.warning("No character selected for deletion.")
            return

        char_id = current_item.data(Qt.ItemDataRole.UserRole)  # 🔥 Read ID!

        if char_id is None:
            logging.error("Selected character has no ID associated with it.")
            return

        # Delete dependents first so no orphaned rows survive even on schemas
        # where the foreign-key pragma is off (the declared ON DELETE CASCADE
        # only applies when it is enabled).
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                existing = {
                    r[0]
                    for r in cursor.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                for table in (
                        "coins",
                        "destinations",
                        "recent_destinations",
                        "last_active_character",
                ):
                    if table in existing:
                        cursor.execute(
                            f"DELETE FROM {table} WHERE character_id = ?", (char_id,)
                        )
                cursor.execute("DELETE FROM characters WHERE id = ?", (char_id,))
                conn.commit()
                logging.debug(f"Character ID {char_id} deleted from database.")
        except (CredentialStoreError, sqlite3.Error) as e:
            logging.error(f"Failed to delete character ID {char_id} from database: {e}")
            QMessageBox.critical(
                self, "Credential Storage Error", f"Failed to delete character: {e}"
            )
            return

        try:
            if not SQLITE_CREDENTIAL_STORAGE:
                delete_secret(CHARACTER_SECRET_NAMESPACE, character_secret_id(char_id))
        except CredentialStoreError as e:
            logging.warning(
                "Character %s was deleted but its keyring entry remains: %s", char_id, e
            )

        # Then update in-memory list and UI
        self.characters = [char for char in self.characters if char["id"] != char_id]
        self.save_characters()
        self.character_list.takeItem(self.character_list.row(current_item))
        logging.debug(f"Character ID {char_id} deleted from UI.")

    @staticmethod
    def save_last_active_character(character_id):
        """
        Save the last active character's ID to the last_active_character table.
        Ensures that only one entry exists, replacing any previous entry.
        """
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("DELETE FROM last_active_character")
                cursor.execute(
                    "INSERT INTO last_active_character (character_id) VALUES (?)",
                    (character_id,),
                )
                conn.commit()
                logging.debug(
                    f"Last active character set to character_id: {character_id}"
                )
            except sqlite3.Error as e:
                logging.error(f"Failed to save last active character: {e}")

    def load_last_active_character(self):
        """
        Load the last active character from the database by character_id, set the
        selected character,
        inject their cookie, and auto-login them on load.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT character_id FROM last_active_character")
                result = cursor.fetchone()
                if result:
                    character_id = result[0]
                    self.selected_character = next(
                        (
                            char
                            for char in self.characters
                            if char.get("id") == character_id
                        ),
                        None,
                    )

                    if self.selected_character:
                        # Highlight in UI
                        for i in range(self.character_list.count()):
                            if (
                                    self.character_list.item(i).text()
                                    == self.selected_character["name"]
                            ):
                                self.character_list.setCurrentRow(i)
                                break

                        logging.debug(
                            "Last active character loaded and selected: "
                            f"{self.selected_character['name']}"
                        )

                        self.load_last_destination_for_character(character_id)
                        self.update_minimap()

                        # ✅ Inject correct cookie for selected character
                        self.switch_to_character(self.selected_character["name"])

                    else:
                        logging.warning(
                            f"Last active character ID '{character_id}' "
                            "not found in character list."
                        )
                        self.set_default_character()

                else:
                    logging.warning("No last active character found in the database.")
                    self.set_default_character()

        except sqlite3.Error as e:
            logging.error(f"Failed to load last active character from database: {e}")
            self.set_default_character()

    def set_default_character(self):
        """
        Set the first character in the database as the default selected character,
        update the UI, and save it as the last active character.
        """
        if self.characters:
            self.selected_character = self.characters[0]
            self.character_list.setCurrentRow(0)
            logging.debug(
                "No valid last active character; defaulting "
                f"to: {self.selected_character['name']}"
            )
            self.save_last_active_character(self.selected_character["id"])
            self.load_last_destination_for_character(self.selected_character["id"])
            self.update_minimap()
            self._queue_password_login(self.selected_character["name"])
            self.switch_to_character(self.selected_character["name"])
        else:
            self.selected_character = None
            logging.warning("No characters available to set as default.")

    def set_map_destination(
        self,
        character_id: int,
        coords: tuple[int, int],
        *,
        expected_map_generation: int | None = None,
    ) -> bool:
        """Save a destination and refresh the route shown on the main map."""
        statement = """
            INSERT OR REPLACE INTO destinations (character_id, col, row, timestamp)
            VALUES (?, ?, ?, datetime('now'))
        """
        with sqlite3.connect(DB_PATH) as conn:
            if expected_map_generation is None:
                conn.execute(statement, (character_id, *coords))
            else:
                # Match the map writer's lock order: reserve SQLite first,
                # then validate and commit under the map generation lock.
                conn.execute("BEGIN IMMEDIATE")
                with MAP_DATA_LOCK:
                    if (
                            getattr(self, "_move_expiry_refresh_owed", False)
                            or getattr(self, "_map_data_generation", 0)
                            != expected_map_generation
                    ):
                        conn.rollback()
                        return False
                    conn.execute(statement, (character_id, *coords))
                    conn.commit()

        self.selected_route_label = None
        self.manual_route_selection = False
        self.save_to_recent_destinations(character_id, *coords)
        # Show the committed coordinates; a failed reread must not leave the old route.
        self.destination = tuple(coords)
        self.update_minimap()
        logging.info("Set destination for character %s to %s", character_id, coords)
        return True

    def load_last_destination_for_character(self, character_id: int) -> None:
        """Load the last destination from the destinations table."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT col, row FROM destinations WHERE character_id = ? ORDER BY "
                    "id DESC LIMIT 1",
                    (character_id,),
                )
                result = cursor.fetchone()
                if result:
                    col, row = result
                    self.destination = (col, row)
                    logging.info(
                        f"Loaded last destination ({col}, "
                        f"{row}) for character {character_id}"
                    )
                else:
                    self.destination = None
                    logging.info(
                        f"No previous destination for character {character_id}"
                    )

        except sqlite3.Error as e:
            logging.error(f"Failed to load last destination: {e}")

    # -----------------------
    # Web View Handling
    # -----------------------

    def refresh_webview(self):
        """Refresh the webview content."""
        self.website_frame.reload()

    def apply_custom_css(self, css: str | None = None) -> None:
        """
        Apply either the given raw CSS, or load and apply the current profile's CSS from
        the database.

        Args:
            css (str, optional): If provided, apply this CSS directly. If None, fetch
            from the database using the current profile.
        """
        if css is None:
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    css = resolve_css_profile(conn, self.current_css_profile)
            except sqlite3.Error as e:
                logging.error(
                    "Failed to load CSS rules for profile "
                    f"'{self.current_css_profile}': {e}"
                )
                return

            if not css:
                logging.warning(
                    f"No CSS rules found for profile '{self.current_css_profile}'"
                )
                return

        # Inject the CSS as a JSON string literal: backticks, ${...} and
        # backslashes in a theme must not break or execute as page script.
        script = f"""
            var style = document.createElement('style');
            style.type = 'text/css';
            style.textContent = {json.dumps(css)};
            document.head.appendChild(style);
        """
        self.website_frame.page().runJavaScript(script)
        logging.debug("Custom CSS applied.")

    def on_webview_load_finished(self, success):
        """Request the loaded page for the current navigation."""
        if not success:
            logging.error("Failed to load the webpage.")
            QMessageBox.critical(
                self, "Error", "Failed to load the webpage. You may be moving too fast."
            )
            return

        logging.info("Webpage loaded successfully.")
        page = self.website_frame.page()
        navigation = getattr(page, "last_main_frame_navigation", None)
        navigation_id = getattr(page, "main_frame_navigation_id", 0)
        url = page.url()
        trusted = (
            url.scheme().lower() == "https"
            and url.host().lower() == "quiz.ravenblack.net"
            and url.port(-1) in (-1, 443)
        )
        learn = not is_history_navigation(navigation) and trusted
        # Pin the coin update to the character selected when this page loaded,
        # so a switch before the callback can't credit another character.
        selected = (
            self.selected_character
            if isinstance(self.selected_character, dict)
            else None
        )
        character_id = selected.get("id") if selected else None

        def process_loaded_html(html):
            """Process the page only if its navigation is still current."""
            # toHtml is asynchronous: another navigation, even back to the same
            # URL, can replace the document before its callback is delivered.
            if getattr(
                    page,
                    "main_frame_navigation_id",
                    0
            ) != navigation_id or page.url() != url:
                return
            self.process_html(html, learn=learn, character_id=character_id)

        page.toHtml(process_loaded_html)
        css = self.load_current_css()
        self.apply_custom_css(css)
        if IS_ANDROID:
            # Re-apply the touch pad and route overlay once the page is ready.
            QTimer.singleShot(150, self.update_web_nav_lines)
            QTimer.singleShot(600, self.update_web_nav_lines)

        if self._pending_cookie_character:
            request_id = self._pending_cookie_request_id
            character_name = self._pending_cookie_character

            def handle_cookie_login_form(
                is_login_form, login_request_id=request_id,
                login_character_name=character_name
            ) -> None:
                """Pass the browser login-form result to the cookie handler."""
                self._handle_cookie_login_page(
                    login_request_id, login_character_name, bool(is_login_form)
                )

            self.website_frame.page().runJavaScript(
                f"Boolean({LOGIN_FORM_FINDER_JS})",
                handle_cookie_login_form,
            )

        if self.pending_login:
            logging.debug("Logging in selected character via JS injection...")
            self.login_selected_character()
            return

        if self.pending_character_id_for_map:
            logging.debug(
                f"Loading destination for character {self.pending_character_id_for_map}"
            )
            self.load_destination(self.pending_character_id_for_map)
            self.update_minimap()
            self.pending_character_id_for_map = None

    def process_html(self, html, learn: bool = True, character_id=_CURRENT_CHARACTER):
        """
        Process the HTML content of the webview to extract coordinates and coin
        information.

        ``character_id`` is the character selected when the page was requested;
        coin changes are applied only while that character is still selected.
        """
        try:
            # The 3x3 page anchor is one game cell above and left of the
            # player. Drawing coordinates add another cell to the game grid.
            # Larger minimaps can shift their viewport anchor at the city limits.
            x_coord, y_coord = self.extract_coordinates_from_html(html, zoom_level=3)
            if x_coord is not None and y_coord is not None:
                self.character_square = (x_coord + 2, y_coord + 2)
                self.character_x, self.character_y = (
                    (x_coord, y_coord)
                    if self.zoom_level == 3
                    else self.extract_coordinates_from_html(html)
                )
                logging.debug(
                    "Set character coordinates to "
                    f"x={self.character_x}, y={self.character_y}"
                )

                # Update the minimap center based on new coordinates
                self.recenter_minimap()

                # Update compass display and route overlay state
                self.refresh_compass_state()

            # Update coin info. A coin-parsing failure must not skip the
            # location learners below.
            # Only fresh pages update coins. A Back/Forward page is old (even a
            # balance shown on it is out of date), and a zoom re-read is the
            # current page, already counted when it loaded.
            if learn:
                try:
                    self.extract_coins_from_html(html, character_id=character_id)
                except Exception as e:
                    logging.warning(f"Coin update skipped: {e}")
            logging.debug("HTML processed successfully for coordinates and coin count.")

            # Passive location learners (non-blocking). Pages shown again with
            # Back/Forward, and map-only re-reads such as zoom, are not learned
            # from, so they cannot restore a location that has moved since.
            if not learn:
                logging.debug(
                    "Location learning skipped (history page or map-only re-read)"
                )
            else:
                try:
                    self.learn_buildings_from_html(html)
                except Exception as e:
                    # Never break the page flow if learning fails
                    logging.warning(f"Auto-learn skipped due to error: {e}")
                try:
                    self.learn_locations_from_barman_tips(html)
                except Exception as e:
                    logging.warning(f"Barman tip learning skipped due to error: {e}")
                try:
                    self.learn_guild_from_arrival(html)
                except Exception as e:
                    logging.warning(f"Guild arrival learning skipped due to error: {e}")

        except Exception as e:
            logging.error(f"Unexpected error in process_html: {e}")

    def refresh_compass_state(self):
        """Recompute routes and refresh the displayed directions."""
        if not self.destination:
            self.ap_direction_label.setText("Compass: None")
            self.selected_route_label = None
            self.selected_route_description = None
            self.selected_route_path = None
            self.manual_route_selection = False
            if hasattr(self, "compass_overlay") and self.compass_overlay.isVisible():
                self.compass_overlay.close()
            return

        direct_route, transit_route = self.get_compass_routes()
        selected = self._select_compass_route(direct_route, transit_route)

        self.selected_route_path = selected[2]
        self.selected_route_description = selected[1]
        self.ap_direction_label.setText(f"Compass: {selected[1]}")

        # Ensure overlay updates
        if hasattr(self, "compass_overlay") and self.compass_overlay.isVisible():
            self.compass_overlay.refresh(direct_route, transit_route)

    def _route_selection_key(self):
        """The character and destination a manual route choice belongs to."""
        selected = getattr(self, "selected_character", None)
        character_id = selected.get("id") if isinstance(selected, dict) else None
        destination = tuple(self.destination) if self.destination else None
        return character_id, destination

    def _select_compass_route(self, direct_route, transit_route):
        """Choose a route while distinguishing manual and automatic choices.

        A manual choice holds only for the character and destination it was
        made for; restoring another character's or destination's target goes
        back to the shortest route.
        """
        if (
                self.manual_route_selection
                and getattr(
            self,
            "_manual_route_key",
            None
        ) != self._route_selection_key()
        ):
            self.manual_route_selection = False
        if self.manual_route_selection:
            if self.selected_route_label == "Direct Route":
                return direct_route
            if self.selected_route_label == "Transit Route":
                return transit_route

        selected = (
            direct_route if direct_route[0] <= transit_route[0] else transit_route
        )
        self.selected_route_label = (
            "Direct Route" if selected == direct_route else "Transit Route"
        )
        return selected

    def extract_coordinates_from_html(self, html, zoom_level=None):
        """Return the minimap anchor (x, y) for this page.

        The city-limit adjustments depend on the minimap zoom; pass
        ``zoom_level=3`` to get the zoom-independent value whose ``+ 1`` is the
        player's own cell.
        """
        zoom = self.zoom_level if zoom_level is None else zoom_level

        soup = BeautifulSoup(html, "html.parser")
        # logging.debug("Extracting coordinates from HTML...")

        # Try to extract the intersection label (like "Aardvark and 1st")
        intersect_span = soup.find("span", class_="intersect")
        text = intersect_span.text.strip() if intersect_span else ""
        # logging.debug(f"Intersection label found: {text}")

        # Check for city limits
        city_limit_cells = soup.find_all("td", class_="cityblock")

        # Keep the first value as the anchor, even when it is malformed.
        # A later input belongs to a different square.
        axes: dict[str, list[int | None]] = {"x": [], "y": []}
        for field in soup.select('input[name="x"], input[name="y"]'):
            axis = str(field.get("name"))
            try:
                value = int(str(field.get("value")))
            except ValueError:
                value = None
            axes[axis].append(value)

        first_x = axes["x"][0] if axes["x"] else None
        first_y = axes["y"][0] if axes["y"] else None
        if city_limit_cells:
            last_x = max((x for x in axes["x"] if x is not None), default=None)
            last_y = max((y for y in axes["y"] if y is not None), default=None)
            if zoom == 3:
                if text == "Aardvark and 1st" and len(city_limit_cells) == 5:
                    logging.debug(
                        "Top-left corner detected with full border row: Aardvark and "
                        "1st"
                    )
                    return -1, -1

                if text == "Zestless and 1st" and len(city_limit_cells) == 5:
                    logging.debug("Top-right corner detected: Zestless and 1st")
                    return 198, -1

                if text == "Aardvark and 100th" and len(city_limit_cells) == 5:
                    logging.debug("Bottom-left corner detected: Aardvark and 100th")
                    return -1, 198

                if text == "Zestless and 100th" and len(city_limit_cells) == 5:
                    logging.debug("Bottom-right corner detected: Zestless and 100th")
                    return 198, 198

                # Adjust for Aardvark and NCL
                if (
                        len(city_limit_cells) == 3
                        and first_y == 0
                        and first_x == 0
                        and last_x == 2
                        and last_y == 1
                ):
                    logging.debug("Detected Cell 0,1.")
                    return 0, -1

                # Adjust for WCL and 1st (0,1)
                if len(city_limit_cells) == 3 and first_y == 0 and first_x == 0:
                    logging.debug("Detected Cell 0,1.")
                    return -1, 0

                # Adjust for ON Zestless and 1st (198,1)
                if len(city_limit_cells) == 3 and first_x == 198 and first_y == 0:
                    logging.debug("Detected special case: on Zestless and 1st")
                    return first_x, first_y

                # Adjust for Northern Edge (Y=0)
                if len(city_limit_cells) == 3 and first_y == 0:
                    logging.debug(f"Detected Northern City Limit at y={first_y}")
                    return first_x, -1

                # Adjust for Western Edge (X=0)
                if len(city_limit_cells) == 3 and first_x == 0:
                    logging.debug(f"Detected Western City Limit at x={first_x}")
                    return -1, first_y

                # If no adjustments, return detected values
                return first_x, first_y

            if zoom == 5:
                if text == "Aardvark and 1st" and len(city_limit_cells) == 5:
                    logging.debug(
                        "Top-left corner detected with full border row: Aardvark and "
                        "1st"
                    )
                    return -2, -2

                if text == "Zestless and 1st" and len(city_limit_cells) == 5:
                    logging.debug("Top-right corner detected: Zestless and 1st")
                    return 197, -2

                if text == "Aardvark and 100th" and len(city_limit_cells) == 5:
                    logging.debug("Bottom-left corner detected: Aardvark and 100th")
                    return -2, 197

                if text == "Zestless and 100th" and len(city_limit_cells) == 5:
                    logging.debug("Bottom-right corner detected: Zestless and 100th")
                    return 197, 197

                # Adjust for Aardvark and NCL (1,0)
                if (
                        len(city_limit_cells) == 3
                        and first_y == 0
                        and first_x == 0
                        and last_x == 2
                        and last_y == 1
                ):
                    logging.debug("Detected Cell 1,0.")
                    return -1, -2

                # Adjust for WCL and 1st (0,1)
                if len(city_limit_cells) == 3 and first_y == 0 and first_x == 0:
                    logging.debug("Detected Cell 0,1.")
                    return -2, -1

                if first_x is None or first_y is None:
                    return None, None

                if len(city_limit_cells) == 3 and first_x == 198 and first_y == 0:
                    logging.debug("Detected special case: on Zestless and 1st")
                    return first_x - 1, first_y - 1

                # Adjust for Northern Edge (Y=0)
                if len(city_limit_cells) == 3 and first_y == 0:
                    logging.debug(f"Detected Northern City Limit at y={first_y}")
                    return first_x - 1, -2

                # Adjust for Western Edge (X=0)
                if len(city_limit_cells) == 3 and first_x == 0:
                    logging.debug(f"Detected Western City Limit at x={first_x}")
                    return -2, first_y - 1

                return first_x - 1, first_y - 1

            if zoom == 7:
                if text == "Aardvark and 1st" and len(city_limit_cells) == 5:
                    logging.debug(
                        "Top-left corner detected with full border row: Aardvark and "
                        "1st"
                    )
                    return -3, -3

                if text == "Zestless and 1st" and len(city_limit_cells) == 5:
                    logging.debug("Top-right corner detected: Zestless and 1st")
                    return 196, -3

                if text == "Aardvark and 100th" and len(city_limit_cells) == 5:
                    logging.debug("Bottom-left corner detected: Aardvark and 100th")
                    return -3, 196

                if text == "Zestless and 100th" and len(city_limit_cells) == 5:
                    logging.debug("Bottom-right corner detected: Zestless and 100th")
                    return 196, 196

                # Adjust for Aardvark and NCL (1,0)
                if (
                        len(city_limit_cells) == 3
                        and first_y == 0
                        and first_x == 0
                        and last_x == 2
                        and last_y == 1
                ):
                    logging.debug("Detected Cell 1,0.")
                    return -2, -3

                # Adjust for WCL and 1st (0,1)
                if len(city_limit_cells) == 3 and first_y == 0 and first_x == 0:
                    logging.debug("Detected Cell 0,1.")
                    return -3, -2

                if first_x is None or first_y is None:
                    return None, None

                if len(city_limit_cells) == 3 and first_x == 198 and first_y == 0:
                    logging.debug("Detected special case: on Zestless and 1st")
                    return first_x - 2, first_y - 2

                # Adjust for Northern Edge (Y=0)
                if len(city_limit_cells) == 3 and first_y == 0:
                    logging.debug(f"Detected Northern City Limit at y={first_y}")
                    return first_x - 2, -3

                # Adjust for Western Edge (X=0)
                if len(city_limit_cells) == 3 and first_x == 0:
                    logging.debug(f"Detected Western City Limit at x={first_x}")
                    return -3, first_y - 2

                return first_x - 2, first_y - 2

        logging.debug(f"Safe Fallback: x={first_x}, y={first_y}")
        return first_x, first_y

    def extract_coins_from_html(self, html, character_id: Any = _CURRENT_CHARACTER):
        """
        Extract bank coins, pocket coins, and handle coin-related actions such as
        deposits,
        withdrawals, transit handling, and coins gained from hunting or stealing.

        Args:
            html (str): The HTML content of a freshly loaded page (the parser
                skips Back/Forward pages and zoom re-reads).
            character_id: Character to credit, defaulting to the current selection.

        A pocket balance shown on the page is authoritative: when one is
        present, event amounts on the same page are not applied on top of it.

        This method searches for bank balance, deposits, withdrawals, hunting, robbing,
        receiving,
        and transit coin actions in the HTML content, updating both bank and pocket
        coins in the
        SQLite database based on character_id.

        ``character_id`` is the character the page was loaded for. When the
        selection has changed since then, or no character was selected when it
        loaded, the page's coins don't belong to the current character and
        nothing is written. Omitted, the current selection is used.
        """
        current_id = self.selected_character["id"]
        if character_id is _CURRENT_CHARACTER:
            character_id = current_id
        elif not isinstance(character_id, int) or character_id != current_id:
            logging.info(
                "Coin update skipped: the character changed after the page loaded"
            )
            return
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            updates = []

            bank_match = re.search(
                r"Welcome to Omnibank. Your account has (\d+) coins in it.", html
            )
            if bank_match:
                bank_coins = int(bank_match.group(1))
                logging.info(f"Bank coins found: {bank_coins}")
                updates.append((
                    "UPDATE coins SET bank = ? WHERE character_id = ?",
                    (bank_coins, character_id),
                ))

            pocket_match = re.search(r"You have (\d+) coins", html) or re.search(
                r"Money: (\d+) coins", html
            )
            if pocket_match:
                pocket_coins = int(pocket_match.group(1))
                logging.info(f"Pocket coins found: {pocket_coins}")
                updates.append((
                    "UPDATE coins SET pocket = ? WHERE character_id = ?",
                    (pocket_coins, character_id),
                ))

            # Pocket changes from events on this page; applied at the end only if
            # the page shows no pocket balance of its own.
            pocket_events = []

            deposit_match = re.search(r"You deposit (\d+) coins.", html)
            if deposit_match:
                deposit_coins = int(deposit_match.group(1))
                logging.info(f"Deposit found: {deposit_coins} coins")
                pocket_events.append((
                    "UPDATE coins SET pocket = pocket - ? WHERE character_id = ?",
                    (deposit_coins, character_id),
                ))

            withdraw_match = re.search(r"You withdraw (\d+) coins.", html)
            if withdraw_match:
                withdraw_coins = int(withdraw_match.group(1))
                logging.info(f"Withdrawal found: {withdraw_coins} coins")
                pocket_events.append((
                    "UPDATE coins SET pocket = pocket + ? WHERE character_id = ?",
                    (withdraw_coins, character_id),
                ))

            transit_match = re.search(
                r"It costs 5 coins to ride. You have (\d+).", html
            )
            if transit_match:
                coins_in_pocket = int(transit_match.group(1))
                logging.info(
                    f"Transit found: Pocket coins updated to {coins_in_pocket}"
                )
                updates.append((
                    "UPDATE coins SET pocket = ? WHERE character_id = ?",
                    (coins_in_pocket, character_id),
                ))

            actions = {
                "hunter": r"You drink the hunter\'s blood.*You also found (\d+) coins",
                "paladin": (
                    r"You drink the paladin\'s blood.*"
                    r"You also found (\d+) coins"
                ),
                "human": r"You drink the human\'s blood.*You also found (\d+) coins",
                "bag_of_coins": r"The bag contained (\d+) coins",
                "robbing": r"You stole (\d+) coins from (\w+)",
                "silver_suitcase": r"The suitcase contained (\d+) coins",
                "given_coins": r"(\w+) gave you (\d+) coins",
                "getting_robbed": r"(\w+) stole (\d+) coins from you",
            }

            # In "<name> gave you N coins" and "<name> stole N coins from you"
            # the first group is the vampire's name; the amount is group 2.
            amount_group = {"given_coins": 2, "getting_robbed": 2}
            # Every event line counts: an idle player can be robbed (or given
            # coins) several times before the next page, which lists each one.
            for action, pattern in actions.items():
                for match in re.finditer(pattern, html):
                    coin_count = int(match.group(amount_group.get(action, 1)))
                    if action == "getting_robbed":
                        vamp_name = match.group(1)
                        pocket_events.append((
                            "UPDATE coins SET pocket = pocket - ? WHERE "
                            "character_id = ?",
                            (coin_count, character_id),
                        ))
                        logging.info(f"Lost {coin_count} coins to {vamp_name}.")
                    else:
                        pocket_events.append((
                            "UPDATE coins SET pocket = pocket + ? WHERE "
                            "character_id = ?",
                            (coin_count, character_id),
                        ))
                        logging.info(f"Gained {coin_count} coins from {action}.")

            if not (pocket_match or transit_match):
                updates.extend(pocket_events)  # a shown balance already includes them

            for query, params in updates:
                cursor.execute(query, params)
            conn.commit()
            logging.info(f"Updated coins for character ID {character_id}.")

    def switch_css_profile(self, profile_name: str) -> None:
        """Apply the selected stylesheet and remember the profile."""
        self.current_css_profile = profile_name
        self.apply_custom_css()
        # Minimap colors and the whole-app theme follow the active CSS.
        self.apply_minimap_colors_from_css()
        self.apply_ui_theme_from_css()
        self.apply_theme()
        try:
            if self.character_x is not None and self.character_y is not None:
                self.update_minimap()
        except Exception as e:
            logging.debug(f"Minimap redraw after CSS switch skipped: {e}")
        logging.info(f"Switched to profile: {profile_name} and applied CSS")

    def learn_buildings_from_html(self, html: str) -> None:
        """Learn buildings visible on the game page and share them.

        Each building's map location is resolved from the RBC grid itself (the
        hidden ``move`` form's x/y in the building's cell) rather than a text
        label - the cell a building sits in carries no coordinate text. The
        cell you are standing in has no move form, so it resolves from the
        already-parsed character position (see ``_building_game_coord``). The
        game x/y is mapped to a street name via the ``columns``/``rows`` tables.

        Every building found is upserted locally (idempotent, so it re-adds a
        row deleted from the DB) and queued for reporting once per session. This
        lets the shared files gain anything they are missing. The server dedups
        by location on its side, routing movers -> locations.json and non-movers
        -> community_buildings.json.
        """
        soup = BeautifulSoup(html, "html.parser")
        selector = ",".join(f"span.{cls}" for cls in BUILDING_CLASS_MAP.keys())
        if not selector:
            return

        # game coordinate -> street name (inverse of the columns/rows tables)
        inv_cols = canonical_street_names_by_coordinate(self.columns or {})
        inv_rows = canonical_street_names_by_coordinate(self.rows or {})
        if not inv_cols or not inv_rows:
            return

        items = []
        for el in soup.select(selector):
            cls = next(
                (c for c in (el.get("class") or []) if c in BUILDING_CLASS_MAP), None
            )
            if not cls:
                continue

            gx, gy = self._building_game_coord(el)
            if gx is None or gy is None:
                continue
            col = inv_cols.get(gx)
            row = inv_rows.get(gy)
            if not col or not row:
                continue

            name = self._building_display_name(cls, el)
            if not name:
                continue

            # These fixed POIs are curated locally and must not be learned as
            # ordinary shops/lairs or reported as crowdsourced locations.
            if self._is_curated_poi(cls, name, el):
                continue

            items.append({"cls": cls, "name": name, "col": col, "row": row})

        if not items:
            return

        pending_reports = []
        queued_sigs = set()
        map_data_changed = False
        try:
            # Runs on every page load: close the connection explicitly instead
            # of leaving it to garbage collection (``with conn`` only commits).
            conn = sqlite3.connect(DB_PATH)
            try:
                with conn:
                    cur = conn.cursor()
                    for it in items:
                        # Idempotent local add/update (re-adds a manually deleted row).
                        if self._upsert_building(
                                cur, it["cls"], it["name"], it["col"], it["row"]
                        ):
                            map_data_changed = True
                        # Report each building once per session so the shared files
                        # gain anything they lack; the server dedups by location.
                        # Signatures are marked only after the commit below
                        # succeeds, so a rolled-back write is reported on the
                        # next sighting instead of being suppressed for the
                        # rest of the session.
                        sig = (it["cls"], it["name"], f"{it['col']}|{it['row']}")
                        if sig not in self._seen_buildings and sig not in queued_sigs:
                            queued_sigs.add(sig)
                            pending_reports.append(it)
            finally:
                conn.close()
            logging.debug(f"Auto-learned {len(items)} building(s) from page.")
        except Exception as e:
            logging.warning(f"Auto-learn DB step failed: {e}")
            return

        # Only share once the local write succeeded; batched + off-thread.
        if pending_reports:
            self._mark_reported(pending_reports)
            self._flush_reports(pending_reports)

        # The learner runs after the page parser has already loaded the current
        # map dictionaries. Reload them now so a newly visited location appears
        # on the minimap during this session, without requiring Update Data or a
        # restart. Reporting is deliberately flushed first so a map-refresh
        # failure cannot suppress a valid discovery report.
        if map_data_changed:
            try:
                reloaded = self.refresh_map_data_from_db() is not False
            except Exception as e:
                logging.warning(f"Auto-learn map refresh skipped: {e}")
                reloaded = False
            if not reloaded:
                self._owe_map_reload()

    def _building_game_coord(self, el) -> tuple[int | None, int | None]:
        """Return the RBC game (x, y) of the cell a building span sits in.

        A cell you can move to carries a hidden ``move`` form with its x/y; the
        cell you are standing in has none, so it resolves to the already-parsed
        character position (``character_x``/``character_y`` + 1 reaches the cell
        center - the same convention the minimap uses).
        """
        td = el
        while td is not None and getattr(td, "name", None) != "td":
            td = td.parent
        if td is not None:
            xi = td.find("input", {"name": "x"})
            yi = td.find("input", {"name": "y"})

            def _as_int(node):
                v = node.get("value") if node is not None else None
                if v is None:
                    return None
                text = str(v)
                return int(text) if text.lstrip("-").isdigit() else None

            gx, gy = _as_int(xi), _as_int(yi)
            if gx is not None and gy is not None:
                return gx, gy
        # No move form -> the player's current cell.
        if self.character_x is not None and self.character_y is not None:
            return self.character_x + 1, self.character_y + 1
        return None, None

    # Some kinds render a generic on-map label; map it to the canonical DB name.
    _BUILDING_NAME_OVERRIDES = {"bank": "OmniBank"}

    def _building_display_name(self, cls: str, el) -> str:
        """Canonical building name: a fixed override for generic labels
        (e.g. bank shows ``$ BANK $`` but is stored as ``OmniBank``), otherwise
        the span's own text/title, normalized."""
        override = self._BUILDING_NAME_OVERRIDES.get(cls)
        if override:
            return override
        # Keep the page's own spacing: joining text pieces with a space turned
        # a name split around an apostrophe into "D 'dary Manor" (AUD-059).
        # Line breaks still separate words.
        for br in el.find_all("br"):
            br.replace_with(" ")
        raw = re.sub(r"\s+", " ", el.get_text("")).strip() or (el.get("title") or "")
        if cls == "transit":
            raw = re.sub(r"\s+Station\s*$", "", raw, flags=re.IGNORECASE)
        return self.normalize_building_name(raw)

    def normalize_building_name(self, s: str) -> str:
        """Strip surrounding whitespace and resolve known aliases."""
        s = (s or "").strip()
        s = re.sub(r"\s+", " ", s)
        s = s.replace("’", "'").replace("`", "'")
        # Apply the nickname->canonical mapping when the app provides one.
        if hasattr(self, "_nickname_to_canon"):
            try:
                return self._nickname_to_canon(s)
            except (TypeError, ValueError):
                pass
        return s

    _CURATED_POI_NAME_MARKERS = (
        "kindred hospital",
        "cloister of secrets",
        "requiem of hades",
    )

    def _is_curated_poi(self, cls: str, name: str, el) -> bool:
        """Return whether a visible fixed POI should remain locally curated."""
        low = (name or "").lower()
        if any(marker in low for marker in self._CURATED_POI_NAME_MARKERS):
            return True
        if cls == "shop":
            try:
                return "nomove" in str(el).lower()
            except (TypeError, ValueError):
                return False
        return False

    def _upsert_building(
        self, cur: sqlite3.Cursor, cls: str, name: str, col: str, row: str
    ) -> str | None:
        """Insert or update a learned building; return the action taken.

        Returns:
            "inserted" - a new row was created.
            "updated"  - an existing mover's coordinates changed.
            None       - nothing changed.

        Fixtures (banks/taverns/transits/places-of-interest/lairs) are keyed by
        ``(name, column, row)`` and only ever inserted; they do not move. Movers
        (shops/guilds) are keyed by ``name`` and have their coordinates corrected
        whenever the observed location differs from what is stored - this both
        fills a hidden (``NA``) entry and follows a relocation to a new corner.

        The non-``None`` actions are what drive crowdsourced reporting
        (:meth:`_flush_reports`), so this is the single place that decides
        "something worth sharing changed."
        """
        mapping = BUILDING_CLASS_MAP[cls]
        table = mapping["table"]
        name_col = mapping["name_col"]
        if cls == "transit":
            name = re.sub(r"\s+Station\s*$", "", name, flags=re.IGNORECASE).strip()
        name = real_location_name(
            cls, name
        )  # map/feed spellings resolve to the real name
        col = canonical_street_label(col)
        row = canonical_street_label(row)
        if col is None or row is None:
            return None

        if table in (
                "banks",
                "taverns",
                "transits",
                "placesofinterest",
                "userbuildings",
        ):
            if cls == "transit":
                # There is only one transit station per map cell.  Older
                # observations may have stored both "Calliope" and
                # "Calliope Station"; retain one canonical row when a new
                # observation arrives at that cell.
                col_aliases = street_aliases(col)
                row_aliases = street_aliases(row)
                col_marks = ", ".join("?" for _ in col_aliases)
                row_marks = ", ".join("?" for _ in row_aliases)
                cur.execute(
                    f"SELECT ID, {name_col}, `Column`, Row FROM {table} "
                    f"WHERE `Column` IN ({col_marks}) AND "
                    f"Row IN ({row_marks}) ORDER BY ID",
                    [*col_aliases, *row_aliases],
                )
                existing = cur.fetchall()
                if existing:
                    matching = next(
                        (entry for entry in existing if entry[1] == name), None
                    )
                    keep_id = matching[0] if matching else existing[0][0]
                    if (
                            not matching
                            or len(existing) > 1
                            or matching[2] != col
                            or matching[3] != row
                    ):
                        cur.execute(
                            f"UPDATE {table} SET {name_col}=?, "
                            "`Column`=?, Row=? WHERE ID=?",
                            (name, col, row, keep_id),
                        )
                        duplicate_ids = [
                            entry[0] for entry in existing if entry[0] != keep_id
                        ]
                        if duplicate_ids:
                            placeholders = ", ".join("?" for _ in duplicate_ids)
                            cur.execute(
                                f"DELETE FROM {table} WHERE ID IN ({placeholders})",
                                duplicate_ids,
                            )
                        return "updated"
                    return None
            # The same building on this square under another spelling is this
            # building (AUD-059): fixed buildings never get a second row.
            col_aliases = street_aliases(col)
            row_aliases = street_aliases(row)
            cur.execute(
                f"SELECT ID, {name_col}, `Column`, Row FROM {table} "
                f"WHERE `Column` IN ({', '.join('?' for _ in col_aliases)}) "
                f"AND Row IN ({', '.join('?' for _ in row_aliases)}) ORDER BY ID",
                [*col_aliases, *row_aliases],
            )
            key = location_name_key(name)
            matching = next(
                (
                    entry
                    for entry in cur.fetchall()
                    if location_name_key(entry[1]) == key
                ),
                None,
            )
            if matching:
                if matching[2] != col or matching[3] != row:
                    cur.execute(
                        f"UPDATE {table} SET `Column`=?, Row=? WHERE ID=?",
                        (col, row, matching[0]),
                    )
                    return "updated"
                if matching[1] != name and is_listed_real_name(cls, name):
                    # Only a real name replaces a stored spelling; nothing moved.
                    cur.execute(
                        f"UPDATE {table} SET {name_col}=? WHERE ID=?",
                        (name, matching[0]),
                    )
                return None
            cur.execute(
                f"INSERT INTO {table} (`Column`, Row, {name_col}) VALUES (?, ?, ?)",
                (col, row, name),
            )
            logging.debug(f"Inserted {table}: {name} @ {col} & {row}")
            return "inserted"

        if table in ("shops", "guilds"):
            return self._upsert_mover(cur, table, name, col, row)

        return None

    @staticmethod
    def _upsert_mover(
        cur: sqlite3.Cursor, table: str, name: str, col: str, row: str
    ) -> str | None:
        """Insert or move a shop/guild keyed by name; return "inserted", "updated" or
        None.

        Every sighting stamps ``learned_at`` so the location survives a sync
        taken before it and expires at the next move time (AUD-057).
        """
        singular = table[:-1]
        name = real_location_name(
            table, name
        )  # e.g. a hidden guild's or a tip's spelling
        seen_at = utc_now_text()
        cur.execute(f"SELECT `Column`, Row FROM {table} WHERE Name=?", (name,))
        row0 = cur.fetchone()
        if row0 is None:
            cur.execute(
                f"INSERT INTO {table} (Name, `Column`, "
                "Row, learned_at) VALUES (?, ?, ?, ?)",
                (name, col, row, seen_at),
            )
            logging.debug(f"Inserted {singular}: {name} @ {col} & {row}")
            return "inserted"
        existing_col, existing_row = row0
        cur.execute(
            f"UPDATE {table} SET `Column`=?, Row=?, learned_at=? WHERE Name=?",
            (col, row, seen_at, name),
        )
        # Read the schedule after the coordinate write takes the write lock.
        # A fresh sighting follows the feed, even if the coordinates match.
        # With no feed schedule, keep the row deadline already known.
        schedule_key = f"{table}_move_deadline"
        schedule = cur.execute(
            "SELECT setting_value FROM settings WHERE setting_name = ?",
            (schedule_key,),
        ).fetchone()
        if schedule and schedule[0] not in (None, "", "NA"):
            cur.execute(
                f"UPDATE {table} SET next_update = NULL "
                "WHERE Name = ? AND next_update IS NOT NULL",
                (name,),
            )
            if cur.rowcount:
                # The compatibility trigger invalidates the schedule on row
                # deadline writes. Restore it within this same transaction.
                cur.execute(
                    "INSERT OR REPLACE INTO settings (setting_name, setting_value) "
                    "VALUES (?, ?)",
                    (schedule_key, schedule[0]),
                )
        if (existing_col, existing_row) != (col, row):
            logging.debug(f"Updated {singular} coords: {name} -> {col} & {row}")
            return "updated"
        return None

    @staticmethod
    def _known_mover_names(
        cur: sqlite3.Cursor
    ) -> dict[tuple[str, str], list[tuple[str, str]]]:
        """Known shop/guild names grouped by (kind, quote-free folded name).

        Each group lists ``(table, name)`` in ID order. Guild names are seeded at
        startup (``GUILD_NAMES``), so guilds are recognized before the first
        data sync. Spellings that differ only by quotes share a group (see
        AUD-059).
        """
        groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for kind, table in BARMAN_TIP_TABLES:
            cur.execute(f"SELECT Name FROM {table} ORDER BY ID")
            for (name,) in cur.fetchall():
                if not name or name.startswith("Peacekeepers Mission"):
                    continue  # missions are fixed locations, never moved by a tip
                group = groups.setdefault((kind, strip_quotes(name).casefold()), [])
                if all(existing != name for _table, existing in group):
                    group.append((table, name))
        return groups

    @staticmethod
    def _pick_known_name(
        candidates: list[tuple[str, str]], seen_text: str
    ) -> tuple[str, str]:
        """Prefer the spelling (quotes included) that appears in the page text."""
        folded = fold_quotes(seen_text).casefold()
        return next(
            (c for c in candidates if fold_quotes(c[1]).casefold() in folded),
            candidates[0],
        )

    def _apply_learned_mover(
        self,
        cur: sqlite3.Cursor,
        kind: str,
        table: str,
        name: str,
        col: str,
        row: str,
    ) -> tuple[bool, dict | None]:
        """Store a learned shop/guild location; return (map changed, report or None).

        The newest sighting wins, as with page-learned buildings. Pages shown
        again with Back/Forward and map-only re-reads never get here (see
        ``process_html``), so they cannot restore an older location, while a
        shop that really moves back to an earlier spot is still followed.

        The returned report is not marked as sent: the caller marks it with
        ``_mark_reported`` only after the database commit succeeds, so a failed
        write is reported on the next sighting.
        """
        sig = (kind, name, f"{col}|{row}")
        changed = bool(self._upsert_mover(cur, table, name, col, row))
        if sig in self._seen_buildings:
            return changed, None
        return changed, {"cls": kind, "name": name, "col": col, "row": row}

    def _mark_reported(self, reports: list[dict]) -> None:
        """Record committed discoveries so this session reports each one once."""
        for r in reports:
            self._seen_buildings.add((r["cls"], r["name"], f"{r['col']}|{r['row']}"))

    def _release_reports(self, reports: list[dict]) -> None:
        """Let failed or gated-off sends be retried on the next sighting.

        ``_seen_buildings`` doubles as the in-flight set: a signature stays
        while its POST is on the wire and after a successful send, but is
        dropped when nothing was delivered so a later sighting reports it
        again instead of being suppressed for the rest of the session.
        """
        for r in reports:
            self._seen_buildings.discard((
                r["cls"],
                r["name"],
                f"{r['col']}|{r['row']}"
            ))

    def learn_guild_from_arrival(self, html: str) -> None:
        """Learn a guild's location when standing on it (AUD-072).

        Guilds are not drawn as building spans, so the span learner never sees
        them. Standing on one shows "You have come upon a hidden guild!" and the
        guild's name in bold. The guild is in the player's own cell, which maps
        to streets the same way as any building in that cell
        (``character_x/y + 1``). Only known guild names count. The position is
        read from this same page, never from an earlier one.
        """
        match = HIDDEN_GUILD_RE.search(html or "")
        if not match:
            return
        try:
            # Zoom 3 gives the page's own cell at every minimap zoom; the other
            # zooms shift the anchor at the city limits to clamp the viewport.
            x, y = self.extract_coordinates_from_html(html, zoom_level=3)
        except Exception as e:
            logging.debug(f"Hidden guild position unreadable: {e}")
            return
        if x is None or y is None:
            return
        seen = fold_quotes(BeautifulSoup(match["name"], "html.parser").get_text(" "))
        col = canonical_street_names_by_coordinate(self.columns or {}).get(x + 1)
        row = canonical_street_names_by_coordinate(self.rows or {}).get(y + 1)
        if not seen or not col or not row:
            return
        col, row = canonical_street_label(col), canonical_street_label(row)
        if col is None or row is None:
            return

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                candidates = self._known_mover_names(cur).get((
                    "guild",
                    strip_quotes(seen).casefold()
                ))
                if not candidates:
                    logging.debug(
                        "Hidden guild %r is not a known guild; not learned", seen
                    )
                    return
                table, name = self._pick_known_name(candidates, seen)
                map_data_changed, report = self._apply_learned_mover(
                    cur, "guild", table, name, col, row
                )
                conn.commit()
        except sqlite3.Error as e:
            logging.warning(f"Guild arrival learning skipped: {e}")
            return

        if report:
            self._mark_reported([report])
            self._flush_reports([report])
        if map_data_changed:
            try:
                reloaded = self.refresh_map_data_from_db() is not False
            except Exception as e:
                logging.warning(f"Guild arrival map refresh skipped: {e}")
                reloaded = False
            if not reloaded:
                self._owe_map_reload()

    def learn_locations_from_barman_tips(self, html: str) -> None:
        """Learn shop/guild locations from a tavern barman's tip (AUD-058).

        The barman only ever names a shop or guild and the intersection it sits
        beside, for example "The closest shop to here is Checkers Pawn Shop,
        right by Vexation and 16th." or "Travelers Guild 1 is right next to
        Anguish and 71st today." The building sits in the cell south-east of
        that intersection, which is exactly how buildings are stored, so the
        street pair maps straight onto the row's Column/Row.

        Only known shop/guild names are matched (quotes ignored, case folded),
        and both streets must be known, so a misread tip cannot invent a
        building or a street. Updates reuse the page learner's once-per-session
        reporting.
        """
        text = fold_quotes(BeautifulSoup(html, "html.parser").get_text(" "))
        lowered = text.casefold()
        if "right by" not in lowered and "right next to" not in lowered:
            return
        match_text = strip_quotes(text)
        columns = {canonical_street_label(name) for name in (self.columns or {})}
        rows = {canonical_street_label(name) for name in (self.rows or {})}
        if not columns or not rows:
            return

        pending_reports = []
        map_data_changed = False
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                for (kind, _key), candidates in self._known_mover_names(cur).items():
                    match = barman_tip_pattern(candidates[0][1]).search(match_text)
                    if not match:
                        continue
                    col = canonical_street_label(match["col"].strip())
                    row = canonical_street_label(match["row"].strip())
                    if (
                            col is None
                            or row is None
                            or col not in columns
                            or row not in rows
                    ):
                        logging.debug(
                            "Barman tip for %s names unknown streets %r/%r",
                            candidates[0][1],
                            col,
                            row,
                        )
                        continue
                    table, name = self._pick_known_name(candidates, text)
                    changed, report = self._apply_learned_mover(
                        cur, kind, table, name, col, row
                    )
                    map_data_changed = map_data_changed or changed
                    if report:
                        pending_reports.append(report)
                    logging.info("Barman tip: %s %s at %s & %s", kind, name, col, row)
                conn.commit()
        except sqlite3.Error as e:
            logging.warning(f"Barman tip learning skipped: {e}")
            return

        if pending_reports:
            self._mark_reported(pending_reports)
            self._flush_reports(pending_reports)
        if map_data_changed:
            try:
                reloaded = self.refresh_map_data_from_db() is not False
            except Exception as e:
                logging.warning(f"Barman tip map refresh skipped: {e}")
                reloaded = False
            if not reloaded:
                self._owe_map_reload()

    def _report_discovered_location(
        self, cls: str, name: str, col: str, row: str
    ) -> None:
        """Report a single discovered location (convenience wrapper)."""
        self._flush_reports([{"cls": cls, "name": name, "col": col, "row": row}])

    def _flush_reports(self, reports: list[dict]) -> None:
        """Share discovered locations with the bot: off-thread, best-effort.

        Gated by the user's opt-in (``self.location_reporting_enabled``); when
        off, nothing leaves the machine. One POST carries the whole batch from a
        page load. The request runs on a daemon thread so a slow or unreachable
        endpoint never stalls page processing, and any failure is logged (not
        raised) - the location will simply be re-sent the next time it is seen.

        Only building kind/name/coordinates and an anonymous ``client_id`` are
        sent - never position or coins. A character name goes out as
        ``credit`` only while the user has opted in to reporter credit.
        """
        if not reports:
            return
        if not self.location_reporting_enabled:
            # Nothing was sent, so these sightings stay reportable: a later
            # eligible sighting (for example after reporting is turned on)
            # must not find them suppressed for the rest of the session.
            self._release_reports(reports)
            return

        # Snapshot the credit in effect now: none while a save is pending or
        # an opt-out is held, so a later save can't credit this batch.
        settled = self._credit_save_seq == self._credit_applied_seq
        built_choice = (
            self.report_credit_choice
            if settled and not self._credit_opt_out_held
            else (False, "")
        )
        observed_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        payload = {
            "reports": [
                {
                    "kind": r["cls"],
                    "name": r["name"],
                    "column": r["col"],
                    "row": r["row"],
                    "observed_at": observed_at,
                    "client_id": self.client_id,
                    "app_version": VERSION_NUMBER,
                }
                for r in reports
            ]
        }

        def _send() -> None:
            # Check the opt-ins again at send time, so turning reporting or
            # credit off also covers a batch still queued. Credit goes out only
            # if it was on, for the same name, both when the sightings were
            # batched and now (one snapshot of the tuple, CWE-362). The lock
            # covers the check and the POST, so a credit save waits for a
            # request in flight and no request starts with a replaced choice
            # (CWE-367).
            with self._report_send_lock:
                if not self.location_reporting_enabled:
                    self._release_reports(reports)
                    return
                enabled, name = self.report_credit_choice
                # While a credit save is pending (the user may just have
                # opted out), reports go uncredited until it finishes.
                credit_save_settled = (
                    self._credit_save_seq == self._credit_applied_seq
                )
                held_off = self._credit_opt_out_held
                credit = (
                    name
                    if enabled
                       and credit_save_settled
                       and not held_off
                       and (enabled, name) == built_choice
                    else ""
                )
                # A fresh body per send, so nothing shares the batched payload.
                body = {
                    "reports": [
                        {**r, "credit": credit} if credit else dict(r)
                        for r in payload["reports"]
                    ]
                }
                try:
                    resp = requests.post(
                        REPORT_LOCATION_URL, json=body, timeout=REPORT_TIMEOUT
                    )
                    resp.raise_for_status()
                    logging.debug(
                        "Reported %d location(s); server responded %s",
                        len(payload["reports"]),
                        resp.status_code,
                    )
                except requests.HTTPError as e:
                    # A permanent rejection (4xx other than 429) can never
                    # succeed on retry; keep the signatures seen so the
                    # building is not re-POSTed on every page this session.
                    status = e.response.status_code if e.response is not None else None
                    if status is None or status >= 500 or status == 429:
                        self._release_reports(reports)
                    logging.info("Location report rejected (HTTP %s)", status)
                except requests.RequestException as e:
                    self._release_reports(reports)
                    logging.info(
                        "Location report skipped (will retry on next sighting): %s",
                        type(e).__name__,
                    )

        threading.Thread(target=_send, name="location-report", daemon=True).start()

    # -----------------------
    # Minimap Drawing and Update
    # -----------------------

    def _android_map_font_pt(self, pt: int) -> int:
        """Scale minimap text with the full-width Android map."""
        if not IS_ANDROID:
            return pt
        scale = max(1.0, min(3.5, self.minimap_size / 280.0))
        return max(pt, int(round(pt * scale)))

    def draw_minimap(self) -> None:
        """
        Draws the minimap with various features such as special locations and lines to
        nearest locations,
        with cell lines and dynamically scaled text size.

        Use top-left-origin, Y-down screen coordinates: columns/X increase
        right/east and rows/Y increase down/south. Convert map coordinates to
        viewport pixels with x = (column - column_start) * block_size and
        y = (row - row_start) * block_size. Thus (column_start, row_start)
        maps to the minimap's top-left pixel (0, 0); do not invert the Y axis
        as in Cartesian positive-Y-up coordinates. Preserve existing street
        and building offsets when applying these conversions.
        """
        pixmap = PySide6.QtGui.QPixmap(self.minimap_size, self.minimap_size)
        painter = PySide6.QtGui.QPainter(pixmap)
        painter.fillRect(
            0,
            0,
            self.minimap_size,
            self.minimap_size,
            getattr(self, "minimap_background_color", PySide6.QtGui.QColor("#000000")),
        )

        block_size = self.minimap_size // self.zoom_level
        font_size = self._android_map_font_pt(
            max(8, block_size // 4)
        )  # Dynamically adjust font size, with a minimum of 8
        border_size = 1  # Size of the border around each cell

        font = painter.font()
        font.setPointSize(font_size)
        painter.setFont(font)

        logging.debug(
            f"Drawing minimap with column_start={self.column_start}, "
            f"row_start={self.row_start}, "
            f"zoom_level={self.zoom_level}, block_size={block_size}"
        )

        icon_for_style = {
            "bank": "bank",
            "tavern": "tavern",
            "transit": "transit",
            "user_building": "user_building",
            "shop": "shop",
            "guild": "guild",
            "arena": "arena",
            "grave": "graveyard",
            "alchemy": "alchemy",
            "bind": "hall_binding",
            "sever": "hall_severance",
            "placesofinterest": "placesofinterest",
        }

        def draw_label_box(x, y, width, base_height, bg_color, text, label_style=None):
            """
            Draws a building marker. When an icon exists for ``style_key`` the
            cell shows the building artwork with the name as a caption strip;
            otherwise (intersections, or a missing icon) it falls back to the
            classic colored text box.
            """
            icon_key = icon_for_style.get(label_style)
            icon_pixmap = self.map_icons.get(icon_key) if icon_key else None
            if icon_pixmap is not None and not icon_pixmap.isNull():
                # Caption uses a small font and wraps long names onto up to two
                # lines; the icon shrinks to give the caption whatever height it
                # needs (never more than half the cell).
                cfont = painter.font()
                cfont.setPointSize(self._android_map_font_pt(max(4, min(8, width // 8))))
                painter.setFont(cfont)
                fm = PySide6.QtGui.QFontMetrics(cfont)
                line_h = fm.height()
                wrapped = fm.boundingRect(
                    QRect(0, 0, max(1, width - 4), line_h * 2 + 2),
                    Qt.AlignmentFlag.AlignHCenter
                    | Qt.AlignmentFlag.AlignTop
                    | Qt.TextFlag.TextWordWrap,
                    text,
                )
                max_cap = max(line_h + 3, block_size // 2)
                cap_h = max(
                    line_h + 3, min(wrapped.height() + 4, line_h * 2 + 4, max_cap)
                )
                icon_area = max(1, block_size - cap_h)
                scaled = icon_pixmap.scaled(
                    width,
                    icon_area,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(x + (width - scaled.width()) // 2, y, scaled)
                cap_y = y + block_size - cap_h
                painter.fillRect(QRect(x, cap_y, width, cap_h), bg_color)
                painter.setPen(
                    self.minimap_border_colors.get(
                        label_style, PySide6.QtGui.QColor("white")
                    )
                )
                painter.drawRect(QRect(x, cap_y, width, cap_h))
                painter.setPen(
                    self.minimap_text_colors.get(
                        label_style, PySide6.QtGui.QColor("white")
                    )
                )
                painter.drawText(
                    QRect(x + 1, cap_y + 1, max(1, width - 2), cap_h - 2),
                    Qt.AlignmentFlag.AlignHCenter
                    | Qt.AlignmentFlag.AlignVCenter
                    | Qt.TextFlag.TextWordWrap,
                    text,
                )
                return
            # Set font based on zoom level
            label_font = painter.font()
            if self.zoom_level == 3:
                label_font.setPointSize(self._android_map_font_pt(max(4, min(8, width // 4))))
            elif self.zoom_level == 5:
                label_font.setPointSize(self._android_map_font_pt(max(4, min(7, width // 5))))
            elif self.zoom_level == 7:
                label_font.setPointSize(self._android_map_font_pt(max(4, min(6, width // 6))))
            painter.setFont(label_font)

            # Calculate actual wrapped height using boundingRect
            label_font_metrics = PySide6.QtGui.QFontMetrics(label_font)
            if self.zoom_level >= 5:
                # Use a dummy bounding rect to get actual wrapped height
                wrapped_rect = label_font_metrics.boundingRect(
                    QRect(0, 0, width, 1000),
                    Qt.AlignmentFlag.AlignHCenter
                    | Qt.AlignmentFlag.AlignTop
                    | Qt.TextFlag.TextWordWrap,
                    text,
                )
                max_height = base_height
                label_box_height = min(wrapped_rect.height() + 4, max_height)
            else:
                label_box_height = base_height

            # Draw background
            painter.fillRect(QRect(x, y, width, label_box_height), bg_color)

            # Match the corresponding game CSS label colors where available.
            painter.setPen(
                self.minimap_border_colors.get(
                    label_style,
                    PySide6.QtGui.QColor("white")
                )
            )
            painter.drawRect(QRect(x, y, width, label_box_height))

            # Draw text
            text_rect = QRect(x, y, width, label_box_height)
            painter.setPen(
                self.minimap_text_colors.get(label_style, PySide6.QtGui.QColor("white"))
            )

            if self.zoom_level >= 5:
                painter.drawText(
                    text_rect,
                    Qt.AlignmentFlag.AlignHCenter
                    | Qt.AlignmentFlag.AlignTop
                    | Qt.TextFlag.TextWordWrap,
                    text,
                )
            else:
                painter.drawText(
                    text_rect,
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                    text,
                )

        # Draw the grid
        canonical_columns = canonical_street_names_by_coordinate(self.columns)
        canonical_rows = canonical_street_names_by_coordinate(self.rows)
        for i in range(self.zoom_level):
            for j in range(self.zoom_level):
                column_index = self.column_start + j
                row_index = self.row_start + i

                x0, y0 = j * block_size, i * block_size
                logging.debug(
                    f"Drawing grid cell at column_index={column_index}, "
                    f"row_index={row_index}, "
                    f"x0={x0}, y0={y0}"
                )

                # Draw the cell background
                painter.setPen(PySide6.QtGui.QColor("white"))
                painter.drawRect(
                    x0, y0, block_size - border_size, block_size - border_size
                )

                # Special location handling
                column_name = canonical_columns.get(column_index)
                row_name = canonical_rows.get(row_index)

                # Draw cell background color to match in-game city grid
                if (
                        column_index < 1
                        or column_index > 200
                        or row_index < 1
                        or row_index > 200
                ):
                    # Map edges (border)
                    rect = QRect(
                        x0 + border_size,
                        y0 + border_size,
                        block_size - 2 * border_size,
                        block_size - 2 * border_size,
                    )
                    texture = self.minimap_texture_pixmaps.get("edge")
                    if texture:
                        painter.drawTiledPixmap(rect, texture)
                    else:
                        painter.fillRect(
                            rect, PySide6.QtGui.QColor(self.color_mappings["edge"])
                        )
                elif column_index % 2 == 0 or row_index % 2 == 0:
                    # If either coordinate is even → Streets (Gray)
                    rect = QRect(
                        x0 + border_size,
                        y0 + border_size,
                        block_size - 2 * border_size,
                        block_size - 2 * border_size,
                    )
                    texture = self.minimap_texture_pixmaps.get("street")
                    if texture:
                        painter.drawTiledPixmap(rect, texture)
                    else:
                        painter.fillRect(
                            rect, PySide6.QtGui.QColor(self.color_mappings["street"])
                        )
                else:
                    # Both coordinates odd → City Blocks (Black)
                    rect = QRect(
                        x0 + border_size,
                        y0 + border_size,
                        block_size - 2 * border_size,
                        block_size - 2 * border_size,
                    )
                    texture = self.minimap_texture_pixmaps.get("alley")
                    if texture:
                        painter.drawTiledPixmap(rect, texture)
                    else:
                        painter.fillRect(
                            rect, PySide6.QtGui.QColor(self.color_mappings["alley"])
                        )

                if column_name and row_name:
                    label_text = f"{column_name} & {row_name}"
                    label_height = block_size // 3  # Set label height
                    draw_label_box(
                        x0 + 2,
                        y0 + 2,
                        block_size - 4,
                        label_height,
                        self.color_mappings["intersect"],
                        label_text,
                        "intersect",
                    )

        # Draw special locations (banks with correct offsets)
        for bank_key in self.banks_coordinates.keys():
            if " & " in bank_key:
                col_name, row_name = bank_key.split(" & ")
                col = self.columns.get(col_name, 0)
                row = self.rows.get(row_name, 0)

                # noinspection PyNonOverlappingComparison
                if col is not None and row is not None:
                    adjusted_column_index = col + 1
                    adjusted_row_index = row + 1

                    # Dynamically determine label height based on zoom
                    if self.zoom_level >= 5:
                        font = painter.font()
                        font.setPointSize(
                            self._android_map_font_pt(max(4, min(7, block_size // 5)))
                            if self.zoom_level == 5
                            else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                        )
                        font_metrics = PySide6.QtGui.QFontMetrics(font)
                        line_height = font_metrics.lineSpacing()
                        label_height = min(line_height * 2 + 4, block_size)
                    else:
                        label_height = block_size // 3

                    draw_label_box(
                        (adjusted_column_index - self.column_start) * block_size,
                        (adjusted_row_index - self.row_start) * block_size,
                        block_size,
                        label_height,
                        self.color_mappings["bank"],
                        "BANK",
                        "bank",
                    )
            else:
                logging.warning(f"Skipping invalid bank_key format: {bank_key}")

        # Draw other locations without the offset
        for name, (column_index, row_index) in self.taverns_coordinates.items():
            if column_index is not None and row_index is not None:
                if self.zoom_level >= 5:
                    font = painter.font()
                    font.setPointSize(
                        self._android_map_font_pt(max(4, min(7, block_size // 5)))
                        if self.zoom_level == 5
                        else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                    )
                    font_metrics = PySide6.QtGui.QFontMetrics(font)
                    line_height = font_metrics.lineSpacing()
                    label_height = min(line_height * 2 + 4, block_size)
                else:
                    label_height = block_size // 3
                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height,
                    self.color_mappings["tavern"],
                    name,
                    "tavern",
                )

        for name, (column_index, row_index) in self.transits_coordinates.items():
            if column_index is not None and row_index is not None:
                if self.zoom_level >= 5:
                    font = painter.font()
                    font.setPointSize(
                        self._android_map_font_pt(max(4, min(7, block_size // 5)))
                        if self.zoom_level == 5
                        else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                    )
                    font_metrics = PySide6.QtGui.QFontMetrics(font)
                    line_height = font_metrics.lineSpacing()
                    label_height = min(line_height * 2 + 4, block_size)
                else:
                    label_height = block_size // 3
                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height,
                    self.color_mappings["transit"],
                    name,
                    "transit",
                )

        for name, (column_index, row_index) in self.user_buildings_coordinates.items():
            if column_index is not None and row_index is not None:
                if self.zoom_level >= 5:
                    font = painter.font()
                    font.setPointSize(
                        self._android_map_font_pt(max(4, min(7, block_size // 5)))
                        if self.zoom_level == 5
                        else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                    )
                    font_metrics = PySide6.QtGui.QFontMetrics(font)
                    line_height = font_metrics.lineSpacing()
                    label_height = min(line_height * 2 + 4, block_size)
                else:
                    label_height = block_size // 3
                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height,
                    self.color_mappings["user_building"],
                    name,
                    "user_building",
                )

        for name, (column_index, row_index) in self.shops_coordinates.items():
            if column_index is not None and row_index is not None:
                if self.zoom_level >= 5:
                    font = painter.font()
                    font.setPointSize(
                        self._android_map_font_pt(max(4, min(7, block_size // 5)))
                        if self.zoom_level == 5
                        else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                    )
                    font_metrics = PySide6.QtGui.QFontMetrics(font)
                    line_height = font_metrics.lineSpacing()
                    label_height = min(line_height * 2 + 4, block_size)
                else:
                    label_height = block_size // 3
                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height,
                    self.color_mappings["shop"],
                    name,
                    "shop",
                )

        for name, (column_index, row_index) in self.guilds_coordinates.items():
            if column_index is not None and row_index is not None:
                if self.zoom_level >= 5:
                    font = painter.font()
                    font.setPointSize(
                        self._android_map_font_pt(max(4, min(7, block_size // 5)))
                        if self.zoom_level == 5
                        else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                    )
                    font_metrics = PySide6.QtGui.QFontMetrics(font)
                    line_height = font_metrics.lineSpacing()
                    label_height = min(line_height * 2 + 4, block_size)
                else:
                    label_height = block_size // 3
                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height,
                    self.color_mappings["guild"],
                    name,
                    "guild",
                )

        for name, (
                column_index,
                row_index,
        ) in self.places_of_interest_coordinates.items():
            if column_index is not None and row_index is not None:
                style_key = self._poi_style_key(name)
                color = self.color_mappings.get(
                    style_key, self.color_mappings["placesofinterest"]
                )

                logging.debug(f"Drawing {name} with color {color.name()}")

                if self.zoom_level >= 5:
                    font = painter.font()
                    font.setPointSize(
                        self._android_map_font_pt(max(4, min(7, block_size // 5)))
                        if self.zoom_level == 5
                        else self._android_map_font_pt(max(4, min(6, block_size // 6)))
                    )
                    font_metrics = PySide6.QtGui.QFontMetrics(font)
                    line_height = font_metrics.lineSpacing()
                    label_height = min(line_height * 2 + 4, block_size)
                else:
                    label_height = block_size // 3

                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height,
                    color,
                    name,
                    style_key,
                )

            # The character's square; the viewport only places the drawing.
            current_x, current_y = self._route_start()

            # Find and draw lines to nearest locations
            nearest_tavern = self.find_nearest_tavern(current_x, current_y)
            nearest_bank = self.find_nearest_bank(current_x, current_y)
            nearest_transit = self.find_nearest_transit(current_x, current_y)

            # Draw nearest tavern line
            if nearest_tavern:
                nearest_tavern_coords = nearest_tavern[0][1]
                painter.setPen(
                    PySide6.QtGui.QPen(
                        self.minimap_route_colors.get(
                            "tavern", PySide6.QtGui.QColor("orange")
                        ),
                        3,
                    )
                )
                painter.drawLine(
                    (current_x - self.column_start) * block_size + block_size // 2,
                    (current_y - self.row_start) * block_size + block_size // 2,
                    (nearest_tavern_coords[0] - self.column_start) * block_size
                    + block_size // 2,
                    (nearest_tavern_coords[1] - self.row_start) * block_size
                    + block_size // 2,
                )

            # Draw nearest bank line
            if nearest_bank:
                nearest_bank_coords = nearest_bank  # Already a (col, row) tuple
                painter.setPen(
                    PySide6.QtGui.QPen(
                        self.minimap_route_colors.get(
                            "bank", PySide6.QtGui.QColor("blue")
                        ),
                        3,
                    )
                )
                painter.drawLine(
                    (current_x - self.column_start) * block_size + block_size // 2,
                    (current_y - self.row_start) * block_size + block_size // 2,
                    (nearest_bank_coords[0] + 1 - self.column_start) * block_size
                    + block_size // 2,
                    (nearest_bank_coords[1] + 1 - self.row_start) * block_size
                    + block_size // 2,
                )

            # Draw nearest transit line
            if nearest_transit:
                nearest_transit_coords = nearest_transit[0][1]
                painter.setPen(
                    PySide6.QtGui.QPen(
                        self.minimap_route_colors.get(
                            "transit", PySide6.QtGui.QColor("red")
                        ),
                        3,
                    )
                )
                painter.drawLine(
                    (current_x - self.column_start) * block_size + block_size // 2,
                    (current_y - self.row_start) * block_size + block_size // 2,
                    (nearest_transit_coords[0] - self.column_start) * block_size
                    + block_size // 2,
                    (nearest_transit_coords[1] - self.row_start) * block_size
                    + block_size // 2,
                )

            # Draw selected compass route (green for direct)
            if (
                    self.destination is not None
                    and self.selected_route_label == "Direct Route"
                    and self.selected_route_path
                    and len(self.selected_route_path) >= 2
            ):
                logging.debug(
                    f"Drawing direct route from {self.selected_route_path[0]} "
                    f"to {self.selected_route_path[-1]}"
                )
                painter.setPen(
                    PySide6.QtGui.QPen(
                        self.minimap_route_colors.get(
                            "direct", PySide6.QtGui.QColor("green")
                        ),
                        3,
                    )
                )
                painter.drawLine(
                    (current_x - self.column_start) * block_size + block_size // 2,
                    (current_y - self.row_start) * block_size + block_size // 2,
                    (self.destination[0] - self.column_start) * block_size
                    + block_size // 2,
                    (self.destination[1] - self.row_start) * block_size
                    + block_size // 2,
                )

            # Draw selected compass route (purple for transit)
            if (
                    self.destination is not None
                    and self.selected_route_label == "Transit Route"
                    and self.selected_route_path
                    and len(self.selected_route_path) >= 2
            ):
                logging.debug(f"Transit route path: {self.selected_route_path}")
                painter.setPen(
                    PySide6.QtGui.QPen(
                        self.minimap_route_colors.get(
                            "transit_route", PySide6.QtGui.QColor(170, 0, 170)
                        ),
                        3,
                    )
                )

                # Current player position (the viewport only places the drawing)
                current_x, current_y = self._route_start()
                dest_x, dest_y = self.destination
                logging.debug(f"Player position: ({current_x}, {current_y})")
                logging.debug(f"Destination: ({dest_x}, {dest_y})")

                # Find nearest transits
                nearest_transit_to_player = self.find_nearest_transit(
                    current_x, current_y
                )
                nearest_transit_to_dest = self.find_nearest_transit(dest_x, dest_y)
                logging.debug(f"Nearest transit to player: {nearest_transit_to_player}")
                logging.debug(
                    f"Nearest transit to destination: {nearest_transit_to_dest}"
                )

                # Check if same transit station
                same_transit = False
                if nearest_transit_to_player and nearest_transit_to_dest:
                    same_transit = (
                        nearest_transit_to_player[0][1] == nearest_transit_to_dest[0][1]
                    )

                if same_transit:
                    logging.debug(
                        "Player and destination share same transit. Drawing direct "
                        "purple route."
                    )
                    px1 = (current_x - self.column_start) * block_size + block_size // 2
                    py1 = (current_y - self.row_start) * block_size + block_size // 2
                    px2 = (dest_x - self.column_start) * block_size + block_size // 2
                    py2 = (dest_y - self.row_start) * block_size + block_size // 2
                    painter.drawLine(px1, py1, px2, py2)

                else:
                    # Segment 1: Player to nearest transit
                    if nearest_transit_to_player:
                        transit_x, transit_y = nearest_transit_to_player[0][1]
                        px1 = (
                            (
                                    current_x - self.column_start
                            ) * block_size + block_size // 2
                        )
                        py1 = (
                            (
                                    current_y - self.row_start
                            ) * block_size + block_size // 2
                        )
                        px2 = (
                            (
                                    transit_x - self.column_start
                            ) * block_size + block_size // 2
                        )
                        py2 = (
                            (
                                    transit_y - self.row_start
                            ) * block_size + block_size // 2
                        )
                        logging.debug(
                            f"Segment 1 coords: ({px1}, {py1}) to ({px2}, {py2})"
                        )
                        if (
                                not (px1 < 0 and px2 < 0)
                                and not (
                                px1 > self.minimap_size and px2 > self.minimap_size
                        )
                                and not (py1 < 0 and py2 < 0)
                                and not (
                                py1 > self.minimap_size and py2 > self.minimap_size
                        )
                        ):
                            painter.drawLine(px1, py1, px2, py2)
                        else:
                            logging.debug(
                                "Segment 1 skipped: both endpoints off-screen"
                            )

                    # Segment 2: Transit near destination to destination
                    if nearest_transit_to_dest and self.destination:
                        transit_x, transit_y = nearest_transit_to_dest[0][1]
                        px1 = (
                            (
                                    transit_x - self.column_start
                            ) * block_size + block_size // 2
                        )
                        py1 = (
                            (
                                    transit_y - self.row_start
                            ) * block_size + block_size // 2
                        )
                        px2 = (
                            (
                                    dest_x - self.column_start
                            ) * block_size + block_size // 2
                        )
                        py2 = (dest_y - self.row_start) * block_size + block_size // 2
                        logging.debug(
                            f"Segment 2 coords: ({px1}, {py1}) to ({px2}, {py2})"
                        )
                        if (
                                not (px1 < 0 and px2 < 0)
                                and not (
                                px1 > self.minimap_size and px2 > self.minimap_size
                        )
                                and not (py1 < 0 and py2 < 0)
                                and not (
                                py1 > self.minimap_size and py2 > self.minimap_size
                        )
                        ):
                            painter.drawLine(px1, py1, px2, py2)
                        else:
                            logging.debug(
                                "Segment 2 skipped: both endpoints off-screen"
                            )

        painter.end()
        self.minimap_label.setPixmap(pixmap)

    def _web_nav_line_color(self, key: str, default: str) -> str:
        """Return a CSS hex color for a minimap route line."""
        color = getattr(self, "minimap_route_colors", {}).get(key, default)
        qcolor = (
            color
            if isinstance(color, PySide6.QtGui.QColor)
            else PySide6.QtGui.QColor(color)
        )
        return qcolor.name() if qcolor.isValid() else default

    def get_web_nav_lines(self) -> list[dict]:
        """Return the minimap route lines in map coordinates for the game page.

        The same lines the minimap draws (nearest tavern/bank/transit and the
        selected compass route) are sent to the page overlay. Endpoints use
        the map coordinates of ``draw_minimap``; the page script converts them
        to the 3x3 grid cells.
        """
        lines: list[dict] = []
        if getattr(self, "character_square", None) is None:
            return lines

        current_x, current_y = self._route_start()

        def add(key: str, default: str, x1, y1, x2, y2) -> None:
            lines.append(
                {
                    "color": self._web_nav_line_color(key, default),
                    "x1": int(x1),
                    "y1": int(y1),
                    "x2": int(x2),
                    "y2": int(y2),
                }
            )

        nearest_tavern = self.find_nearest_tavern(current_x, current_y)
        if nearest_tavern:
            tavern_x, tavern_y = nearest_tavern[0][1]
            add("tavern", "#ffa500", current_x, current_y, tavern_x, tavern_y)

        nearest_bank = self.find_nearest_bank(current_x, current_y)
        if nearest_bank:
            # Bank coordinates are 0-based; drawing adds one (see draw_minimap).
            add(
                "bank",
                "#0000ff",
                current_x,
                current_y,
                nearest_bank[0] + 1,
                nearest_bank[1] + 1,
            )

        nearest_transit = self.find_nearest_transit(current_x, current_y)
        if nearest_transit:
            transit_x, transit_y = nearest_transit[0][1]
            add(
                "transit",
                "#ff0000",
                current_x,
                current_y,
                transit_x,
                transit_y,
            )

        if (
                self.destination is not None
                and self.selected_route_path
                and len(self.selected_route_path) >= 2
        ):
            dest_x, dest_y = self.destination
            if self.selected_route_label == "Direct Route":
                add(
                    "direct",
                    "#008000",
                    current_x,
                    current_y,
                    dest_x,
                    dest_y,
                )
            elif self.selected_route_label == "Transit Route":
                transit_from = self.find_nearest_transit(current_x, current_y)
                transit_to = self.find_nearest_transit(dest_x, dest_y)
                if transit_from and transit_to:
                    if transit_from[0][1] == transit_to[0][1]:
                        add(
                            "transit_route",
                            "#aa00aa",
                            current_x,
                            current_y,
                            dest_x,
                            dest_y,
                        )
                    else:
                        from_x, from_y = transit_from[0][1]
                        to_x, to_y = transit_to[0][1]
                        add(
                            "transit_route",
                            "#aa00aa",
                            current_x,
                            current_y,
                            from_x,
                            from_y,
                        )
                        add(
                            "transit_route",
                            "#aa00aa",
                            to_x,
                            to_y,
                            dest_x,
                            dest_y,
                        )
        return lines

    def update_web_nav_lines(self) -> None:
        """Draw the minimap route lines over the game grid in the web page."""
        view = getattr(self, "website_frame", None)
        if view is None:
            return
        page = view.page()
        if page is None:
            return
        try:
            payload = {"lines": self.get_web_nav_lines()}
            script = f"({WEB_NAV_LINES_JS})({json.dumps(payload)})"
            page.runJavaScript(script)
        except Exception as exc:
            logging.debug("Nav line overlay skipped: %s", exc)
        if IS_ANDROID:
            try:
                pad_payload = {
                    "enabled": bool(
                        getattr(self, "touch_pad_enabled", False)
                    )
                    and self._android_large_screen()
                }
                pad_script = (
                    f"({ANDROID_TOUCH_PAD_JS})({json.dumps(pad_payload)})"
                )
                page.runJavaScript(pad_script)
            except Exception as exc:
                logging.debug("Touch pad overlay skipped: %s", exc)

    def update_minimap(self):
        """
        Update the minimap.

        Calls draw_minimap and then updates the info frame with any relevant
        information.
        """
        if not self.is_updating_minimap:
            self.is_updating_minimap = True
            try:
                # Recalculate automatic routes as the player moves or learned
                # locations change. Manual overlay selections remain sticky.
                self.refresh_compass_state()

                self.draw_minimap()
                self.update_info_frame()
                # Mirror the route lines on the game page (3x3 grid overlay).
                self.update_web_nav_lines()

                # Only refresh the overlay if it exists AND we're not mid-selection
                if (
                        hasattr(self, "compass_overlay")
                        and self.compass_overlay.isVisible()
                ):
                    if (
                            not self.selected_route_path
                    ):  # ⬅ only re-show if no manual route is selected
                        self.show_compass_overlay()
            finally:
                # A failed redraw must not block every later redraw.
                self.is_updating_minimap = False

    @staticmethod
    def find_nearest_location(x, y, locations):
        """
        Find the nearest location to the given coordinates.

        Args:
            x (int): X coordinate.
            y (int): Y coordinate.
            locations (list): List of location coordinates.

        Returns:
            list: List of distances and corresponding coordinates.
        """
        distances = [(max(abs(lx - x), abs(ly - y)), (lx, ly)) for lx, ly in locations]
        distances.sort()
        return distances

    def find_nearest_tavern(self, x, y):
        """
        Find the nearest tavern to the given coordinates.

        Args:
            x (int): X coordinate.
            y (int): Y coordinate.

        Returns:
            list: List of distances and corresponding coordinates.
        """
        return self.find_nearest_location(x, y, list(self.taverns_coordinates.values()))

    def _resolve_xy_from_labels(self, col_name, row_name):
        """
        Convert street labels to numeric coords using self.columns/self.rows.
        Returns (x, y) where 0 is valid; None means missing.
        """
        x = self.columns.get(col_name) if col_name is not None else None
        y = self.rows.get(row_name) if row_name is not None else None
        return x, y

    def _nearest_from_mapping(
        self, current_x: int, current_y: int, mapping: dict
    ) -> tuple[int, int] | None:
        """
        Shared nearest logic for any mapping like:
          { "A & 1": ("A","1"), ... } or { key: (col_label,row_label), ... }
        Only skips when a coordinate is None; allows 0.
        """
        min_distance = float("inf")
        nearest = None

        for key, pair in mapping.items():
            # Support either ("A","1") values or keys like "A & 1"
            if isinstance(pair, (tuple, list)) and len(pair) == 2:
                col_label, row_label = pair
            elif isinstance(key, str) and " & " in key:
                # Fallback: derive labels from key
                col_label, row_label = [p.strip() for p in key.split(" & ", 1)]
            else:
                # Unrecognized entry; skip
                continue

            x, y = self._resolve_xy_from_labels(col_label, row_label)

            # IMPORTANT: 0 is valid; only skip if truly missing
            if x is None or y is None:
                continue

            d = abs(x - current_x) + abs(y - current_y)
            if d < min_distance:
                min_distance = d
                nearest = (x, y)

        return nearest  # (x, y) or None

    def find_nearest_bank(self, current_x, current_y):
        """
        0-safe nearest bank: treats x=0 or y=0 as valid.
        """
        return self._nearest_from_mapping(current_x, current_y, self.banks_coordinates)

    def find_nearest_transit(self, x, y):
        """
        Find the nearest transit station to the given coordinates.

        Args:
            x (int): X coordinate.
            y (int): Y coordinate.

        Returns:
            list: List of distances and corresponding coordinates.
        """
        return self.find_nearest_location(
            x, y, list(self.transits_coordinates.values())
        )

    def set_destination(self):
        """Open the set destination dialog to select a new destination."""
        dialog = SetDestinationDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Reload the destination from the DB to ensure it's per-character and
            # persisted
            if self.selected_character:
                self.load_last_destination_for_character(self.selected_character["id"])
            self.update_minimap()

    @staticmethod
    def get_current_destination(character_id: int):
        """Retrieve the latest destination for the selected character."""
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT col, row FROM destinations WHERE character_id = ? ORDER BY id "
                "DESC LIMIT 1",
                (character_id,),
            )
            result = cursor.fetchone()
            return (result[0], result[1]) if result else None

    def load_destination(self, character_id: int | None = None) -> None:
        """
        Load the destination for a given character (or selected character if not
        provided).
        """
        if character_id is None:
            if not self.selected_character:
                logging.warning("No character selected; cannot load destination.")
                return
            character_id = self.selected_character.get("id")

        if not character_id:
            logging.warning("Character ID missing; cannot load destination.")
            return

        destination_coords = self.get_current_destination(character_id)
        if destination_coords:
            self.destination = destination_coords
            logging.info(
                f"Loaded destination {self.destination} for character {character_id}"
            )
        else:
            self.destination = None
            logging.info(f"No destination found for character {character_id}")

    # -----------------------
    # Minimap Controls
    # -----------------------

    def zoom_in(self):
        """
        Zoom in the minimap, ensuring the character stays centered.
        """
        if self.zoom_level > 3:
            self.zoom_level -= 2
            self.zoom_level_changed = True
            self.save_zoom_level_to_database()
            # Map-only re-read of the open page: never learn locations from it.
            self.website_frame.page().toHtml(
                lambda html: self.process_html(html, learn=False)
            )

    def zoom_out(self):
        """
        Zoom out the minimap, ensuring the character stays centered.
        """
        if self.zoom_level < 7:
            self.zoom_level += 2
            self.zoom_level_changed = True
            self.save_zoom_level_to_database()
            # Map-only re-read of the open page: never learn locations from it.
            self.website_frame.page().toHtml(
                lambda html: self.process_html(html, learn=False)
            )

    def save_zoom_level_to_database(self):
        """Save the current zoom level to the settings table in the database."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO settings (setting_name, setting_value)
                    VALUES ('minimap_zoom', ?)
                    ON CONFLICT(setting_name) DO UPDATE SET setting_value = ?;
                """,
                    (self.zoom_level, self.zoom_level),
                )
                conn.commit()
                logging.debug(f"Zoom level saved to database: {self.zoom_level}")
        except sqlite3.Error as e:
            logging.error(f"Failed to save zoom level to database: {e}")

    def load_zoom_level_from_database(self):
        """
        Load the saved zoom level from the settings table in the database.
        If no value is found, set it to the default (3).
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                result = cursor.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'minimap_zoom'"
                ).fetchone()
                self.zoom_level = int(result[0]) if result else 3
                logging.debug(f"Zoom level loaded from database: {self.zoom_level}")
        except sqlite3.Error as e:
            self.zoom_level = 3  # Fallback default zoom level
            logging.error(f"Failed to load zoom level from database: {e}")

    def recenter_minimap(self):
        """
        Recenter the minimap so that the character's location is at the center cell,
        including visible but non-traversable areas beyond the traversable range.
        """
        if not hasattr(self, "character_x") or not hasattr(self, "character_y"):
            logging.error("Character position not set. Cannot recenter minimap.")
            return

        logging.debug(
            f"Before recentering: character_x={self.character_x}, "
            f"character_y={self.character_y}"
        )

        # Calculate zoom offset (-1 for 5x5, -2 for 7x7, etc.)
        if self.zoom_level == 3:
            zoom_offset = -1
        elif self.zoom_level == 5:
            zoom_offset = 0
        elif self.zoom_level == 7:
            zoom_offset = 1
        else:
            zoom_offset = -(self.zoom_level // 2)  # Safe fallback
        logging.debug(f"Zoom Level: {self.zoom_level}")
        logging.debug(f"Zoom Offset: {zoom_offset}")
        logging.debug(
            f"Debug: char_y={self.character_y}, "
            f"row_start={self.row_start}, zoom_offset={zoom_offset}"
        )
        logging.debug(
            "Clamping min: "
            f"{min(self.character_y + zoom_offset, 200 - self.zoom_level)}"
        )

        self.column_start = self.character_x - zoom_offset
        self.row_start = self.character_y - zoom_offset

        logging.debug(
            f"Recentered minimap: x={self.character_x}, y={self.character_y}, "
            f"col_start={self.column_start}, row_start={self.row_start}"
        )
        self.update_minimap()

    def go_to_location(self):
        """
        Go to the selected location.
        Adjusts the minimap's starting column and row based on the selected location
        from the combo boxes.
        """
        column_name = self.combo_columns.currentText()
        row_name = self.combo_rows.currentText()

        if column_name in self.columns:
            self.column_start = self.columns[column_name] - self.zoom_level // 2
            logging.debug(
                f"Set column_start to {self.column_start} for column '{column_name}'"
            )
        else:
            logging.error(f"Column '{column_name}' not found in self.columns")

        if row_name in self.rows:
            self.row_start = self.rows[row_name] - self.zoom_level // 2
            logging.debug(f"Set row_start to {self.row_start} for row '{row_name}'")
        else:
            logging.error(f"Row '{row_name}' not found in self.rows")

        # Update the minimap after setting the new location
        self.update_minimap()

    def mousePressEvent(self, event: PySide6.QtGui.QMouseEvent):
        """Handle mouse clicks on the minimap to recenter it."""
        if event.button() == Qt.MouseButton.LeftButton:
            # Map global click position to minimap's local coordinates
            local_position = self.minimap_label.mapFromGlobal(
                event.globalPosition().toPoint()
            )
            click_x, click_y = local_position.x(), local_position.y()

            # Validate click is within the minimap
            if (
                    0 <= click_x < self.minimap_label.width()
                    and 0 <= click_y < self.minimap_label.height()
            ):
                # Calculate relative coordinates and block size
                block_size = self.minimap_size // self.zoom_level
                clicked_column = self.column_start + (click_x // block_size)
                clicked_row = self.row_start + (click_y // block_size)
                center_offset = self.zoom_level // 2
                min_start, max_start = (
                    -(self.zoom_level // 2),
                    201 + (self.zoom_level // 2) - self.zoom_level,
                )
                self.column_start = max(
                    min_start, min(clicked_column - center_offset, max_start)
                )
                self.row_start = max(
                    min_start, min(clicked_row - center_offset, max_start)
                )
                logging.debug(
                    f"Click at ({click_x}, {click_y}) -> "
                    f"Cell: ({clicked_column}, {clicked_row})"
                )
                logging.debug(
                    f"New minimap start: column={self.column_start}, "
                    f"row={self.row_start}"
                )

                # Update the minimap display
                self.update_minimap()
            else:
                logging.debug(
                    f"Click ({click_x}, {click_y}) is outside the minimap bounds."
                )

    def cycle_character(self, direction):
        """Cycle through characters in the QListWidget."""
        current_row = self.character_list.currentRow()
        new_row = (current_row + direction) % self.character_list.count()
        if new_row < 0:
            new_row = self.character_list.count() - 1
        self.character_list.setCurrentRow(new_row)
        self.on_character_selected(self.character_list.item(new_row))

    def open_set_destination_dialog(self):
        """
        Open the set destination dialog.
        Opens a dialog that allows the user to set a destination and updates the minimap
        if confirmed.
        """
        dialog = SetDestinationDialog(self)

        # Execute dialog and check for acceptance
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Load the newly set destination from the database
            self.load_destination()

            # Update the minimap with the new destination
            self.update_minimap()

    @staticmethod
    def save_to_recent_destinations(character_id: int, col: int, row: int):
        """
        Save the current destination to the recent destinations for the specific
        character,
        keeping only the last 10 entries per character.

        Args:
            character_id (int): ID of the character.
            col (int): Column coordinate of the destination.
            row (int): Row coordinate of the destination.
        """
        if not character_id:
            return

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO recent_destinations (character_id, col, row, timestamp)
                    VALUES (?, ?, ?, datetime('now'))
                """,
                    (character_id, col, row),
                )

                cursor.execute(
                    """
                    DELETE FROM recent_destinations 
                    WHERE character_id = ? AND id NOT IN (
                        SELECT id FROM recent_destinations
                        WHERE character_id = ?
                        ORDER BY timestamp DESC LIMIT 10
                    )
                """,
                    (character_id, character_id),
                )

                conn.commit()
                logging.info(
                    f"Destination ({col}, {row}) saved for character ID {character_id}."
                )

        except sqlite3.Error as e:
            logging.error(f"Failed to save recent destination: {e}")

    def eventFilter(self, source, event):
        """Handle map input before Qt dispatches the event."""
        # Only clear on actual user interaction, not initial app load
        if event.type() == QEvent.Type.MouseButtonPress:
            if source in (self.combo_columns, self.combo_rows) and source.isEditable():
                source.lineEdit().clear()
                source.lineEdit().setFocus()

        elif event.type() == QEvent.Type.KeyPress:
            if isinstance(source, QLineEdit) and source.text().startswith("Select"):
                source.clear()

        return super().eventFilter(source, event)

    # -----------------------
    # Infobar Management
    # -----------------------

    @staticmethod
    def calculate_ap_cost(start, end):
        """
        Calculate the AP cost of moving from start to end using the Chebyshev distance.

        Args:
            start (tuple): Starting coordinates (x, y).
            end (tuple): Ending coordinates (x, y).

        Returns:
            int: AP cost of moving from start to end.
        """
        return max(abs(start[0] - end[0]), abs(start[1] - end[1]))

    def update_info_frame(self):
        """
        Update the information frame with the closest locations and AP costs.
        """
        # Measured from the character, like the compass route, not the viewport.
        current_x, current_y = self._route_start()

        # Closest Bank
        nearest_bank = self.find_nearest_bank(current_x, current_y)
        if nearest_bank:
            bank_coords = nearest_bank  # No need for `[0][1]`
            adjusted_bank_coords = (bank_coords[0] + 1, bank_coords[1] + 1)
            bank_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), adjusted_bank_coords
            )
            bank_intersection = self.get_intersection_name(adjusted_bank_coords)
            self.bank_label.setText(f"Bank\n{bank_intersection} - AP: {bank_ap_cost}")

        # Closest Transit
        nearest_transit = self.find_nearest_transit(current_x, current_y)
        if nearest_transit:
            transit_coords = nearest_transit[0][1]
            transit_name = next(
                name
                    for name, coords in self.transits_coordinates.items()
                    if coords == transit_coords
            )
            transit_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), transit_coords
            )
            transit_intersection = self.get_intersection_name(transit_coords)
            self.transit_label.setText(
                f"Transit - {transit_name}\n"
                f"{transit_intersection} - AP: {transit_ap_cost}"
            )

        # Closest Tavern
        nearest_tavern = self.find_nearest_tavern(current_x, current_y)
        if nearest_tavern:
            tavern_coords = nearest_tavern[0][1]
            tavern_name = next(
                name
                    for name, coords in self.taverns_coordinates.items()
                    if coords == tavern_coords
            )
            tavern_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), tavern_coords
            )
            tavern_intersection = self.get_intersection_name(tavern_coords)
            self.tavern_label.setText(
                f"{tavern_name}\n{tavern_intersection} - AP: {tavern_ap_cost}"
            )

        # Set Destination Info
        if self.destination:
            destination_coords = self.destination
            destination_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), destination_coords
            )
            destination_intersection = self.get_intersection_name(destination_coords)

            # Check for a named place at destination
            place_name = next(
                (
                    name
                    for name, coords in {
                    **self.guilds_coordinates,
                    **self.shops_coordinates,
                    **self.user_buildings_coordinates,
                    **self.places_of_interest_coordinates,
                }.items()
                    if coords == destination_coords
                ),
                None,
            )

            destination_label_text = place_name if place_name else "Set Destination"
            self.destination_label.setText(
                f"{destination_label_text}\n"
                f"{destination_intersection} - AP: {destination_ap_cost}"
            )

            # Transit-Based AP Cost for Set Destination
            nearest_transit_to_character = self.find_nearest_transit(
                current_x, current_y
            )
            nearest_transit_to_destination = self.find_nearest_transit(
                destination_coords[0], destination_coords[1]
            )

            if nearest_transit_to_character and nearest_transit_to_destination:
                char_transit_coords = nearest_transit_to_character[0][1]
                dest_transit_coords = nearest_transit_to_destination[0][1]
                char_to_transit_ap = self.calculate_ap_cost(
                    (current_x, current_y), char_transit_coords
                )
                dest_to_transit_ap = self.calculate_ap_cost(
                    destination_coords, dest_transit_coords
                )
                total_ap_via_transit = char_to_transit_ap + dest_to_transit_ap

                # Get transit names
                char_transit_name = next(
                    name
                        for name, coords in self.transits_coordinates.items()
                        if coords == char_transit_coords
                )
                dest_transit_name = next(
                    name
                        for name, coords in self.transits_coordinates.items()
                        if coords == dest_transit_coords
                )

                # Update the transit destination label to include destination name
                destination_name = place_name if place_name else "Set Destination"
                self.transit_destination_label.setText(
                    f"{destination_name} - {char_transit_name} to {dest_transit_name}\n"
                    f"{self.get_intersection_name(dest_transit_coords)} "
                    f"- Total AP: {total_ap_via_transit}"
                )

            else:
                self.transit_destination_label.setText("Transit Route Info Unavailable")

        else:
            # Clear labels when no destination is set
            self.destination_label.setText("No Destination Set")
            self.transit_destination_label.setText("No Destination Set")

        self.update_ap_direction_label()

    def get_intersection_name(self, coords):
        """
        Get the intersection name for the given coordinates, including edge cases.

        Args:
            coords (tuple): Coordinates (x, y).

        Returns:
            str: Readable intersection like "Nickel & 55th" or fallback "x, y".
        """
        x, y = coords

        canonical_columns = canonical_street_names_by_coordinate(self.columns)
        canonical_rows = canonical_street_names_by_coordinate(self.rows)

        # Try direct match, preferring the canonical ID 1 city-limit names.
        column_name = canonical_columns.get(x)
        row_name = canonical_rows.get(y)

        # Fallback to offset-based match
        if not column_name:
            column_name = canonical_columns.get(x - 1)
        if not row_name:
            row_name = canonical_rows.get(y - 1)

        if column_name and row_name:
            return f"{column_name} & {row_name}"
        elif column_name:
            return f"{column_name} & Unknown Row"
        elif row_name:
            return f"Unknown Column & {row_name}"
        else:
            return f"{x}, {y}"  # raw coords as fallback

    def update_ap_direction_label(self):
        """
        Update the compass label at the top of the screen.
        Shows either the selected route from overlay or the shortest by default.
        """
        if not self.destination:
            self.ap_direction_label.setText("Compass: None")
            self.selected_route_label = None
            self.selected_route_description = None
            self.selected_route_path = None
            self.manual_route_selection = False
            return

        direct_route, transit_route = self.get_compass_routes()
        selected = self._select_compass_route(direct_route, transit_route)

        self.selected_route_description = selected[1]
        self.selected_route_path = selected[2]
        self.ap_direction_label.setText(f"Compass: {selected[1]}")

    # -----------------------
    # Menu Actions
    # -----------------------

    def open_discord(self):
        """Opens a dialog with a listing of public Discord servers for the community"""
        dialog = DiscordServerDialog(self)
        dialog.exec()

    @staticmethod
    def open_website():
        """Open the RBC Website in the system's default web browser."""
        open_external_url("https://lollis-home.ddns.net/viewpage.php?page_id=2")

    def show_about_dialog(self):
        """
        Display an "About" dialog with details about the RBC City Map application.
        """
        QMessageBox.about(
            self,
            "About RBC City Map",
            "RBC City Map Application\n\n"
            f"Version {VERSION_NUMBER}\n\n"
            "This application allows you to view the city map of RavenBlack City, "
            "set destinations, and navigate through various locations.\n\n"
            "Development team shown in credits.\n\n\n"
            "This program is based on the LIAM² app by Leprichaun",
        )

    def show_credits_dialog(self):
        """
        Display a "Credits" dialog with a list of contributors to the RBC City Map
        project.
        """
        credits_text = (
            "Credits to the team who made this happen:\n\n"
            "Windows: Jonathan Lollis (Nesmuth), Justin Solivan\n\n"
            "Apple OSx Compatibility: Joseph Lemois\n\n"
            'Linux Compatibility: Josh "Blaskewitts" Corse, Fern Lovebond\n\n'
            "Design and Layout: Shuvi, Blair Wilson (Ikunnaprinsess)\n\n\n\n"
            "Special Thanks:\n\n"
            'Cain "Leprechaun" McBride for the LIAM² program \n'
            'that inspired this program\n\n'
            "Cliff Burton for A View in the Dark and \n The Ravenblack Wiki.\n\n"
            "Everyone who contributes to the \n"
            "RavenBlack Wiki and A View in the Dark\n\n"
            "Anders for RBNav and the help along the way\n\n\n\n"
            "Vespertine for being inspirational and providing "
            "additional map data sources\n\n"
            "Most importantly, thank YOU for using this app. \n"
            "We all hope it serves you well!"
        )

        credits_dialog = QDialog()
        credits_dialog.setWindowTitle("Credits")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            screen = QApplication.primaryScreen()
            if screen is not None:
                size = screen.availableSize()
                credits_dialog.setFixedSize(
                    min(650, max(280, size.width())),
                    min(400, max(240, size.height())),
                )
            else:
                credits_dialog.setFixedSize(650, 400)
        else:
            credits_dialog.setFixedSize(650, 400)

        layout = QVBoxLayout(credits_dialog)
        scroll_area = QScrollArea()
        scroll_area.setStyleSheet("background-color: black; border: none;")
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(scroll_area)

        credits_label = QLabel(credits_text)
        credits_label.setStyleSheet(
            "font-size: 18px; color: white; background-color: black;"
        )
        credits_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        credits_label.setWordWrap(True)
        scroll_area.setWidget(credits_label)

        credits_label.setGeometry(
            0,
            scroll_area.height(),
            scroll_area.width(),
            credits_label.sizeHint().height(),
        )
        animation = QPropertyAnimation(credits_label, QByteArray(b"geometry"))
        animation.setDuration(35000)
        animation.setStartValue(
            QRect(
                0,
                scroll_area.height(),
                scroll_area.width(),
                credits_label.sizeHint().height(),
            )
        )
        animation.setEndValue(
            QRect(
                0,
                -credits_label.sizeHint().height(),
                scroll_area.width(),
                credits_label.sizeHint().height(),
            )
        )
        animation.setEasingCurve(QEasingCurve.Type.Linear)

        def close_after_delay():
            """Leave the credits visible briefly before closing the dialog."""
            QTimer.singleShot(2500, credits_dialog.accept)

        animation.finished.connect(close_after_delay)
        animation.start()

        credits_dialog.exec()

    def open_database_viewer(self):
        """
        Open the database viewer to browse and inspect data from the RBC City Map
        database.
        """
        try:
            # Create a new SQLite database connection every time the viewer is opened
            database_connection = sqlite3.connect(DB_PATH)

            # Show the database viewer, passing the new connection
            self.database_viewer = DatabaseViewer(
                database_connection,
                parent=self,
                color_mappings=self.color_mappings,
            )
            self.database_viewer.show()
        except Exception as e:
            logging.error(f"Error opening Database Viewer: {e}")
            QMessageBox.critical(self, "Error", f"Error opening Database Viewer: {e}")

    def open_log_viewer(self):
        """Display the application log in a separate window."""
        self.log_viewer = LogViewer(
            self, LOG_DIR, color_mappings=self.color_mappings
        )
        self.log_viewer.show()

    @staticmethod
    def fetch_table_data(cursor, table_name):
        """
        Fetch data from the specified table and return it as a list of tuples, including
        column names.

        Args:
            cursor: SQLite cursor object.
            table_name: Name of the table to fetch data from.

        Returns:
            Tuple: (List of column names, List of table data)
        """
        cursor.execute(f"PRAGMA table_info(`{table_name}`)")
        column_names = [col[1] for col in cursor.fetchall()]
        cursor.execute(f"SELECT * FROM `{table_name}`")
        data = cursor.fetchall()
        return column_names, data

    def show_compass_overlay(self):
        """Show route choices over the map."""
        if not self.destination:
            QMessageBox.information(
                self, "No Destination", "Please set a destination first."
            )
            return

        direct_route, transit_route = self.get_compass_routes()

        if hasattr(self, "compass_overlay") and self.compass_overlay.isVisible():
            self.compass_overlay.refresh(direct_route, transit_route)
        else:
            self.compass_overlay = CompassOverlay(direct_route, transit_route, self)
            self.compass_overlay.show()

    def _route_start(self):
        """The character's square, or the minimap center before one is known."""
        square = getattr(self, "character_square", None)
        if square is not None:
            return square
        return (
            self.column_start + self.zoom_level // 2,
            self.row_start + self.zoom_level // 2,
        )

    def get_compass_routes(self):
        """Return available routes with their AP costs and directions."""

        def get_arrow_description(start, end):
            """Describe the movement from one map point to another."""
            dx = end[0] - start[0]
            dy = end[1] - start[1]

            steps_diagonal = min(abs(dx), abs(dy))
            steps_straight = abs(abs(dx) - abs(dy))

            diagonal_arrow = ""
            if dx < 0 and dy < 0:
                diagonal_arrow = "↖"
            elif dx > 0 > dy:
                diagonal_arrow = "↗"
            elif dx < 0 < dy:
                diagonal_arrow = "↙"
            elif dx > 0 and dy > 0:
                diagonal_arrow = "↘"

            straight_arrow = ""
            if abs(dx) > abs(dy):
                straight_arrow = "→" if dx > 0 else "←"
            elif abs(dy) > abs(dx):
                straight_arrow = "↓" if dy > 0 else "↑"

            parts = []
            if steps_diagonal:
                parts.append(f"{steps_diagonal}{diagonal_arrow}")
            if steps_straight:
                parts.append(f"{steps_straight}{straight_arrow}")
            return " + ".join(parts) if parts else "0⦿"

        current_x, current_y = self._route_start()

        dest_x, dest_y = self.destination

        # ----------------------------
        # Direct Route
        # ----------------------------
        direct_ap = max(abs(dest_x - current_x), abs(dest_y - current_y))
        direct_desc = get_arrow_description((current_x, current_y), (dest_x, dest_y))
        direct_path = [(current_x, current_y), (dest_x, dest_y)]
        direct_route = (direct_ap, direct_desc, direct_path)

        # ----------------------------
        # Transit Route
        # ----------------------------
        nearest_transit_to_character = self.find_nearest_transit(current_x, current_y)
        nearest_transit_to_destination = self.find_nearest_transit(dest_x, dest_y)

        if nearest_transit_to_character and nearest_transit_to_destination:
            char_transit_coords = nearest_transit_to_character[0][1]
            dest_transit_coords = nearest_transit_to_destination[0][1]

            char_to_transit_ap = self.calculate_ap_cost(
                (current_x, current_y), char_transit_coords
            )
            dest_to_transit_ap = self.calculate_ap_cost(
                (dest_x, dest_y), dest_transit_coords
            )
            total_ap_transit = char_to_transit_ap + dest_to_transit_ap

            dir1 = get_arrow_description((current_x, current_y), char_transit_coords)
            dir2 = get_arrow_description(dest_transit_coords, (dest_x, dest_y))

            transit_desc = f"{dir1} + Transit + {dir2}"
            transit_path = [
                (current_x, current_y),
                char_transit_coords,
                dest_transit_coords,
                (dest_x, dest_y),
            ]
            transit_route = (total_ap_transit, transit_desc, transit_path)
        else:
            transit_route = (9999, "Transit route unavailable", [])

        return direct_route, transit_route

    def set_compass_display_from_overlay(self, label, route_info):
        """
        Called when user clicks a route in CompassOverlay.
        Stores and displays the selected route’s full directional breakdown and path.
        """
        self.selected_route_label = label
        self.manual_route_selection = True
        # noinspection PyTypeChecker
        self._manual_route_key = self._route_selection_key()
        ap_cost, direction_desc, path_coords = route_info
        self.selected_route_description = direction_desc
        self.selected_route_path = path_coords
        self.ap_direction_label.setText(f"Compass: {direction_desc}")

        # Close the compass overlay so focus returns to the main window.
        if hasattr(self, "compass_overlay"):
            self.compass_overlay.close()

        self.update_minimap()

    def update_data(self):
        """
        Securely triggers the bot to update locations.json using the token-based API
        flow,
        waits for completion, and then updates the local database.

        Returns:
            bool: True when the refresh and local merge succeed; otherwise False.
        """
        self._update_data_reload_attempted = False
        try:
            # Runs on the UI thread, so cap both the legacy blind wait and the
            # v2 poll budget to ~5s; a slow scrape must not freeze the window
            # (the startup path runs on a worker and uses the full budget).
            data = fetch_location_update(
                sleep_seconds=5,
                poll_max_seconds=5,
                known_timestamp=self.get_locations_last_updated(),
            )

            ok = data is None or (
                    isinstance(data, dict) and self.update_database_with_json(data)
            )
            if data is None:
                logging.info(
                    "Update Data: local data already current; nothing to update"
                )

            # Crowdsourced non-mover buildings are independent of the locations
            # cooldown, so always pull them; then refresh the map in one pass.
            self.fetch_and_merge_community_buildings(timeout=5)
            self._update_data_reload_attempted = True
            self._reload_owed_map()  # stays owed (and is retried) unless current
            self.expire_moved_locations_now()  # re-arm for the new move time
            if not ok:
                QMessageBox.warning(
                    self,
                    "Location update incomplete",
                    "Kept newer saved locations. Retry Update Data after a newer "
                    "scrape.",
                )
            return ok

        except requests.exceptions.RequestException as e:
            logging.error(f"Update error: {e}")
            QMessageBox.critical(self, "Network Error", f"An error occurred:\n{e}")
            return False
        except Exception as e:
            logging.error(f"Unexpected error during update: {e}")
            QMessageBox.critical(self, "Error", str(e))
            return False

    def update_database_with_json(self, data) -> bool:
        """
        Updates the local shops and guilds tables based on the JSON structure from the
        bot,
        while preserving Peacekeeper's Missions. Returns False if a revision guard
        refused any section; independent accepted changes are still committed.
        """
        try:
            revision_refused = False
            mover_sections = {}
            for table in MOVER_TABLES:
                # noinspection PyTypeChecker
                if table not in data:
                    continue
                section = data[table]
                if not isinstance(section, dict) or any(
                        not isinstance(entry, dict) for entry in section.values()
                ):
                    raise ValueError(f"Invalid {table} section in locations snapshot")
                mover_sections[table] = section

            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                # Take the write lock before reading in-game sightings, so a
                # discovery saved by the UI thread can't land between that read
                # and the reset below and be lost (AUD-057).
                cursor.execute("BEGIN IMMEDIATE")

                # An older snapshot (e.g. a delayed startup worker finishing
                # after a manual refresh) must not reset a mover table to older
                # data. Each table records the revision it last applied, which
                # can be newer than the complete-snapshot watermark (that one
                # waits for usable buildings). Checked under the write lock so
                # no revision can change before the reset.
                # A snapshot with no usable timestamp can't be ordered, so it
                # only fills a table that has no applied revision yet.
                # Judge server timestamps against the server's own clock when
                # the response said what time it was; this PC's clock may be off.
                response_now = _snapshot_server_now(data)
                stored_revisions = {
                    name: value
                    for name, value in cursor.execute(
                        "SELECT setting_name, setting_value FROM settings WHERE "
                        "setting_name IN "
                        "('locations_last_updated', 'locations_guilds_revision', "
                        "'locations_shops_revision', 'locations_server_now_seen')"
                    ).fetchall()
                }
                # A delayed response carries an older Date than the one that
                # accepted the stored revisions. Judged against that older
                # time they could look future-dated and stop fencing, so use
                # the latest server time seen to check stored revisions. A
                # Date gap alone cannot distinguish a delay from a clock reset.
                seen_now = _snapshot_server_now(
                    stored_revisions, "locations_server_now_seen"
                )
                reference_now = max(
                    (now for now in (response_now, seen_now) if now is not None),
                    default=None,
                )
                snapshot_time = _parse_server_timestamp(
                    data.get("last_updated"), response_now
                )
                if response_now is not None and (
                        seen_now is None or response_now > seen_now
                ):
                    cursor.execute(
                        """
                        INSERT INTO settings (setting_name, setting_value)
                        VALUES ('locations_server_now_seen', ?)
                        ON CONFLICT(setting_name) DO UPDATE SET setting_value =
                        excluded.setting_value
                        """,
                        (response_now.strftime(SERVER_NOW_FORMAT),),
                    )
                # Revisions this writer validated keep fencing even if a
                # later response has an older Date. Store a receipt with the
                # exact value so a legacy writer's replacement still needs
                # validation. A receipt alone never fences a missing row.
                unbounded_now = datetime.max - SERVER_TIMESTAMP_SKEW
                trusted_now = reference_now or unbounded_now

                def stored_fence(setting_key, value, legacy_now):
                    """Recover the timestamp used to reject stale revisions."""
                    receipt = cursor.execute(
                        "SELECT setting_value FROM settings WHERE setting_name = ?",
                        (setting_key + "_accepted",),
                    ).fetchone()
                    now = unbounded_now if receipt == (value,) else legacy_now
                    return _parse_server_timestamp(value, now)

                def record_revision(setting_key, value, accepted=True):
                    """Record the observed revision and whether it was accepted."""
                    settings = [
                        (setting_key, value),
                        (setting_key + "_accepted", value if accepted else ""),
                    ]
                    cursor.executemany(
                        "INSERT INTO settings (setting_name, setting_value) VALUES (?, "
                        "?) "
                        "ON CONFLICT(setting_name) DO UPDATE SET setting_value = "
                        "excluded.setting_value",
                        settings,
                    )

                for table in list(mover_sections):
                    applied = [
                        parsed
                        for parsed in (
                            stored_fence(
                                "locations_last_updated",
                                stored_revisions.get("locations_last_updated"),
                                reference_now,
                            ),
                            stored_fence(
                                MOVER_REVISION_SETTINGS[table],
                                stored_revisions.get(MOVER_REVISION_SETTINGS[table]),
                                trusted_now,
                            ),
                        )
                        if parsed is not None
                    ]
                    if applied and (
                            snapshot_time is None or snapshot_time < max(applied)
                    ):
                        logging.info(
                            "Ignoring %s locations from an older or undated snapshot "
                            "(%r)",
                            table,
                            data.get("last_updated"),
                        )
                        revision_refused = True
                        del mover_sections[table]

                scrape_timestamp = datetime.now(timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
                # The feed uses NA to mean that no move schedule is known.
                guilds_next = data.get("guilds_next_update")
                shops_next = data.get("shops_next_update")
                guilds_next = None if guilds_next == "NA" else guilds_next
                shops_next = None if shops_next == "NA" else shops_next
                server_last_updated = data.get("last_updated")

                # Locations learned in game after this snapshot was scraped are
                # newer than it; re-apply them after the reset below (AUD-057).
                # A sighting past its move time is expired before anything is
                # kept: the reset below rewrites next_update, so restoring one
                # afterward would put pre-move coordinates back with a fresh
                # deadline and the expiry would never clear it (AUD-057).
                expire_moved_locations(conn, scrape_timestamp)
                learned_after_snapshot = {}
                # A missing, blank or untrusted timestamp cannot order local
                # sightings, but retention still runs: the feed is treated as no
                # newer than what this client has learned. Only rows this client
                # actually observed (a learned_at stamp) are kept, so an earlier
                # feed copy cannot override the coordinates in this feed. A
                # trusted timestamp keeps the narrower cutoff.
                # Translate the cutoff when the PC is behind. A fast PC may
                # have jumped forward after learned_at was stamped, so do not
                # move the cutoff later than the unadjusted server time.
                cutoff = (
                    (
                            snapshot_time - max(
                        timedelta(),
                        _snapshot_clock_offset(data)
                    )
                    ).strftime(SERVER_NOW_FORMAT)
                    if snapshot_time is not None
                    else None
                )
                # Both clocks record whole seconds. Prefer a local sighting
                # on a tie so a later observation in that second survives.
                for table in mover_sections:
                    # Capture the same deadline used by expiry before the
                    # reset replaces the table's default and row deadlines.
                    # Only keep a deadline that is still ahead of this sync.
                    effective_deadline = _mover_sighting_deadline_sql(table)
                    deadline = (
                        f"CASE WHEN {effective_deadline} > "
                        f"? THEN {effective_deadline} END"
                    )
                    if cutoff is None:
                        learned_after_snapshot[table] = (
                            cursor.execute(
                                "SELECT Name, `Column`, Row, "
                                f"{deadline}, learned_at FROM {table} "
                                "WHERE `Column` <> 'NA' AND Row <> 'NA' "
                                "AND learned_at IS NOT NULL AND learned_at <> ''",
                                (scrape_timestamp,),
                            ).fetchall()
                        )
                    else:
                        learned_after_snapshot[table] = (
                            cursor.execute(
                                "SELECT Name, `Column`, Row, "
                                f"{deadline}, learned_at FROM {table} "
                                "WHERE learned_at >= ? AND `Column` <> 'NA' "
                                "AND Row <> 'NA'",
                                (scrape_timestamp, cutoff),
                            ).fetchall()
                        )

                # A missing section says nothing about this dataset. An
                # explicitly empty mapping still clears its old locations.
                if "guilds" in mover_sections:
                    cursor.execute(
                        """
                        UPDATE guilds
                        SET `Column` = 'NA', `Row` = 'NA', `next_update` = ?,
                        `last_scraped` = ?
                        WHERE Name NOT LIKE 'Peacekeepers Mission%'""",
                        (guilds_next, scrape_timestamp),
                    )
                if "shops" in mover_sections:
                    cursor.execute(
                        """
                        UPDATE shops
                        SET `Column` = 'NA', `Row` = 'NA', `next_update` = ?,
                        `last_scraped` = ?""",
                        (shops_next, scrape_timestamp),
                    )

                # Two feed spellings of one place resolve to the same real name
                # (AUD-059); a later one without a location must not overwrite
                # one with a location from the same snapshot.
                located_in_feed: set[tuple[str, str]] = set()

                def _feed_has_location(feed_col, feed_row) -> bool:
                    return (
                            str(feed_col or "NA").upper() != "NA"
                            and str(feed_row or "NA").upper() != "NA"
                    )

                # An unlisted feed spelling (e.g. "Odd's Emporium") is written to
                # the stored row with the same spelling key, as the learners do,
                # so the location and the shop catalog stay on one name. A
                # listed real name (and its aliases, e.g. "Ace Porn") still
                # resolves through real_location_name.
                stored_names = {}
                for table in mover_sections:
                    stored_names[table] = {}
                    for (stored,) in cursor.execute(
                            f"SELECT Name FROM {table} ORDER BY rowid"
                    ).fetchall():
                        if stored:
                            stored_names[table].setdefault(
                                location_name_key(stored), stored
                            )

                def _feed_name(feed_table, feed_kind, raw):
                    real = real_location_name(feed_kind, raw)
                    if is_listed_real_name(feed_kind, real):
                        return real
                    # The first spelling seen (stored or earlier in this feed)
                    # wins, so equivalent spellings share one row.
                    return stored_names.setdefault(feed_table, {}).setdefault(
                        location_name_key(real), real
                    )

                # Insert guilds
                for key, entry in mover_sections.get("guilds", {}).items():
                    name = _feed_name("guilds", "guild", entry.get("display", key))
                    col = entry.get("column", "NA")
                    row = entry.get("row", "NA")
                    if (
                            not _feed_has_location(col, row)
                            and ("guilds", name) in located_in_feed
                    ):
                        continue
                    if _feed_has_location(col, row):
                        located_in_feed.add(("guilds", name))
                    cursor.execute(
                        """
                        INSERT OR REPLACE INTO guilds (Name, `Column`, `Row`,
                        `next_update`, `last_scraped`)
                        VALUES (?, ?, ?, ?, ?)""",
                        (name, col, row, guilds_next, scrape_timestamp),
                    )

                # Insert shops
                for key, entry in mover_sections.get("shops", {}).items():
                    name = _feed_name("shops", "shop", entry.get("display", key))
                    col = entry.get("column", "NA")
                    row = entry.get("row", "NA")
                    if (
                            not _feed_has_location(col, row)
                            and ("shops", name) in located_in_feed
                    ):
                        continue
                    if _feed_has_location(col, row):
                        located_in_feed.add(("shops", name))
                    cursor.execute(
                        """
                        INSERT OR REPLACE INTO shops (Name, `Column`, `Row`,
                        `next_update`, `last_scraped`)
                        VALUES (?, ?, ?, ?, ?)""",
                        (name, col, row, shops_next, scrape_timestamp),
                    )

                for table, rows in learned_after_snapshot.items():
                    next_time = guilds_next if table == "guilds" else shops_next
                    kind = "guild" if table == "guilds" else "shop"
                    # Restore each sighting to the row the feed resolved its
                    # name to, so "Odd's Emporium" seen on a page cannot sit
                    # beside the feed's "Odds Emporium". Of equivalent
                    # sightings only the newest is restored, coordinates and
                    # deadline together (CodeRabbit on #86).
                    newest = {}
                    for sighting in rows:
                        resolved = _feed_name(table, kind, sighting[0])
                        kept = newest.get(resolved)
                        # noinspection PyUnresolvedReferences
                        if kept is None or (sighting[4] or "") >= (kept[4] or ""):
                            newest[resolved] = (resolved, *sighting[1:])
                    for name, col, row, known_next, learned_at in newest.values():
                        # The reset above replaced this sighting's deadline with
                        # the feed's. Restoring the coordinates alone would leave
                        # a row with no move time at all when the feed omits one,
                        # so the sighting could never expire (AUD-057).
                        #
                        # Which deadline wins follows the same rule as the
                        # coordinates: a snapshot that cannot be ordered says
                        # nothing authoritative about what this client already
                        # knows, so its schedule is not applied either. A
                        # snapshot that is newer does own the schedule, and a
                        # deadline it supplies replaces the remembered one.
                        if cutoff is None:
                            cursor.execute(
                                f"UPDATE {table} SET `Column` = "
                                "?, Row = ?, learned_at = ?, "
                                "`next_update` = COALESCE(?, `next_update`) WHERE Name "
                                "= ?",
                                (col, row, learned_at, known_next, name),
                            )
                        else:
                            cursor.execute(
                                f"UPDATE {table} SET `Column` = "
                                "?, Row = ?, learned_at = ?, "
                                "`next_update` = CASE WHEN `next_update` IS NULL "
                                "OR `next_update` = '' OR `next_update` = 'NA' "
                                "THEN ? ELSE `next_update` END WHERE Name = ?",
                                (col, row, learned_at, known_next, name),
                            )
                        if cursor.rowcount == 0:
                            remembered = (
                                known_next
                                if cutoff is None
                                else (next_time if next_time else known_next)
                            )
                            cursor.execute(
                                f"INSERT INTO {table} (Name, `Column`, Row, "
                                "next_update, last_scraped, learned_at) "
                                "VALUES (?, ?, ?, ?, ?, ?)",
                                (
                                    name,
                                    col,
                                    row,
                                    remembered,
                                    scrape_timestamp,
                                    learned_at,
                                ),
                            )
                    if newest:
                        logging.info(
                            "Kept %d %s location(s) learned after the snapshot",
                            len(newest),
                            table,
                        )

                # Row writes invalidate a default left by an older writer.
                # Publish this sync's default only after all its row writes.
                for table in mover_sections:
                    next_time = guilds_next if table == "guilds" else shops_next
                    cursor.execute(
                        "INSERT INTO settings (setting_name, setting_value) VALUES (?, "
                        "?) "
                        "ON CONFLICT(setting_name) DO UPDATE SET setting_value = "
                        "excluded.setting_value",
                        (f"{table}_move_deadline", next_time or ""),
                    )

                # All building locations, including curated POIs, are
                # server-owned in 0.14.0. Reconcile the complete snapshot.
                server_buildings = data.get("buildings")
                valid_buildings = []
                malformed_buildings = False
                if isinstance(server_buildings, dict) and server_buildings:
                    # Validate against the same street tables the map uses,
                    # including the seeded aliases for the city limits.
                    columns = {
                        name for (name,) in cursor.execute("SELECT Name FROM columns")
                    }
                    rows = {name for (name,) in cursor.execute("SELECT Name FROM rows")}
                    for entry in server_buildings.values():
                        if not isinstance(entry, dict):
                            malformed_buildings = True
                            continue
                        kind = entry.get("kind")
                        if not isinstance(kind, str) or not kind.strip():
                            malformed_buildings = True
                            continue
                        building_meta = BUILDING_CLASS_MAP.get(kind)
                        if not building_meta:
                            continue

                        table = building_meta.get("table")
                        if table not in {
                            "banks",
                            "taverns",
                            "transits",
                            "userbuildings",
                            "placesofinterest",
                        }:
                            continue

                        fields = (
                            entry.get("name"),
                            entry.get("column"),
                            entry.get("row"),
                        )
                        if not all(isinstance(value, str) for value in fields):
                            malformed_buildings = True
                            continue
                        # noinspection PyUnresolvedReferences
                        name, col, row = (value.strip() for value in fields)
                        if name and col in columns and row in rows:
                            valid_buildings.append((kind, name, col, row))
                        else:
                            malformed_buildings = True

                # A missing, empty, or partial snapshot is not evidence that
                # every locally known building was removed. Reject the entire
                # snapshot if any server-owned entry is malformed, so a mixed
                # valid/malformed response cannot erase known locations.
                if valid_buildings and not malformed_buildings:
                    building_tables = (
                        "banks",
                        "taverns",
                        "transits",
                        "userbuildings",
                        "placesofinterest",
                    )
                    ensure_building_revision_triggers(conn)
                    # A partial mover feed may be fetched again at the same
                    # revision. Replacing buildings twice would erase local
                    # discoveries learned after the first replacement.
                    building_revision = snapshot_time
                    stored_revision = cursor.execute(
                        "SELECT setting_value FROM settings WHERE setting_name = "
                        "'locations_buildings_last_updated'"
                    ).fetchone()
                    # Recheck the stored fence only with a usable server clock.
                    # Without one, a PC clock jump must not invalidate it.
                    last_building_revision = (
                        stored_fence(
                            "locations_buildings_last_updated",
                            stored_revision[0],
                            trusted_now,
                        )
                        if stored_revision
                        else None
                    )
                    # The exact revision already applied is a replay, even when
                    # its timestamp is untrusted (e.g. ahead of this clock), so
                    # it must not erase discoveries made since that apply.
                    # An untrusted value is stored with a prefix so it can mark
                    # a replay but never becomes an ordering revision later,
                    # even once the clock catches up with it.
                    replay_markers = (
                        {
                            server_last_updated,
                            UNTRUSTED_REVISION_PREFIX + server_last_updated,
                        }
                        if isinstance(server_last_updated, str) and server_last_updated
                        else set()
                    )
                    replayed = (
                        stored_revision is not None
                        and stored_revision[0] in replay_markers
                    )
                    # A usable response clock can invalidate the stored fence,
                    # but it cannot give an undated snapshot a revision.
                    if not replayed and (
                            last_building_revision is None
                            or (
                                    building_revision is not None
                                    and building_revision > last_building_revision
                            )
                    ):
                        for table in building_tables:
                            cursor.execute(f"DELETE FROM {table}")
                        for kind, name, col, row in valid_buildings:
                            self._upsert_building(cursor, kind, name, col, row)
                        # Record the revision only if it was valid when
                        # applied; otherwise record a prefixed replay marker
                        # that can't block a different, corrected snapshot.
                        if replay_markers:
                            marker = (
                                server_last_updated
                                if building_revision is not None
                                else UNTRUSTED_REVISION_PREFIX + server_last_updated
                            )
                            record_revision(
                                "locations_buildings_last_updated",
                                marker,
                                accepted=building_revision is not None,
                            )
                    elif not replayed:
                        revision_refused = True
                elif server_buildings is not None:
                    logging.warning(
                        "Ignoring incomplete building snapshot; preserving local "
                        "building data"
                    )

                # Record the server's own data timestamp so later /refresh
                # "cooldown" responses can be compared against what we hold
                # (see get_locations_last_updated / fetch_location_update).
                # Partial snapshots cannot advance the shared mover watermark,
                # and an invalid or future timestamp cannot either. That would
                # make every later cooldown look "not newer" and block recovery.
                # The cooldown skip also covers the buildings, so a snapshot
                # with a missing or malformed buildings section can't advance
                # it either; the next /refresh at that timestamp downloads it
                # again. A well-formed section (even an empty one) is what the
                # server holds at this timestamp, so it does advance, and an
                # unchanged server isn't downloaded on every cooldown.
                if snapshot_time is not None:
                    for table in mover_sections:
                        record_revision(
                            MOVER_REVISION_SETTINGS[table], server_last_updated
                        )
                if (
                        snapshot_time is not None
                        and not revision_refused
                        and len(mover_sections) == len(MOVER_TABLES)
                        and isinstance(server_buildings, dict)
                        and not malformed_buildings
                ):
                    record_revision("locations_last_updated", server_last_updated)

                # The in-memory map is behind the database from the moment this
                # commits until a reload succeeds. Mark the reload owed before
                # committing (this runs on a worker at startup), so a guild save
                # at any point after the commit reloads first; a failed commit
                # only costs one extra reload. Bump the generation on both sides
                # of the commit so a reload that overlapped it, and may have read
                # the old rows, can't settle the debt (AUD-057). The lock is held
                # across the commit, so no reload can settle the debt between
                # the bumps while the old rows are still the committed ones.
                # Acquire SQLite before MAP_DATA_LOCK, as destination saves do.
                # No code waits for a SQLite transaction while holding this
                # lock, so a UI reload at most waits for the commit.
                with MAP_DATA_LOCK:
                    self._move_expiry_refresh_owed = True
                    self._map_data_generation = (
                        getattr(self, "_map_data_generation", 0) + 1
                    )
                    conn.commit()
                    self._map_data_generation += 1
                    self._move_expiry_refresh_owed = True
                if revision_refused:
                    logging.warning(
                        "Location revision %r was refused for one or more sections",
                        server_last_updated,
                    )
                return not revision_refused

        except Exception as e:
            logging.error(f"Error updating database: {e}")
            raise

    def fetch_and_merge_community_buildings(
        self, timeout: int = HTTP_REQUEST_TIMEOUT
    ) -> int:
        """Pull crowdsourced non-mover buildings and merge them into the DB.

        Fetches ``community_buildings.json`` (banks, taverns, transits,
        places-of-interest, lairs that other players reported) and inserts any
        new ones into the local building tables via :meth:`_upsert_building`
        (insert-if-absent by name/column/row). Guild/shop kinds are ignored here
        — those arrive through ``locations.json``.

        Network + DB only, so it is safe to call off the UI thread. Returns the
        number of newly inserted buildings; the caller redraws the map when >0.
        """
        data = None
        for url in (UPDATE_COMMUNITY_URL, UPDATE_SEED_URL):
            try:
                resp = requests.get(url, timeout=timeout)
                resp.raise_for_status()
                candidate = resp.json()
                if isinstance(candidate, dict) and candidate:
                    data = candidate
                    break
                logging.info("Building source empty: %s", url)
            except (requests.RequestException, ValueError) as e:
                logging.info("Building source fetch skipped (%s): %s", url, e)

        if not isinstance(data, dict) or not data:
            return 0

        inserted = 0
        try:
            with closing(sqlite3.connect(DB_PATH)) as conn, conn:
                cur = conn.cursor()
                for entry in data.values():
                    if not isinstance(entry, dict):
                        continue
                    kind = entry.get("kind")
                    # A non-string field (e.g. a numeric column) is not a street
                    # label: skip only this entry, not the whole merge (CWE-20).
                    if not isinstance(kind, str):
                        continue
                    fields = [entry.get(key) for key in ("name", "column", "row")]
                    labels = [
                        value.strip() for value in fields if isinstance(value, str)
                    ]
                    if len(labels) != 3:
                        continue
                    name, col, row = labels
                    if kind not in BUILDING_CLASS_MAP or not name or not col or not row:
                        continue
                    # Movers come via locations.json; skip if any slip in here.
                    if BUILDING_CLASS_MAP[kind]["table"] in ("shops", "guilds"):
                        continue
                    if self._upsert_building(cur, kind, name, col, row) == "inserted":
                        inserted += 1
                conn.commit()
        except Exception as e:
            logging.warning(f"Community buildings merge failed: {e}")
            return 0

        if inserted:
            logging.info(
                "Merged %d crowdsourced building(s) from community data", inserted
            )
        return inserted

    def refresh_map_data_from_db(self) -> bool:
        """Reload building/coordinate mappings from the DB and redraw the map.

        Run on the UI thread after an update writes new rows (locations and/or
        community buildings). Reuses :func:`load_data` in map-only mode so an
        in-session refresh does not read credentials or disturb the active
        character or destination.

        Returns False if the database could not be read, in which case the
        in-memory map still holds its previous data, or if the minimap could
        not be redrawn from the reloaded data.
        """
        try:
            (
                self.columns,
                self.rows,
                self.banks_coordinates,
                self.taverns_coordinates,
                self.transits_coordinates,
                self.user_buildings_coordinates,
                self.color_mappings,
                self.shops_coordinates,
                self.guilds_coordinates,
                self.places_of_interest_coordinates,
                _kb,
                _css,
                _sel,
                _dest,
            ) = load_data(load_session=False)
            # load_data restores the DB palette; reapply the active game CSS
            # overlay so a refresh cannot revert the minimap to defaults. The
            # theme is unchanged by a discovery, so skip re-downloading its
            # background textures on the UI thread.
            self.apply_minimap_colors_from_css(textures=False)
        except sqlite3.Error as e:
            logging.warning(f"Could not reload map data from DB: {e}")
            return False
        try:
            if self.character_x is not None and self.character_y is not None:
                self.update_minimap()
        except Exception as e:
            # The data is loaded but not drawn: report it so a discovery keeps
            # its reload owed and retries (CodeRabbit on #86).
            logging.warning(f"Minimap redraw after refresh failed: {e}")
            return False
        return True

    @staticmethod
    def get_locations_last_updated() -> str | None:
        """Return the server ``last_updated`` value stored at our last write.

        This is the authoritative "which generation of bot data do we hold"
        marker (the server's own timestamp, not our local write time), used to
        decide whether a /refresh "cooldown" response is actually newer than
        what we already have. Returns ``None`` if we have never stored one.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                row = (
                    conn.cursor()
                    .execute(
                        "SELECT setting_value FROM settings WHERE setting_name = "
                        "'locations_last_updated'"
                    )
                    .fetchone()
                )
                return row[0] if row and row[0] else None
        except Exception as e:
            logging.warning(f"Could not read stored locations timestamp: {e}")
            return None

    # -----------------------
    # Crowdsourced reporting preferences
    # -----------------------

    def load_location_reporting_setting(self) -> None:
        """Read the reporting opt-in on startup; default ON when never set.

        Sets ``self.location_reporting_enabled`` and records whether the
        preference row was absent (``self._reporting_pref_was_unset``) so the
        caller can decide to ask the user once on first run.
        """
        self._reporting_terms_outdated = False
        try:
            with sqlite3.connect(DB_PATH) as conn:
                stored = dict(
                    conn.cursor()
                    .execute(
                        "SELECT setting_name, setting_value FROM settings WHERE "
                        "setting_name IN "
                        "('locations_reporting_enabled', 'locations_reporting_terms')"
                    )
                    .fetchall()
                )
            enabled = stored.get("locations_reporting_enabled")
            marker = self._reporting_off_marker()
            if marker and os.path.exists(marker):
                # An opt-out the database couldn't save (see toggle_location_reporting).
                self._reporting_pref_was_unset = False
                self.location_reporting_enabled = False
            elif enabled is None:
                self._reporting_pref_was_unset = True
                # Nothing is sent until the user opts in at the first-run prompt.
                self.location_reporting_enabled = False
            elif (
                    isinstance(enabled, (int, str, bytes, bytearray))
                    and int(enabled)
                    and int(stored.get("locations_reporting_terms") or 1)
                    < REPORTING_TERMS_VERSION
            ):
                # Opted in under older terms: pause reporting and show the new
                # terms once; it resumes only if the user agrees to them.
                self._reporting_pref_was_unset = True
                self._reporting_terms_outdated = True
                self.location_reporting_enabled = False
            else:
                self._reporting_pref_was_unset = False
                self.location_reporting_enabled = isinstance(
                    enabled, (int, str, bytes, bytearray)
                ) and bool(int(enabled))
        except (sqlite3.Error, ValueError, TypeError) as e:
            logging.warning(f"Could not read reporting preference; defaulting OFF: {e}")
            self._reporting_pref_was_unset = False
            self.location_reporting_enabled = False

    def on_reporting_action_toggled(self, checked: bool) -> None:
        """Settings menu toggle: opting in requires agreeing to the privacy terms."""
        if checked:
            agreed, credit_enabled, credit_name = self._ask_reporting_consent(
                "Contribute Discovered Locations",
                "Agree to share discovered locations?",
                "I Agree",
                "Cancel",
                agree_is_default=False,
            )
            if not agreed:
                # Not agreed: leave reporting off and un-tick the menu item.
                self.reporting_action.blockSignals(True)
                self.reporting_action.setChecked(False)
                self.reporting_action.blockSignals(False)
                return
            # Credit first: a pending credit save keeps reports uncredited, so
            # a dropped name is never sent while reporting turns on (the save
            # warning below can run the event loop).
            if not self._apply_consent_credit(credit_enabled, credit_name):
                # The credit opt-out could not be stored anywhere, so sharing
                # stays off instead of turning on with the old credit.
                self.reporting_action.blockSignals(True)
                self.reporting_action.setChecked(False)
                self.reporting_action.blockSignals(False)
                QMessageBox.warning(
                    self,
                    "Contribute Discovered Locations",
                    "Location sharing was not turned on because the credit "
                    "setting could not be saved. Nothing was shared; please "
                    "try again.",
                )
                return
            self.toggle_location_reporting(True)
            return
        self.toggle_location_reporting(False)

    @staticmethod
    def _reporting_off_marker() -> str | None:
        """Path of the file that records an opt-out the database didn't save."""
        if not DB_PATH:
            return None
        return os.path.join(os.path.dirname(str(DB_PATH)), "reporting_off")

    def toggle_location_reporting(self, enabled: bool) -> None:
        """Enable/disable sharing discovered locations with the bot; persist it.

        Mirrors :meth:`toggle_keybind_config`: update in-memory state and write
        the choice to the ``settings`` table so it survives restarts. Takes
        effect immediately (checked by the reporter before every send).

        Turning it off must survive a restart even when the database write
        fails (for example while the database is locked): the opt-out is then
        recorded in a marker file beside the database, which keeps reporting
        off at startup until the user turns it on again. If neither can be
        saved, the user is told that it is off only until the app closes.
        """
        self.location_reporting_enabled = bool(enabled)
        marker = self._reporting_off_marker()
        try:
            with sqlite3.connect(DB_PATH) as conn:
                upsert = """
                    INSERT INTO settings (setting_name, setting_value)
                    VALUES (?, ?)
                    ON CONFLICT(setting_name) DO UPDATE SET setting_value =
                    excluded.setting_value
                """
                conn.execute(
                    upsert, ("locations_reporting_enabled", 1 if enabled else 0)
                )
                if enabled:
                    # Only reached after the user agreed to REPORTING_CONSENT_TEXT.
                    conn.execute(
                        upsert, ("locations_reporting_terms", REPORTING_TERMS_VERSION)
                    )
                conn.commit()
            logging.info("Location reporting %s", "enabled" if enabled else "disabled")
        except sqlite3.Error as e:
            logging.error(f"Failed to save reporting preference: {e}")
            if enabled:
                # Any opt-out marker stays, so reporting is off again after a restart.
                QMessageBox.warning(
                    self,
                    "Contribute Discovered Locations",
                    "Location sharing is on for now, "
                    "but the setting couldn't be saved, "
                    "so it will be off again the next time the app starts.",
                )
                return
            try:
                if not marker:
                    raise OSError("no data folder")
                with open(marker, "w", encoding="utf-8") as f:
                    f.write("Contribute Discovered Locations was turned off.\n")
                logging.info("Saved the reporting opt-out to %s", marker)
            except OSError as marker_error:
                logging.error(f"Failed to record the reporting opt-out: {marker_error}")
                QMessageBox.warning(
                    self,
                    "Contribute Discovered Locations",
                    "Location sharing is off now, but the setting couldn't be saved, "
                    "so it may turn back on the next time the app starts. Turn it off "
                    "again under Settings after restarting.",
                )
            return
        # Saved: the database holds the choice, so an old marker is no longer needed.
        if marker:
            try:
                os.remove(marker)
            except FileNotFoundError:
                pass
            except OSError as e:
                logging.warning(f"Could not remove the reporting opt-out marker: {e}")
                if enabled:
                    QMessageBox.warning(
                        self,
                        "Contribute Discovered Locations",
                        "Location sharing is on for this session only. The previous "
                        "opt-out could not be cleared, so sharing will be off after "
                        "restarting.",
                    )

    def prompt_first_run_reporting_choice(self) -> None:
        """Ask once whether to contribute discovered locations, and store it.

        Only invoked when no preference row exists yet (see
        :meth:`load_location_reporting_setting`). Whichever button the user
        picks is persisted, so this never asks again. Closing the dialog
        defaults to the privacy-preserving choice (No / do not share).
        """
        if getattr(self, "_reporting_terms_outdated", False):
            heading = (
                "The location-sharing terms have changed. Keep sharing discovered "
                "locations?"
            )
        else:
            heading = "Help keep the community map current?"
        enabled, credit_enabled, credit_name = self._ask_reporting_consent(
            "Contribute Discovered Locations?",
            heading,
            "Yes",
            "No",
            agree_is_default=True,
        )
        if enabled and not self._apply_consent_credit(credit_enabled, credit_name):
            # Same rule as the Settings toggle: sharing does not start when
            # the credit opt-out could not be stored anywhere.
            enabled = False
            QMessageBox.warning(
                self,
                "Contribute Discovered Locations",
                "Location sharing was not turned on because the credit setting "
                "could not be saved. Nothing was shared; please try again.",
            )
        self.toggle_location_reporting(enabled)
        self._reporting_pref_was_unset = False
        # Sync the menu check without re-triggering the persist handler. Use
        # the effective state, so the menu cannot disagree with the sender.
        if hasattr(self, "reporting_action") and self.reporting_action:
            self.reporting_action.blockSignals(True)
            self.reporting_action.setChecked(bool(self.location_reporting_enabled))
            self.reporting_action.blockSignals(False)

    def _load_report_credit(self) -> tuple[bool, str]:
        """Read the reporter-credit opt-in and name; off with no name when unset.

        Credit is on only when the user turned it on and a name is stored.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                stored = dict(
                    conn.cursor()
                    .execute(
                        "SELECT setting_name, setting_value FROM settings WHERE "
                        "setting_name IN "
                        "('report_credit_enabled', 'report_credit')"
                    )
                    .fetchall()
                )
            name = clean_report_credit(stored.get("report_credit"))
            enabled = str(stored.get("report_credit_enabled") or "0").strip() == "1"
            marker = self._report_credit_off_marker()
            if marker and os.path.exists(marker):
                enabled = False  # an opt-out the database couldn't save
            self._credit_read_failed = False
            return bool(enabled and name), name
        except sqlite3.Error as e:
            logging.warning(
                f"Could not read report credit; reports stay uncredited: {e}"
            )
            # The off returned below is a fallback, not a stored choice, so
            # agreeing to it has to save the opt-out (CodeRabbit on #71).
            self._credit_read_failed = True
        return False, ""

    @staticmethod
    def _report_credit_off_marker() -> str | None:
        """Path of the file that records a credit opt-out the database didn't save."""
        if not DB_PATH:
            return None
        return os.path.join(os.path.dirname(str(DB_PATH)), "report_credit_off")

    def _write_report_credit_off_marker(self) -> bool:
        """Record a credit opt-out outside the database; return True on success."""
        marker = self._report_credit_off_marker()
        try:
            if not marker:
                raise OSError("no data folder")
            with open(marker, "w", encoding="utf-8") as f:
                f.write("Reporter credit was turned off.\n")
        except OSError as e:
            logging.error(f"Failed to record the credit opt-out: {e}")
            return False
        return True

    def _set_report_credit_choice(self, enabled: bool, name: str) -> None:
        # Waits (at most REPORT_TIMEOUT) for a report already being sent, so
        # when this returns no later request uses the old choice.
        with self._report_send_lock:
            self.report_credit_choice = (enabled, name)  # one atomic replacement

    def save_report_credit(self, enabled: bool, name: str) -> bool:
        """Persist the reporter-credit choice; return True when it was saved.

        Turning credit on needs a name. The name is kept when credit is turned
        off, so turning it back on offers the same character again.

        Turning credit off always takes effect, even when the database write
        fails: the opt-out then applies in memory and is recorded in a marker
        file beside the database, which keeps credit off at startup until a
        later save succeeds. An opt-in or rename that fails before committing
        keeps the previous name.
        """
        with self._credit_save_lock:
            return self._save_report_credit_locked(enabled, name)

    def _save_report_credit_locked(
        self, enabled: bool, name: str, seq: int | None = None
    ) -> bool:
        name = clean_report_credit(name)
        enabled = bool(enabled and name)
        marker = self._report_credit_off_marker()
        committed_enabled = None
        try:
            with self._credit_db_lock:
                if enabled and seq is not None and seq != self._credit_save_seq:
                    # A newer Save replaced this one after the worker's first
                    # check, and that Save may already have written an opt-out
                    # row: committing the old name here would undo it.
                    return False
                with sqlite3.connect(DB_PATH) as conn:
                    upsert = """
                        INSERT INTO settings (setting_name, setting_value)
                        VALUES (?, ?)
                        ON CONFLICT(setting_name) DO UPDATE SET setting_value =
                        excluded.setting_value
                    """
                    # If there is a marker to clear, commit the name with
                    # credit off first. Removing the file must not activate
                    # credit by itself, even across a restart.
                    staged = False
                    if enabled and marker:
                        try:
                            os.lstat(marker)
                        except FileNotFoundError:
                            pass
                        except OSError:
                            staged = True  # cannot tell whether a marker exists
                        else:
                            staged = True
                    conn.execute(
                        upsert, ("report_credit_enabled", int(enabled and not staged))
                    )
                    conn.execute(upsert, ("report_credit", name))
                    conn.commit()
                    committed_enabled = enabled and not staged
                    if seq is not None:
                        self._credit_commit = (seq, committed_enabled)
                    marker_cleared = False
                    if marker and (staged or not enabled):
                        with self._credit_marker_lock:
                            # Only the latest save can clear an opt-out marker.
                            if seq is None or seq == self._credit_save_seq:
                                try:
                                    os.remove(marker)
                                except FileNotFoundError:
                                    marker_cleared = True
                                except OSError as e:
                                    logging.warning(
                                        "Could not remove the "
                                        f"credit opt-out marker: {e}"
                                    )
                                else:
                                    marker_cleared = True
                    if (
                            staged
                            and marker_cleared
                            and (seq is None or seq == self._credit_save_seq)
                    ):
                        conn.execute(upsert, ("report_credit_enabled", 1))
                        conn.commit()
                        committed_enabled = True
                        if seq is not None:
                            # noinspection PyUnreachableCode
                            self._credit_commit = (seq, True)
        except sqlite3.Error as e:
            logging.error(f"Failed to save report credit: {e}")
            if committed_enabled is None:
                if not enabled:
                    self._credit_opt_out_held = True
                    self._set_report_credit_choice(False, self.report_credit_choice[1])
                    self._write_report_credit_off_marker()
                return False
        if enabled and not committed_enabled and seq is not None:
            # Activation is finished and SQLite holds credit off. A report
            # in flight can still delay applying the result in memory.
            self._credit_failed_activation_seq = seq
        elif seq is None:
            # A direct save replaced what SQLite held for that activation, so
            # a later opt-out must be saved again (CWE-359, CodeRabbit on #85).
            self._credit_failed_activation_seq = 0
        return self._finish_report_credit_save(
            committed_enabled, name, seq, hold_off=enabled and not committed_enabled
        )

    def _finish_report_credit_save(
        self, enabled: bool, name: str, seq: int | None, *, hold_off: bool = False
    ) -> bool:
        """Apply a credit choice the database already holds; safe to repeat."""
        self._set_report_credit_choice(enabled, name)
        with self._credit_marker_lock:
            if seq is None or seq == self._credit_save_seq:
                self._credit_opt_out_held = hold_off
        # The name stays out of the log: users attach logs to public issues.
        logging.info("Report credit %s", "on" if enabled else "off")
        return not hold_off

    def _shown_report_credit(self) -> tuple[bool, str]:
        """The credit choice the opt-in dialog starts from.

        A save still waiting to apply is what the user last chose; otherwise
        the settled choice, shown as off while an opt-out is held.
        """
        if self._credit_save_seq != self._credit_applied_seq:
            return self._credit_pending_choice
        enabled, name = self.report_credit_choice
        if self._credit_opt_out_held:
            enabled = False  # an opt-out no saved opt-in has reversed
        return bool(enabled), name

    def _ask_reporting_consent(
        self,
        title: str,
        heading: str,
        agree_text: str,
        decline_text: str,
        agree_is_default: bool,
    ) -> tuple[bool, bool, str]:
        """Show the sharing terms with the optional reporter credit below them.

        Returns ``(agreed, credit_enabled, credit_name)``. Closing the dialog
        counts as not agreeing. Credit is its own checkbox: agreeing to share
        never turns it on. The name box lists the saved characters and also
        accepts a typed name, so a thrall's reports can credit a main that is
        not saved in the app.
        """
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        # Fit the screen both ways: the text scrolls only vertically.
        screen = dialog.screen()
        available_area = screen.availableGeometry() if screen else None
        available = available_area.height() if available_area else 768
        dialog_width = min(
            520, max(280, (available_area.width() if available_area else 1024) - 40)
        )
        dialog.setFixedWidth(dialog_width)
        layout = QVBoxLayout(dialog)

        # The text scrolls, so the controls below stay on screen with large
        # fonts or a short screen.
        text_box = QWidget()
        text_layout = QVBoxLayout(text_box)
        text_layout.setContentsMargins(0, 0, 0, 0)
        heading_label = QLabel(heading)
        heading_label.setWordWrap(True)
        heading_label.setStyleSheet("font-weight: bold;")
        text_layout.addWidget(heading_label)
        terms = QLabel(REPORTING_CONSENT_TEXT)
        terms.setWordWrap(True)
        text_layout.addWidget(terms)
        text_layout.addSpacing(8)  # the optional credit part starts here
        explanation = QLabel(REPORT_CREDIT_EXPLANATION)
        explanation.setWordWrap(True)
        text_layout.addWidget(explanation)
        text_scroll = QScrollArea()
        text_scroll.setWidgetResizable(True)
        text_scroll.setFrameShape(QFrame.Shape.NoFrame)
        text_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        text_scroll.setWidget(text_box)
        layout.addWidget(text_scroll)

        saved_enabled, saved_name = self._shown_report_credit()
        # What the user is shown; a pending save may settle while the dialog
        # is open, so an unchanged answer is judged against this, not later state.
        self._consent_dialog_credit = (bool(saved_enabled), saved_name)
        enabled_box = QCheckBox("Credit the locations I share to this character:")
        enabled_box.setChecked(bool(saved_enabled))
        layout.addWidget(enabled_box)

        name_box = QComboBox()
        name_box.setEditable(True)
        name_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        name_edit = name_box.lineEdit()
        if name_edit is not None:
            name_edit.setMaxLength(REPORT_CREDIT_MAX_LEN)
            name_edit.setPlaceholderText("Character name")
        names = []
        for character in getattr(self, "characters", None) or []:
            name = clean_report_credit(character.get("name"))
            if name and name not in names:
                names.append(name)
        name_box.addItems(names)
        current = saved_name or (
            clean_report_credit(
                (getattr(self, "selected_character", None) or {}).get("name")
            )
        )
        name_box.setCurrentText(current or (names[0] if names else ""))
        layout.addWidget(name_box)

        # Qt sizes a window from its labels' unwrapped hints, which clips
        # long wrapped text; reserve each label's wrapped height instead
        # (leaving room for the scroll bar).
        margins = layout.contentsMargins()
        text_width = (
            dialog_width
            - margins.left()
            - margins.right()
            - dialog.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        )
        for label in (heading_label, terms, explanation):
            label.setMinimumHeight(label.heightForWidth(text_width))
        # Show all the text when it fits; otherwise leave room on the screen
        # for the credit controls, the buttons and the title bar.
        controls = (
            enabled_box.sizeHint().height()
            + name_box.sizeHint().height()
            + QPushButton(agree_text).sizeHint().height()
            + 120
        )
        text_scroll.setFixedHeight(
            max(80, min(text_box.sizeHint().height(), available - controls))
        )

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        agree_button = QPushButton(agree_text)
        decline_button = QPushButton(decline_text)
        buttons.addWidget(agree_button)
        buttons.addWidget(decline_button)
        layout.addLayout(buttons)

        def update_state() -> None:
            """Enable the credit name field when attribution is selected."""
            name_box.setEnabled(enabled_box.isChecked())
            agree_button.setEnabled(
                not enabled_box.isChecked()
                or bool(clean_report_credit(name_box.currentText()))
            )

        enabled_box.toggled.connect(update_state)
        name_box.editTextChanged.connect(update_state)
        agree_button.clicked.connect(dialog.accept)
        decline_button.clicked.connect(dialog.reject)
        (agree_button if agree_is_default else decline_button).setDefault(True)
        update_state()

        agreed = dialog.exec() == QDialog.DialogCode.Accepted
        return agreed, enabled_box.isChecked(), name_box.currentText()

    def _apply_consent_credit(self, enabled: bool, name: str) -> bool:
        """Save the credit choice from the opt-in dialog; True when sharing may start.

        Keep sharing off if the previous name cannot be durably suppressed
        while saving the new choice.
        """
        clean_name = clean_report_credit(name)
        wanted = (bool(enabled and clean_name), clean_name)
        shown = (
            getattr(self, "_consent_dialog_credit", None) or self._shown_report_credit()
        )
        self._consent_dialog_credit = None
        seq = self._credit_save_seq
        if not wanted[0] and self._credit_failed_activation_seq == seq > 0:
            # SQLite already holds credit off for this failed activation. Show
            # the unchecked answer until the worker applies it (CodeRabbit on #85).
            self._credit_pending_choice = (False, self._credit_pending_choice[1])
            return True
        marker = self._report_credit_off_marker()
        # What is actually in effect now. A rename that failed while the dialog
        # was open leaves the older name settled, so accepting the name the
        # dialog showed must save it rather than resume sharing that credits
        # the older name the user never saw (Codex on #71).
        pending = self._credit_save_seq != self._credit_applied_seq
        settled = self._shown_report_credit()
        unchanged = wanted == shown
        both_off = not wanted[0] and not shown[0]
        # An opt-out held only in memory (neither the database nor the marker
        # took it) is saved again even though the answer looks unchanged.
        committed_off = self._credit_applied_seq == seq > 0 and self._credit_commit == (
            seq,
            False,
        )
        retry_unsaved_opt_out = (
            not wanted[0]
            and self._credit_opt_out_held
            and not committed_off
            and not (marker and os.path.exists(marker))
        )
        read_failed_off = (
            not wanted[0]
            and not committed_off
            and getattr(self, "_credit_read_failed", False)
        )
        # With credit off the name box is only a prefill, so two offs match
        # whatever each carries; saving then would store a name nobody chose
        # and later dialogs would offer it (Devin on #71).
        matches_settled = wanted == settled or (both_off and not settled[0])
        needs_save = not (
                (unchanged or both_off)
                and matches_settled
                and not retry_unsaved_opt_out
                and not read_failed_off
        )
        if needs_save:
            self._start_report_credit_save(*wanted)
        if wanted[0] and (needs_save or pending):
            with self._credit_marker_lock:
                # A pending save suppresses live credit. Before enabling
                # sharing, also suppress the old name on restart. The live
                # choice can still be waiting on a report after SQLite commits.
                committed = (
                    self._credit_pending_choice == wanted
                    and self._credit_commit == (self._credit_save_seq, True)
                )
                if not committed and (
                        self.report_credit_choice[0]
                        or pending
                        or getattr(self, "_credit_read_failed", False)
                ):
                    if (
                            not (marker and os.path.exists(marker))
                            and not self._write_report_credit_off_marker()
                    ):
                        return False
                    self._credit_opt_out_held = True
        if needs_save and not wanted[0] and not (marker and os.path.exists(marker)):
            # The marker couldn't be written. Sharing is about to be saved as
            # on, so store the opt-out now too: a crash before the worker
            # saves must not restart with sharing on and the old credit on.
            try:
                stored = self._save_credit_off_now()
            except Exception as e:
                logging.error("Credit opt-out save failed: %s", type(e).__name__)
                stored = False
            if not stored:
                # The opt-out exists nowhere durable. The caller keeps sharing
                # off rather than start it with the credit the user just
                # unchecked, which a restart would apply again.
                return False
        return True

    def _save_credit_off_now(self) -> bool:
        """Store only report_credit_enabled = 0; the worker saves the rest.

        Takes the short settings-write lock, not the credit-save lock: a save
        that already passed its sequence check re-checks it under this same
        lock before it writes, so it cannot commit the enabled name after this
        row and leave sharing on with the credit the user just turned off if
        the app is killed before the newer worker runs (CodeRabbit on #71).
        Holding it never waits for a report being sent. This path only runs
        when the opt-out marker could not be written, so the database row is
        the only durable record of the opt-out. Returns True when the row is
        on disk, so the caller can keep sharing off rather than start it with
        an opt-out that exists nowhere.
        """
        with self._credit_db_lock:
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    conn.execute(
                        """
                        INSERT INTO settings (setting_name, setting_value)
                        VALUES ('report_credit_enabled', 0)
                        ON CONFLICT(setting_name) DO UPDATE SET setting_value =
                        excluded.setting_value
                        """
                    )
                    conn.commit()
            except sqlite3.Error as e:
                logging.error(f"Failed to save the credit opt-out: {e}")
                return False
        return True

    def _start_report_credit_save(self, enabled: bool, name: str) -> None:
        """Save the credit choice on a worker thread.

        The save waits for any report already being sent (see
        :meth:`_set_report_credit_choice`), which can take as long as that
        request, so it must not run on the Qt thread. The result comes back
        through :attr:`report_credit_saved`.

        Saves apply in the order the user made them: each gets a sequence
        number here, and a worker whose save was superseded skips it. An
        opt-out is recorded in the marker file before the worker starts, so
        it survives the app closing (or being killed) mid-save; the worker
        thread is also non-daemon, so a normal exit waits for it.
        """
        clean_name = clean_report_credit(name)
        self._credit_pending_choice = (bool(enabled and clean_name), clean_name)
        with self._credit_marker_lock:
            self._credit_save_seq += (
                1  # from here, reports go uncredited until it applies
            )
            seq = self._credit_save_seq
            if not (enabled and clean_name):
                self._credit_opt_out_held = True
                self._write_report_credit_off_marker()
        if not getattr(self, "_credit_save_connected", False):
            self.report_credit_saved.connect(
                self._on_report_credit_saved, Qt.ConnectionType.QueuedConnection
            )
            self._credit_save_connected = True

        def _run() -> None:
            with self._credit_save_lock:
                if seq != self._credit_save_seq:
                    # A later Save replaced this one. An opt-out is still
                    # written unless a later save already reached the database,
                    # so it holds if that later save fails before committing.
                    if not (enabled and clean_name) and self._credit_commit[0] < seq:
                        try:
                            self._save_report_credit_locked(False, name, seq)
                        except Exception as e:  # the marker written above still holds
                            logging.error(
                                "Report credit save failed: %s", type(e).__name__
                            )
                    return
                try:
                    saved = self._save_report_credit_locked(enabled, name, seq)
                except Exception as e:
                    # Anything besides a database error (handled inside) must
                    # still settle this save and warn the user; otherwise
                    # reports stay uncredited for the session (AUD-073). Only
                    # the type is logged so the credited name stays out.
                    logging.error("Report credit save failed: %s", type(e).__name__)
                    saved = False
                    committed_seq, committed_enabled = self._credit_commit
                    if committed_seq == seq:
                        # The database already holds this choice, so finish
                        # applying it rather than warn that nothing changed.
                        try:
                            saved = self._finish_report_credit_save(
                                committed_enabled,
                                clean_name,
                                seq,
                                hold_off=bool(
                                    enabled and clean_name and not committed_enabled
                                ),
                            )
                        except Exception as retry_error:
                            logging.error(
                                "Report credit save failed: %s",
                                type(retry_error).__name__,
                            )
                if not saved and enabled and clean_name:
                    # A failed opt-in or rename can leave the older name
                    # settled. Keep reports uncredited, in memory and with the
                    # marker that _load_report_credit honors at startup. Only
                    # the latest save may do this: a newer one decides
                    # instead, and a later successful save clears both.
                    with self._credit_marker_lock:
                        hold = seq == self._credit_save_seq
                        if hold:
                            self._credit_opt_out_held = True
                            if self._credit_commit != (seq, False):
                                self._write_report_credit_off_marker()
                    if hold:
                        # Let any in-flight report finish before settling the
                        # failure. Keep the locks separate so sends don't wait
                        # for marker I/O and new saves don't wait for a POST.
                        with self._report_send_lock:
                            pass
                self._credit_applied_seq = seq
            self.report_credit_saved.emit(saved, bool(enabled), seq)

        self._credit_save_thread = threading.Thread(
            target=_run, name="report-credit-save", daemon=False
        )
        self._credit_save_thread.start()

    def _on_report_credit_saved(
        self, saved: bool, wanted_enabled: bool, seq: int = 0
    ) -> None:
        """Qt thread: tell the user when a credit choice couldn't be saved."""
        if saved or (seq and seq != self._credit_save_seq):
            return  # saved, or a later Save replaced this one
        if wanted_enabled and self._credit_opt_out_held:
            marker = self._report_credit_off_marker()
            if self.location_reporting_enabled:
                message = (
                    "Could not save the credit setting, so credit stays off: "
                    "reports are shared without a name until it is saved."
                )
            else:
                message = (
                    "Could not save the credit setting, so credit stays off "
                    "until it is saved."
                )
            if self._credit_commit != (seq, False) and not (
                    marker and os.path.exists(marker)
            ):
                # The earlier opt-out never reached the database or the marker.
                message += (
                    " Turning credit off couldn't be recorded either, so it may "
                    "turn back on after a restart; check the credit choice under "
                    "Settings → Contribute Discovered Locations after restarting."
                )
        elif wanted_enabled:
            message = "Could not save the credit setting, so it was not changed."
        else:
            message = (
                "Credit is off now, but the setting couldn't be saved to the "
                "database. It stays off after a restart unless that couldn't be "
                "recorded either; check the credit choice under Settings → "
                "Contribute Discovered Locations after restarting."
            )
        QMessageBox.warning(self, "Contribute Discovered Locations", message)

    @staticmethod
    def _get_or_create_client_id() -> str:
        """Return the anonymous reporting ID for this installation, creating one if
        needed.

        A random UUID stored in ``settings``; it identifies the installation for
        server-side rate limiting/dedupe only. It is never tied to the user's
        email, character, or any personal data.
        """
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                row = cur.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'client_id'"
                ).fetchone()
                if row and row[0]:
                    return str(row[0])
                new_id = uuid.uuid4().hex
                cur.execute(
                    """
                    INSERT INTO settings (setting_name, setting_value)
                    VALUES ('client_id', ?)
                    ON CONFLICT(setting_name) DO UPDATE SET setting_value =
                    excluded.setting_value
                    """,
                    (new_id,),
                )
                conn.commit()
                return new_id
        except sqlite3.Error as e:
            logging.warning(f"Could not persist client_id; using ephemeral id: {e}")
            return uuid.uuid4().hex


# -----------------------
# Database Viewer Class
# -----------------------


class DatabaseViewer(QDialog):
    """
    Graphical interface for viewing SQLite database tables in grouped tabbed layout.
    """

    TAB_GROUPS = {
        "App Info": [
            "rows",
            "columns",
            "settings",
            "last_active_character",
            "cookies",
            "css_profiles",
            "custom_css",
            "color_mappings",
            "discord_servers",
            "powers",
            "shop_items",
        ],
        "Character Info": ["characters", "coins", "destinations"],
        "Building Info": [
            "banks",
            "placesofinterest",
            "taverns",
            "transits",
            "userbuildings",
            "shops",
            "guilds",
        ],
    }

    # Columns that can hold a password or session cookie in plaintext (SQLite
    # credential storage, or a legacy row whose keyring migration failed).
    SECRET_COLUMNS = {
        "characters": frozenset({"password"}),
        "cookies": frozenset({"value"}),
    }
    HIDDEN_VALUE = "•••••• (hidden)"

    def __init__(
        self, db_connection, parent=None, color_mappings: dict | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("SQLite Database Viewer")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.setGeometry(100, 100, 800, 600)

        self.db_connection = db_connection
        self.cursor = db_connection.cursor()
        self.color_mappings = color_mappings or {}

        main_layout = QVBoxLayout(self)
        self.parent_tab_widget = QTabWidget()
        main_layout.addWidget(self.parent_tab_widget)
        if IS_ANDROID:
            # Phones and tablets have no window title-bar close control.
            close_button = QPushButton("Close")
            close_button.setMinimumHeight(52)
            close_button.clicked.connect(self.close)
            main_layout.addWidget(close_button)

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

        try:
            self.cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            all_tables = [row[0] for row in self.cursor.fetchall()]
        except sqlite3.Error as e:
            logging.error(f"Failed to load tables: {e}")
            QMessageBox.critical(self, "Error", "Failed to load database tables.")
            return

        # Track added tables
        added_tables = set()

        for group_name, table_list in self.TAB_GROUPS.items():
            child_tab_widget = QTabWidget()
            for table in table_list:
                if table in all_tables:
                    column_names, data = self.get_table_data(table)
                    self.add_table_tab(child_tab_widget, table, column_names, data)
                    added_tables.add(table)
            self.parent_tab_widget.addTab(child_tab_widget, group_name)

        # Add remaining tables to 'Other' tab
        other_tab_widget = QTabWidget()
        remaining_tables: list[str] = sorted(set(all_tables) - added_tables)
        for table in remaining_tables:
            column_names, data = self.get_table_data(table)
            self.add_table_tab(other_tab_widget, table, column_names, data)
        if remaining_tables:
            self.parent_tab_widget.addTab(other_tab_widget, "Other")

        logging.debug(f"Loaded {len(all_tables)} tables into grouped viewer")

    def get_table_data(self, table_name: str) -> tuple[list[str], list[tuple]]:
        """Read the selected table for the database viewer."""
        try:
            self.cursor.execute(f"PRAGMA table_info(`{table_name}`)")
            column_names = [col[1] for col in self.cursor.fetchall()]
            self.cursor.execute(f"SELECT * FROM `{table_name}`")
            data = self.cursor.fetchall()
            return column_names, data
        except sqlite3.Error as e:
            logging.error(f"Failed to fetch data for table '{table_name}': {e}")
            return [], []

    def add_table_tab(
        self,
        tab_widget: QTabWidget,
        table_name: str,
        column_names: list[str],
        data: list[tuple],
    ) -> None:
        """Render rows in a new tab while masking credential columns."""
        table_widget = QTableWidget()
        table_widget.setRowCount(len(data))
        table_widget.setColumnCount(len(column_names))
        table_widget.setHorizontalHeaderLabels(column_names)

        hidden_columns = self.SECRET_COLUMNS.get(table_name, frozenset())
        for row_idx, row_data in enumerate(data):
            for col_idx, value in enumerate(row_data):
                if column_names[col_idx] in hidden_columns and value not in (None, ""):
                    # Never show stored passwords or cookie values on screen (CWE-200).
                    value = self.HIDDEN_VALUE
                if (
                        table_name == "shops"
                        and column_names[col_idx] in {"Column", "Row"}
                        and value == "NA"
                ):
                    value = ""
                table_widget.setItem(
                    row_idx, col_idx, QTableWidgetItem(str(value or ""))
                )

        table_widget.resizeColumnsToContents()
        tab_widget.addTab(table_widget, table_name)
        logging.debug(f"Added tab for table '{table_name}' with {len(data)} rows")

    def closeEvent(self, event) -> None:
        """Release window resources before accepting the close request."""
        try:
            self.cursor.close()
            self.db_connection.close()
            logging.debug("Database connection closed")
        except sqlite3.Error as e:
            logging.error(f"Failed to close database connection: {e}")
        event.accept()


# -----------------------
# Character Dialog Class
# -----------------------


class CharacterDialog(QDialog):
    """
    Dialog for adding or editing a character.

    This dialog is UI-only and does not write to the database.
    The caller is responsible for persisting changes.
    """

    def __init__(
        self,
        parent=None,
        character: dict | None = None,
        color_mappings: dict | None = None,
    ):
        super().__init__(parent)

        self._is_edit = character is not None
        self._original_name = character["name"] if character else None

        self.setWindowTitle("Edit Character" if self._is_edit else "Add Character")
        self.setWindowIcon(APP_ICON)

        self.color_mappings = color_mappings or {}

        # -----------------------
        # Input Fields
        # -----------------------

        self.name_edit = QLineEdit()
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)

        if self._is_edit and character is not None:
            self.name_edit.setText(character["name"])
            self.name_edit.setEnabled(False)  # Prevent accidental renames
            self.password_edit.setPlaceholderText(
                "Enter new password (leave blank to keep existing)"
            )
        else:
            self.password_edit.setPlaceholderText("Enter password")

        # -----------------------
        # Layout
        # -----------------------

        form_layout = QFormLayout()
        form_layout.addRow("Name:", self.name_edit)
        form_layout.addRow("Password:", self.password_edit)

        button_layout = QHBoxLayout()
        self.ok_button = QPushButton("Save" if self._is_edit else "Add")
        self.cancel_button = QPushButton("Close" if IS_ANDROID else "Cancel")
        if IS_ANDROID:
            self.ok_button.setMinimumHeight(48)
            self.cancel_button.setMinimumHeight(48)
            screen = QApplication.primaryScreen()
            if screen is not None:
                self.setMinimumWidth(
                    min(300, screen.availableSize().width() - 24)
                )
        button_layout.addWidget(self.ok_button)
        button_layout.addWidget(self.cancel_button)

        form_layout.addRow(button_layout)
        self.setLayout(form_layout)

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

        # -----------------------
        # Signals
        # -----------------------

        self.ok_button.clicked.connect(self.validate_and_accept)
        self.cancel_button.clicked.connect(self.reject)

    # -----------------------
    # Public API
    # -----------------------

    def get_result(self) -> dict:
        """
        Return the dialog result data.

        Returns:
            dict with keys: name, password (password may be None)
        """
        password = self.password_edit.text().strip()
        return {
            "name": self.name_edit.text().strip(),
            "password": password if password else None,
        }

    # -----------------------
    # Validation
    # -----------------------

    def validate_and_accept(self) -> None:
        """Accept the dialog only when the character details are valid."""
        name = self.name_edit.text().strip()
        password = self.password_edit.text().strip()

        if not name:
            QMessageBox.warning(
                self,
                "Validation Error",
                "Character name cannot be empty.",
            )
            return

        if not self._is_edit and not password:
            QMessageBox.warning(
                self,
                "Validation Error",
                "Password cannot be empty when creating a character.",
            )
            return

        self.accept()


# -----------------------
# Theme Customization Dialog
# -----------------------


class ThemeCustomizationDialog(QDialog):
    """
    Dialog for customizing application theme colors for UI and minimap elements.
    """

    def __init__(self, parent=None, color_mappings: dict | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Theme Customization")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.setMinimumSize(400, 300)

        self.color_mappings = color_mappings.copy() if color_mappings else {}
        self.changed_minimap_elements: set[str] = set()

        # Main layout
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        if IS_ANDROID:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            scroll.setWidget(self.tabs)
            layout.addWidget(scroll)
        else:
            layout.addWidget(self.tabs)

        # Tabs
        self.ui_tab = QWidget()
        self.minimap_tab = QWidget()
        self.tabs.addTab(self.ui_tab, "UI, Buttons, and Text")
        self.tabs.addTab(self.minimap_tab, "Minimap Content")

        self.setup_ui_tab()
        self.setup_minimap_tab()

        # Buttons
        button_layout = QHBoxLayout()
        save_button = QPushButton("Save", self)
        cancel_button = QPushButton("Close" if IS_ANDROID else "Cancel", self)
        save_button.clicked.connect(self.accept)
        cancel_button.clicked.connect(self.reject)
        if IS_ANDROID:
            save_button.setMinimumHeight(52)
            cancel_button.setMinimumHeight(52)
        button_layout.addWidget(save_button)
        button_layout.addWidget(cancel_button)
        layout.addLayout(button_layout)

        apply_theme_to_widget(self, self.color_mappings)
        logging.debug("Theme customization dialog initialized")

    def setup_ui_tab(self) -> None:
        """Build controls for the application colors."""
        layout = QGridLayout(self.ui_tab)
        ui_elements = [
            "background",
            "text_color",
            "button_color",
            "button_hover_color",
            "button_pressed_color",
            "button_border_color",
        ]

        for idx, elem in enumerate(ui_elements):
            color_square = QLabel(self.ui_tab)
            color_square.setFixedSize(20, 20)
            color = self.color_mappings.get(elem, PySide6.QtGui.QColor("white"))
            pixmap = PySide6.QtGui.QPixmap(20, 20)
            pixmap.fill(color)
            color_square.setPixmap(pixmap)

            color_button = QPushButton("Change Color", self.ui_tab)
            color_button.clicked.connect(
                lambda _, e=elem, sq=color_square: self.change_color(e, sq)
            )

            layout.addWidget(
                QLabel(f"{elem.replace('_', ' ').capitalize()}:", self.ui_tab), idx, 0
            )
            layout.addWidget(color_square, idx, 1)
            layout.addWidget(color_button, idx, 2)

    def setup_minimap_tab(self) -> None:
        """Build controls for minimap colors."""
        layout = QGridLayout(self.minimap_tab)
        minimap_elements = [
            "bank",
            "tavern",
            "transit",
            "user_building",
            "shop",
            "guild",
            "placesofinterest",
        ]

        for idx, elem in enumerate(minimap_elements):
            color_square = QLabel(self.minimap_tab)
            color_square.setFixedSize(20, 20)
            color = self.color_mappings.get(elem, PySide6.QtGui.QColor("white"))
            pixmap = PySide6.QtGui.QPixmap(20, 20)
            pixmap.fill(color)
            color_square.setPixmap(pixmap)

            color_button = QPushButton("Change Color", self.minimap_tab)
            color_button.clicked.connect(
                lambda _, e=elem, sq=color_square: self.change_color(e, sq)
            )

            layout.addWidget(QLabel(f"{elem.capitalize()}:", self.minimap_tab), idx, 0)
            layout.addWidget(color_square, idx, 1)
            layout.addWidget(color_button, idx, 2)

    def change_color(self, element_name: str, color_square: QLabel) -> None:
        """Apply the selected color to the corresponding preview."""
        color = QColorDialog.getColor(
            self.color_mappings.get(element_name, PySide6.QtGui.QColor("white")), self
        )
        if color.isValid():
            self.color_mappings[element_name] = color
            if element_name in {
                "bank",
                "tavern",
                "transit",
                "user_building",
                "shop",
                "guild",
                "placesofinterest",
            }:
                self.changed_minimap_elements.add(element_name)
            pixmap = PySide6.QtGui.QPixmap(20, 20)
            pixmap.fill(color)
            color_square.setPixmap(pixmap)
            logging.debug(f"Changed color for '{element_name}' to {color.name()}")


# -----------------------
# CSS Customization Dialog (Two-Factor)
# -----------------------


class CSSCustomizationDialog(QDialog):
    """
    Two-mode CSS customization dialog.

    - Simple Mode: GUI controls for non-CSS users
    - Advanced Mode: Full raw CSS editor

    CSS text is the single source of truth.
    Database writes occur ONLY on Apply.
    """

    SIMPLE = 0
    ADVANCED = 1

    def __init__(
        self,
        parent: QWidget | None = None,
        current_profile: str | None = None,
        color_mappings: dict | None = None,
    ) -> None:
        super().__init__(parent)

        self.parent = parent
        self.color_mappings = color_mappings or {}
        self.current_profile = current_profile or self._load_current_profile()

        self.setWindowTitle("CSS Customization")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.resize(900, 600)

        # ---- CSS state ----
        self._original_css = self._load_css_from_db(self.current_profile)
        self._working_css = self._original_css

        self._build_ui()

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

        logging.debug(
            "CSSCustomizationDialog initialized (profile=%s)",
            self.current_profile,
        )

    # =====================================================
    # UI
    # =====================================================

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        # ---- Profile + Mode Bar ----
        self.mode_selector = QComboBox()
        self.mode_selector.addItems(["Simple", "Advanced"])
        self.mode_selector.currentIndexChanged.connect(self._switch_mode)

        if IS_ANDROID:
            # Phones: split the profile row and the mode row so nothing is cut
            # off at the right edge.
            profile_row = QHBoxLayout()
            profile_row.addWidget(QLabel("Profile:"))
            self.profile_dropdown = QComboBox()
            self.profile_dropdown.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            self.profile_dropdown.setMinimumContentsLength(4)
            self.profile_dropdown.setMinimumWidth(0)
            self.profile_dropdown.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            self._load_profiles()
            self.profile_dropdown.setCurrentText(self.current_profile)
            self.profile_dropdown.currentTextChanged.connect(
                self._on_profile_changed
            )
            profile_row.addWidget(self.profile_dropdown, 1)
            new_btn = QPushButton("New")
            new_btn.clicked.connect(self._create_profile)
            new_btn.setMinimumHeight(48)
            profile_row.addWidget(new_btn)
            delete_btn = QPushButton("Delete")
            delete_btn.clicked.connect(self._delete_profile)
            delete_btn.setMinimumHeight(48)
            profile_row.addWidget(delete_btn)
            layout.addLayout(profile_row)

            mode_row = QHBoxLayout()
            mode_row.addWidget(QLabel("Mode:"))
            self.mode_selector.setMinimumHeight(48)
            self.mode_selector.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            mode_row.addWidget(self.mode_selector, 1)
            layout.addLayout(mode_row)
        else:
            top_bar = QHBoxLayout()

            top_bar.addWidget(QLabel("Profile:"))

            self.profile_dropdown = QComboBox()
            self._load_profiles()
            self.profile_dropdown.setCurrentText(self.current_profile)
            self.profile_dropdown.currentTextChanged.connect(
                self._on_profile_changed
            )
            top_bar.addWidget(self.profile_dropdown)

            new_btn = QPushButton("New")
            new_btn.clicked.connect(self._create_profile)
            top_bar.addWidget(new_btn)

            delete_btn = QPushButton("Delete")
            delete_btn.clicked.connect(self._delete_profile)
            top_bar.addWidget(delete_btn)

            top_bar.addStretch()

            top_bar.addWidget(QLabel("Mode:"))
            top_bar.addWidget(self.mode_selector)

            layout.addLayout(top_bar)

        # ---- Editor Stack ----
        self.editor_stack = QStackedWidget()

        self.simple_editor = QWidget()
        self.advanced_editor = QTextEdit()

        self._build_simple_editor()
        self._build_advanced_editor()

        self.editor_stack.addWidget(self.simple_editor)
        self.editor_stack.addWidget(self.advanced_editor)

        layout.addWidget(self.editor_stack)

        # ---- Buttons ----
        load_btn = QPushButton("Load .css")
        load_btn.clicked.connect(self._load_css_file)

        save_btn = QPushButton("Save .css")
        save_btn.clicked.connect(self._save_css_file)

        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(self._apply_changes)

        cancel_btn = QPushButton("Close" if IS_ANDROID else "Cancel")
        cancel_btn.clicked.connect(self.reject)

        if IS_ANDROID:
            # Phones: two rows of two buttons so all buttons stay on screen.
            button_bar = QGridLayout()
            for btn in (load_btn, save_btn, apply_btn, cancel_btn):
                btn.setMinimumHeight(52)
                btn.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
                )
            button_bar.addWidget(load_btn, 0, 0)
            button_bar.addWidget(save_btn, 0, 1)
            button_bar.addWidget(apply_btn, 1, 0)
            button_bar.addWidget(cancel_btn, 1, 1)
            layout.addLayout(button_bar)
        else:
            button_bar = QHBoxLayout()
            button_bar.addWidget(load_btn)
            button_bar.addWidget(save_btn)
            button_bar.addStretch()
            button_bar.addWidget(apply_btn)
            button_bar.addWidget(cancel_btn)
            layout.addLayout(button_bar)

        # Start in Simple Mode
        self._switch_mode(self.SIMPLE)

    # =====================================================
    # Simple Mode (GUI)
    # =====================================================

    def _build_simple_editor(self) -> None:
        layout = QFormLayout(self.simple_editor)

        bg_btn = QPushButton("Change Background Color")
        bg_btn.clicked.connect(lambda: self._pick_color("BODY", "background-color"))

        text_btn = QPushButton("Change Text Color")
        text_btn.clicked.connect(lambda: self._pick_color("BODY", "color"))

        link_btn = QPushButton("Change Link Color")
        link_btn.clicked.connect(lambda: self._pick_color("A", "color"))

        layout.addRow("Page Background:", bg_btn)
        layout.addRow("Text Color:", text_btn)
        layout.addRow("Link Color:", link_btn)

        note = QLabel(
            "Simple Mode modifies common visual elements safely.\n"
            "Switch to Advanced Mode for full control."
        )
        note.setWordWrap(True)
        layout.addRow(note)

    def _pick_color(self, selector: str, prop: str) -> None:
        color = QColorDialog.getColor(self)
        if not color.isValid():
            return

        self._set_css_property(selector, prop, color.name())
        self._sync_advanced_editor()

    # =====================================================
    # Advanced Mode (Raw CSS)
    # =====================================================

    def _build_advanced_editor(self) -> None:
        self.advanced_editor.setFontFamily("Courier")
        self.advanced_editor.setFontPointSize(10)
        self.advanced_editor.setPlainText(self._working_css)
        self.advanced_editor.textChanged.connect(self._on_advanced_changed)

    def _on_advanced_changed(self) -> None:
        self._working_css = self.advanced_editor.toPlainText()

    def _sync_advanced_editor(self) -> None:
        self.advanced_editor.blockSignals(True)
        self.advanced_editor.setPlainText(self._working_css)
        self.advanced_editor.blockSignals(False)

    # =====================================================
    # Mode Switching
    # =====================================================

    def _switch_mode(self, index: int) -> None:
        self.editor_stack.setCurrentIndex(index)
        if index == self.ADVANCED:
            self._sync_advanced_editor()

    # =====================================================
    # CSS Manipulation (Core Helper)
    # =====================================================

    def _set_css_property(
        self,
        selector: str,
        property_name: str,
        value: str,
    ) -> None:
        """
        Insert or update a single CSS property in a selector block
        without disturbing other rules.
        """
        css = self._working_css

        block_re = re.compile(
            rf"({re.escape(selector)}\s*\{{)([^}}]*)(\}})",
            re.IGNORECASE | re.MULTILINE,
        )

        match = block_re.search(css)

        if match:
            before, body, after = match.groups()

            prop_re = re.compile(
                rf"{re.escape(property_name)}\s*:\s*[^;]+;",
                re.IGNORECASE,
            )

            if prop_re.search(body):
                body = prop_re.sub(
                    f"{property_name}: {value};",
                    body,
                )
            else:
                body = body.rstrip() + f"\n  {property_name}: {value};"

            css = css[: match.start()] + before + body + after + css[match.end():]

        else:
            css += f"\n{selector} {{\n  {property_name}: {value};\n}}\n"

        self._working_css = css

    # =====================================================
    # Apply / Cancel
    # =====================================================

    def _apply_changes(self) -> None:
        css = self._working_css.strip()

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                unchanged = css == (self._original_css or "").strip()
                if unchanged and css_profile_file(conn, self.current_profile):
                    # Applying a bundled theme as-is keeps it pointing at the
                    # shipped file, so later app updates to that file apply.
                    css = resolve_css_profile(conn, self.current_profile)
                else:
                    # An edited bundled theme becomes an ordinary stored profile.
                    cur.execute(
                        "DELETE FROM settings WHERE setting_name = ?",
                        (CSS_PROFILE_FILE_PREFIX + self.current_profile,),
                    )
                    cur.execute(
                        "DELETE FROM custom_css WHERE profile_name = ?",
                        (self.current_profile,),
                    )

                    rules = re.findall(
                        r"([^{]+){([^}]+)}",
                        css,
                        re.DOTALL,
                    )

                    cur.executemany(
                        """
                        INSERT INTO custom_css (profile_name, element, value)
                        VALUES (?, ?, ?)
                        """,
                        [
                            (self.current_profile, sel.strip(), body.strip())
                            for sel, body in rules
                        ],
                    )

                cur.execute(
                    """
                    INSERT OR REPLACE INTO settings (setting_name, setting_value)
                    VALUES ('css_profile', ?)
                    """,
                    (self.current_profile,),
                )

                conn.commit()

            if self.parent:
                parent = cast("RBCCommunityMap", self.parent)
                parent.current_css_profile = self.current_profile
                parent.apply_custom_css(css)
                # Keep the native minimap synchronized with the CSS profile
                # just written, not only with the profile loaded at startup.
                parent.apply_minimap_colors_from_css()
                if parent.character_x is not None and parent.character_y is not None:
                    parent.update_minimap()
                parent.website_frame.reload()

            self.accept()
            logging.info("CSS applied successfully")

        except sqlite3.Error as e:
            QMessageBox.critical(self, "Error", str(e))

    # =====================================================
    # File I/O
    # =====================================================

    def _load_css_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load CSS", "", "CSS Files (*.css)")
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    self._working_css = f.read()
                    self._sync_advanced_editor()
            except IOError as e:
                QMessageBox.critical(self, "Error", str(e))

    def _save_css_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save CSS", "", "CSS Files (*.css)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self._working_css)
            except IOError as e:
                QMessageBox.critical(self, "Error", str(e))

    # =====================================================
    # Profile Handling
    # =====================================================

    @staticmethod
    def _load_current_profile() -> str:
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT setting_value FROM settings WHERE setting_name = "
                    "'css_profile'"
                )
                row = cur.fetchone()
                return row[0] if row else "Default"
        except sqlite3.Error:
            return "Default"

    def _load_profiles(self) -> None:
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                cur.execute("SELECT profile_name FROM css_profiles")
                profiles = sorted((r[0] for r in cur.fetchall()), key=str.casefold)
            self.profile_dropdown.clear()
            self.profile_dropdown.addItems(profiles)
        except sqlite3.Error as e:
            logging.error("Failed to load CSS profiles: %s", e)

    def _create_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "New Profile", "Profile name:")
        if ok and name:
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    cur = conn.cursor()
                    cur.execute(
                        "INSERT OR IGNORE INTO css_profiles (profile_name) VALUES (?)",
                        (name,),
                    )
                    conn.commit()
                self._load_profiles()
                self.profile_dropdown.setCurrentText(name)
            except sqlite3.Error as e:
                QMessageBox.critical(self, "Error", str(e))

    def _delete_profile(self) -> None:
        profile = self.profile_dropdown.currentText()
        if profile == "Default":
            QMessageBox.warning(self, "Warning", "Default profile cannot be deleted.")
            return

        if (
                QMessageBox.question(
                    self,
                    "Confirm",
                    f"Delete profile '{profile}'?",
                )
                != QMessageBox.StandardButton.Yes
        ):
            return

        try:
            with sqlite3.connect(DB_PATH) as conn:
                cur = conn.cursor()
                cur.execute(
                    "DELETE FROM css_profiles WHERE profile_name = ?",
                    (profile,),
                )
                cur.execute(
                    "DELETE FROM custom_css WHERE profile_name = ?",
                    (profile,),
                )
                # Drop any bundled-file mapping. The seeded marker stays, so a
                # deleted bundled theme is not recreated on the next launch.
                cur.execute(
                    "DELETE FROM settings WHERE setting_name = ?",
                    (CSS_PROFILE_FILE_PREFIX + profile,),
                )
                # Deleting the active profile switches the app back to Default;
                # otherwise every page load would ask for a profile that no
                # longer exists and get no stylesheet.
                cur.execute(
                    "UPDATE settings SET setting_value = 'Default' "
                    "WHERE setting_name = 'css_profile' AND setting_value = ?",
                    (profile,),
                )
                was_active = cur.rowcount > 0
                conn.commit()
            self._load_profiles()
            self.profile_dropdown.setCurrentText("Default")
            if was_active and self.parent:
                parent = cast("RBCCommunityMap", self.parent)
                # Same path as a profile switch: page CSS, minimap colors and
                # the window palette all follow Default again.
                parent.switch_css_profile("Default")
                # Reload so the deleted theme's injected stylesheet is dropped.
                parent.website_frame.reload()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Error", str(e))

    def _on_profile_changed(self, profile: str) -> None:
        self.current_profile = profile
        self._original_css = self._load_css_from_db(profile)
        self._working_css = self._original_css
        self._sync_advanced_editor()

    @staticmethod
    def _load_css_from_db(profile: str) -> str:
        try:
            with sqlite3.connect(DB_PATH) as conn:
                return resolve_css_profile(conn, profile)
        except sqlite3.Error:
            return ""


# -----------------------
# Set Destination Dialog
# -----------------------


class SetDestinationDialog(QDialog):
    """
    Dialog for selecting and setting a destination on the map.

    UI-focused: persists destinations and triggers minimap refresh via parent.
    """

    _external_destination_item: tuple[str, tuple[int, int]] | None
    next_shop_update: datetime | None
    next_guild_update: datetime | None

    RECENT_PLACEHOLDER = "Select a recent destination"
    DEST_PLACEHOLDER = "Select a destination"

    def __init__(
        self,
        parent: QWidget | None = None,
        color_mappings: dict | None = None,
    ) -> None:
        super().__init__(parent)

        self.parent = cast("RBCCommunityMap", parent) if parent else None
        self.color_mappings = color_mappings or {}

        self.setWindowTitle("Set Destination")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            # Phones: use the full screen and scroll if the content is taller
            # than the display.
            self.setWindowState(
                self.windowState() | Qt.WindowState.WindowMaximized
            )
        else:
            self.resize(650, 300)

        logging.debug("SetDestinationDialog initialized")

        self._picker_reload_pending = False
        self._picker_map_generation = None
        self._build_ui()
        self._setup_timers()
        if not self._populate_all_dropdowns():
            self._picker_reload_pending = True

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

    # =====================================================
    # UI Construction
    # =====================================================

    def _build_ui(self) -> None:
        if IS_ANDROID:
            outer_layout = QVBoxLayout(self)
            outer_layout.setContentsMargins(0, 0, 0, 0)
            self._mobile_scroll = QScrollArea()
            self._mobile_scroll.setWidgetResizable(True)
            self._mobile_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self._mobile_scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            QScroller.grabGesture(
                self._mobile_scroll.viewport(),
                QScroller.ScrollerGestureType.TouchGesture,
            )
            content = QWidget()
            content.setMinimumWidth(0)
            self.main_layout = QVBoxLayout(content)
            self._mobile_scroll.setWidget(content)
            outer_layout.addWidget(self._mobile_scroll)
        else:
            self.main_layout = QVBoxLayout(self)

        # ---- Last Updated Label ----
        self.last_updated_label = QLabel(
            "🕒 Location data last updated: calculating..."
        )
        self.main_layout.addWidget(self.last_updated_label)

        # ---- Dropdowns ----
        self._create_dropdowns()
        self._configure_dropdowns()

        dropdown_form = QFormLayout()
        dropdown_form.addRow("Recent:", self.recent_destinations_dropdown)
        dropdown_form.addRow("Tavern:", self.tavern_dropdown)
        dropdown_form.addRow("Bank:", self.bank_dropdown)
        dropdown_form.addRow("Transit:", self.transit_dropdown)
        dropdown_form.addRow("Shop:", self.shop_dropdown)
        dropdown_form.addRow("Guild:", self.guild_dropdown)
        dropdown_form.addRow("Place of Interest:", self.poi_dropdown)
        dropdown_form.addRow("User Building:", self.user_building_dropdown)
        self.main_layout.addLayout(dropdown_form)

        # ---- Custom Coordinates ----
        if IS_ANDROID:
            # Stack the three fields vertically so nothing is cut off at the
            # right edge of a phone screen.
            coord_layout = QGridLayout()
            coord_layout.addWidget(QLabel("ABC Street:"), 0, 0)
            coord_layout.addWidget(self.columns_dropdown, 0, 1)
            coord_layout.addWidget(QLabel("123 Street:"), 1, 0)
            coord_layout.addWidget(self.rows_dropdown, 1, 1)
            coord_layout.addWidget(QLabel("Direction:"), 2, 0)
            coord_layout.addWidget(self.directional_dropdown, 2, 1)
            coord_layout.setColumnStretch(1, 1)
        else:
            coord_layout = QHBoxLayout()
            coord_layout.addWidget(QLabel("ABC Street:"))
            coord_layout.addWidget(self.columns_dropdown, 1)
            coord_layout.addWidget(QLabel("123 Street:"))
            coord_layout.addWidget(self.rows_dropdown, 1)
            coord_layout.addWidget(QLabel("Direction:"))
            coord_layout.addWidget(self.directional_dropdown, 1)
        self.main_layout.addLayout(coord_layout)

        # ---- Buttons ----
        button_grid = QGridLayout()

        set_btn = QPushButton("Set")
        clear_btn = QPushButton("Clear")
        update_btn = QPushButton("Update Data")
        cancel_btn = QPushButton("Close" if IS_ANDROID else "Cancel")

        set_btn.clicked.connect(self.set_destination)
        clear_btn.clicked.connect(self.clear_destination)
        update_btn.clicked.connect(self.update_combo_boxes)
        cancel_btn.clicked.connect(self.reject)

        button_grid.addWidget(set_btn, 0, 0)
        button_grid.addWidget(clear_btn, 0, 1)
        button_grid.addWidget(update_btn, 1, 0)
        button_grid.addWidget(cancel_btn, 1, 1)

        self.main_layout.addLayout(button_grid)

        # ---- Countdown Labels ----
        self.guildCountdownLabel = QLabel("Guilds move at ...")
        self.shopCountdownLabel = QLabel("Shops move at ...")
        self.main_layout.addWidget(self.guildCountdownLabel)
        self.main_layout.addWidget(self.shopCountdownLabel)

        if IS_ANDROID:
            # Long single-line labels (countdowns, last updated) set a minimum
            # width wider than a phone screen and clip the right side of the
            # dialog. Wrap them so the dialog fits the screen width.
            for label in (
                self.last_updated_label,
                self.guildCountdownLabel,
                self.shopCountdownLabel,
            ):
                label.setWordWrap(True)
                label.setMinimumWidth(0)
                label.setSizePolicy(
                    QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
                )

    def _create_dropdowns(self) -> None:
        self.recent_destinations_dropdown = QComboBox()
        self.tavern_dropdown = QComboBox()
        self.bank_dropdown = QComboBox()
        self.transit_dropdown = QComboBox()
        self.shop_dropdown = QComboBox()
        self.guild_dropdown = QComboBox()
        self.poi_dropdown = QComboBox()
        self.user_building_dropdown = QComboBox()
        self.columns_dropdown = QComboBox()
        self.rows_dropdown = QComboBox()
        self.directional_dropdown = QComboBox()

    def _configure_dropdowns(self) -> None:
        dropdowns = [
            self.recent_destinations_dropdown,
            self.tavern_dropdown,
            self.bank_dropdown,
            self.transit_dropdown,
            self.shop_dropdown,
            self.guild_dropdown,
            self.poi_dropdown,
            self.user_building_dropdown,
            self.columns_dropdown,
            self.rows_dropdown,
            self.directional_dropdown,
        ]

        style = (
            "QComboBox { border: 2px solid #5F6368; padding: 5px; border-radius: 4px; }"
        )

        self._combo_popup_filter = AndroidComboPopupFilter(self)
        for dropdown in dropdowns:
            dropdown.setStyleSheet(style)
            dropdown.setEditable(True)
            dropdown.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            dropdown.installEventFilter(self._combo_popup_filter)
            if IS_ANDROID:
                # Keep long destination names inside the phone screen width.
                dropdown.setSizeAdjustPolicy(
                    QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
                )
                dropdown.setMinimumContentsLength(6)
                dropdown.setMinimumWidth(0)
                dropdown.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
                )
            completer = dropdown.completer()
            if completer is None:
                continue
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)

    # =====================================================
    # Timers
    # =====================================================

    def _setup_timers(self) -> None:
        self.last_updated_timer = QTimer(self)
        self.last_updated_timer.timeout.connect(self.update_last_updated_label)
        self.last_updated_timer.start(1000)

        self.countdown_timer = QTimer(self)
        self.countdown_timer.timeout.connect(self.update_countdown_labels)
        self.countdown_timer.timeout.connect(self._refresh_pending_destination_choices)
        self.countdown_timer.start(1000)

        self.load_next_move_times()
        self.update_last_updated_label()

    def closeEvent(self, event):
        """
        Defensive close to avoid crashes when cursor/conn failed or were assigned
        incorrectly.
        """
        for attr in ("cursor", "conn", "connection"):
            obj = getattr(self, attr, None)
            if obj is None:
                continue
            try:
                close = getattr(obj, "close", None)
                if callable(close):
                    close()
            except (RuntimeError, sqlite3.Error, OSError):
                logging.debug("Resource already closed", exc_info=True)
        event.accept()

    # =====================================================
    # Dropdown Population
    # =====================================================

    def _refresh_pending_destination_choices(self) -> None:
        """Catch up after the parent's retry has published current mappings."""
        if not self.parent:
            return
        with MAP_DATA_LOCK:
            generation = getattr(self.parent, "_map_data_generation", 0)
            owed = getattr(self.parent, "_move_expiry_refresh_owed", False)
            if owed or generation != getattr(self, "_picker_map_generation", None):
                self._picker_reload_pending = True
            if not getattr(self, "_picker_reload_pending", False) or owed:
                return
        dropdowns = (
            self.recent_destinations_dropdown,
            self.tavern_dropdown,
            self.bank_dropdown,
            self.transit_dropdown,
            self.shop_dropdown,
            self.guild_dropdown,
            self.poi_dropdown,
            self.user_building_dropdown,
            self.columns_dropdown,
            self.rows_dropdown,
            self.directional_dropdown,
        )
        selections = [(box, box.currentText(), box.currentData()) for box in dropdowns]
        try:
            complete = self._populate_all_dropdowns()
            for box, label, data in selections:
                # Qt can compare Python tuple userData by object identity.
                # Match the coordinates by value after rebuilding the list.
                index = (
                    next((i for i in range(box.count()) if box.itemData(i) == data), -1)
                    if data is not None
                    else box.findText(label)
                )
                if index >= 0:
                    box.setCurrentIndex(index)
                elif (
                        box is self.recent_destinations_dropdown
                        and isinstance(data, tuple)
                        and len(data) == 2
                ):
                    # Keep an explicitly supplied or selected coordinate even
                    # if it is not in the freshly read history.
                    box.addItem(label, data)
                    box.setCurrentIndex(box.count() - 1)
                else:
                    box.setEditText(label)
        except (sqlite3.Error, ValueError, TypeError, RuntimeError):
            logging.exception("Could not refresh destination choices after map reload")
            return
        with MAP_DATA_LOCK:
            self._picker_reload_pending = (
                complete is False
                or getattr(self.parent, "_move_expiry_refresh_owed", False)
                or getattr(self.parent, "_map_data_generation", 0) != generation
            )
            if not self._picker_reload_pending:
                self._picker_map_generation = generation

    def _populate_all_dropdowns(self) -> bool:
        with MAP_DATA_LOCK:
            generation = getattr(self.parent, "_map_data_generation", 0)
        recent_loaded = self.populate_recent_destinations()

        if not self.parent:
            # still populate direction so dialog UI is usable in fallback
            self.populate_dropdown(
                self.directional_dropdown,
                ["On", "East", "South", "Southeast"],
                placeholder=self.DEST_PLACEHOLDER,
            )
            self.populate_dropdown(
                self.columns_dropdown, [], placeholder=self.DEST_PLACEHOLDER
            )
            self.populate_dropdown(
                self.rows_dropdown, [], placeholder=self.DEST_PLACEHOLDER
            )
            return recent_loaded is not False

        p = self.parent

        self.populate_dropdown(
            self.tavern_dropdown,
            p.taverns_coordinates.keys(),
            placeholder=self.DEST_PLACEHOLDER,
        )
        self.populate_dropdown(
            self.transit_dropdown,
            p.transits_coordinates.keys(),
            placeholder=self.DEST_PLACEHOLDER,
        )
        self.populate_dropdown(
            self.shop_dropdown,
            p.shops_coordinates.keys(),
            placeholder=self.DEST_PLACEHOLDER,
        )
        self.populate_dropdown(
            self.guild_dropdown,
            p.guilds_coordinates.keys(),
            placeholder=self.DEST_PLACEHOLDER,
        )
        self.populate_dropdown(
            self.poi_dropdown,
            p.places_of_interest_coordinates.keys(),
            placeholder=self.DEST_PLACEHOLDER,
        )
        self.populate_dropdown(
            self.user_building_dropdown,
            p.user_buildings_coordinates.keys(),
            placeholder=self.DEST_PLACEHOLDER,
        )

        # Banks: support both refactored and legacy shapes
        bank_items = self._get_bank_display_items(p)
        self.populate_dropdown(
            self.bank_dropdown, bank_items, placeholder=self.DEST_PLACEHOLDER
        )

        # Columns/Rows
        self.populate_dropdown(
            self.columns_dropdown,
            visible_street_names(p.columns),
            placeholder=self.DEST_PLACEHOLDER,
            sort_items=False,
        )
        self.populate_dropdown(
            self.rows_dropdown,
            visible_street_names(p.rows),
            placeholder=self.DEST_PLACEHOLDER,
            sort_items=False,
        )

        # Direction
        self.populate_dropdown(
            self.directional_dropdown,
            ["On", "East", "South", "Southeast"],
            placeholder=self.DEST_PLACEHOLDER,
        )
        with MAP_DATA_LOCK:
            current = (
                not getattr(p, "_move_expiry_refresh_owed", False)
                and getattr(p, "_map_data_generation", 0) == generation
            )
            if current:
                self._picker_map_generation = generation
        return current and recent_loaded is not False

    @staticmethod
    def _get_bank_display_items(p: object) -> list[str]:
        """
        Return bank items suitable for display in bank dropdown.

        Supports:
        - refactor: banks_coordinates is dict[str, tuple[str,str]] where keys are "Col &
          Row"
        - legacy: banks_coordinates might be dict/iterables containing col,row pairs
        """
        banks = getattr(p, "banks_coordinates", None)
        if not banks:
            return []

        # If dict-like, prefer keys when they look like intersections already.
        if hasattr(banks, "keys") and hasattr(banks, "values"):
            keys = list(banks.keys())
            # If keys already contain '&' then they are display labels.
            if any("&" in str(k) for k in keys):
                return [str(k) for k in keys]
            # Otherwise use the same coordinate pairs as the legacy iterable.
            banks = banks.values()

        items = []
        try:
            for val in banks:
                if isinstance(val, (tuple, list)) and len(val) >= 2:
                    items.append(f"{val[0]} & {val[1]}")
        except TypeError:
            logging.debug("Invalid bank coordinates", exc_info=True)
        return items

    @staticmethod
    def populate_dropdown(
        dropdown: QComboBox,
        items,
        placeholder: str,
        *,
        sort_items: bool = True,
    ) -> None:
        """Load destination names and their coordinates into a selector."""
        dropdown.clear()
        dropdown.addItem(placeholder)
        values = [str(item) for item in items]
        # Alphabetical ignoring case, so lowercase names (a player's lair) and
        # newly learned locations sort in place. Streets pass sort_items=False:
        # ABC streets keep map order, numbered streets keep ID order.
        dropdown.addItems(sorted(values, key=str.casefold) if sort_items else values)

    def populate_recent_destinations(self) -> bool:
        """
        Populate recent destinations for the currently selected character.
        Attaches (col,row) as userData so currentData() works.
        """
        if not self.parent or not getattr(self.parent, "selected_character", None):
            self.recent_destinations_dropdown.clear()
            self.recent_destinations_dropdown.addItem(self.RECENT_PLACEHOLDER)
            return True

        character_id = self.parent.selected_character.get("id")
        if not character_id:
            self.recent_destinations_dropdown.clear()
            self.recent_destinations_dropdown.addItem(self.RECENT_PLACEHOLDER)
            return True

        try:
            destinations = []
            # This runs on a UI timer while a read is owed. A locked database
            # should leave the picker responsive and be retried on the next tick.
            with closing(sqlite3.connect(DB_PATH, timeout=0.1)) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT col, row
                    FROM recent_destinations
                    WHERE character_id = ?
                    ORDER BY timestamp DESC
                    LIMIT 10
                    """,
                    (character_id,),
                )

                inv_cols = canonical_street_names_by_coordinate(self.parent.columns)
                inv_rows = canonical_street_names_by_coordinate(self.parent.rows)

                for col, row in cursor.fetchall():
                    even_col = col - (col % 2)
                    even_row = row - (row % 2)

                    col_name = inv_cols.get(even_col, f"Column {even_col}")
                    row_name = inv_rows.get(even_row, f"Row {even_row}")
                    building = self._get_building_name(cursor, col_name, row_name)

                    display = f"{col_name} & {row_name}"
                    if building:
                        display += f" - {building}"

                    destinations.append((display, (col, row)))

        except sqlite3.Error as e:
            logging.error(f"Failed to load recent destinations: {e}")
            if self.recent_destinations_dropdown.count() == 0:
                self.recent_destinations_dropdown.addItem(self.RECENT_PLACEHOLDER)
            return False

        self.recent_destinations_dropdown.clear()
        self.recent_destinations_dropdown.addItem(self.RECENT_PLACEHOLDER)
        for display, coords in destinations:
            self.recent_destinations_dropdown.addItem(display, coords)
        return True

    @staticmethod
    def _get_building_name(
        cursor: sqlite3.Cursor, col: str, row: str
    ) -> str | None:
        col = canonical_street_label(col)
        row = canonical_street_label(row)
        if col is None or row is None:
            return None
        tables = [
            "banks",
            "guilds",
            "placesofinterest",
            "shops",
            "taverns",
            "transits",
            "userbuildings",
        ]
        col_aliases = street_aliases(col)
        row_aliases = street_aliases(row)
        col_marks = ", ".join("?" for _ in col_aliases)
        row_marks = ", ".join("?" for _ in row_aliases)
        for table in tables:
            try:
                cursor.execute(
                    f"SELECT Name, `Column`, Row FROM `{table}` "
                    f"WHERE `Column` IN ({col_marks}) AND Row IN ({row_marks})",
                    [*col_aliases, *row_aliases],
                )
                for name, stored_col, stored_row in cursor.fetchall():
                    if (
                            canonical_street_label(stored_col) == col
                            and canonical_street_label(stored_row) == row
                    ):
                        return name
            except sqlite3.OperationalError as e:
                if str(e).startswith("no such table:"):
                    continue
                raise
        return None

    # =====================================================
    # Actions
    # =====================================================

    def clear_destination(self) -> None:
        """Remove the active character's destination."""
        if not self.parent or not self.parent.selected_character:
            self.show_error_dialog("No Character", "Please select a character first.")
            return

        character_id = self.parent.selected_character["id"]
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM destinations WHERE character_id = ?", (character_id,)
                )
                conn.commit()

            self.parent.destination = None
            self.parent.update_minimap()
            logging.info(f"Cleared destination for character {character_id}")
            self.accept()

        except sqlite3.Error as e:
            logging.error(f"Failed to clear destination: {e}")
            self.show_error_dialog(
                "Database Error", f"Failed to clear destination:\n{e}"
            )

    def set_destination(self) -> None:
        """Save the chosen location for the active character."""
        if not self.parent or not self.parent.selected_character:
            self.show_error_dialog("No Character", "Please select a character first.")
            return

        recent = self.recent_destinations_dropdown
        selection = (recent.currentText(), recent.currentData())
        coords: tuple[int, int] | None = None
        generation: int | None = None
        stale = False
        # History stores fixed coordinates. An externally seeded item uses
        # the same dropdown but still needs the map freshness check.
        if (
                selection[0] != self.RECENT_PLACEHOLDER
                and isinstance(selection[1], tuple)
                and len(selection[1]) == 2
                and selection != getattr(self, "_external_destination_item", None)
        ):
            coords, generation, stale = selection[1], None, False
        else:
            self._refresh_pending_destination_choices()
            with MAP_DATA_LOCK:
                generation = getattr(self.parent, "_map_data_generation", 0)
                stale = getattr(
                    self.parent, "_move_expiry_refresh_owed", False
                ) or generation != getattr(self, "_picker_map_generation", None)
                coords = None if stale else self.get_selected_destination()
        if stale:
            self.show_error_dialog(
                "Location Data Updating",
                "Location data is still updating. Please try again.",
            )
            return
        if not coords:
            self.show_error_dialog(
                "No Destination", "Please select a valid destination."
            )
            return

        character_id = self.parent.selected_character["id"]

        try:
            if (
                    self.parent.set_map_destination(
                        character_id, coords, expected_map_generation=generation
                    )
                    is False
            ):
                self._picker_reload_pending = True
                self.show_error_dialog(
                    "Location Data Updating",
                    "Location data is still updating. Please try again.",
                )
                return
            self.accept()

        except sqlite3.Error as e:
            logging.error(f"Failed to set destination: {e}")
            self.show_error_dialog("Database Error", f"Failed to set destination:\n{e}")

    def get_selected_destination(self) -> tuple[int, int] | None:
        """Resolve the active destination selector to a coordinate pair."""
        if not self.parent:
            return None

        p = self.parent

        # 1) Recent
        if self.recent_destinations_dropdown.currentText() != self.RECENT_PLACEHOLDER:
            data = self.recent_destinations_dropdown.currentData()
            if isinstance(data, tuple) and len(data) == 2:
                return int(data[0]), int(data[1])
            # fallback parse if data missing
            return None

        # 2) Named dropdowns (safe lookup)
        dropdowns = [
            (self.tavern_dropdown, p.taverns_coordinates),
            (self.transit_dropdown, p.transits_coordinates),
            (self.shop_dropdown, p.shops_coordinates),
            (self.guild_dropdown, p.guilds_coordinates),
            (self.poi_dropdown, p.places_of_interest_coordinates),
            (self.user_building_dropdown, p.user_buildings_coordinates),
        ]
        for dd, mapping in dropdowns:
            sel = dd.currentText()
            if sel != self.DEST_PLACEHOLDER:
                coords = mapping.get(sel)
                if coords:
                    col_value, row_value = coords
                    if col_value is not None and row_value is not None:
                        return int(col_value), int(row_value)

        # 3) Bank dropdown (supports " & " and " &amp; ")
        bank = self.bank_dropdown.currentText()
        if bank != self.DEST_PLACEHOLDER:
            col_name, row_name = self._split_intersection(bank)
            if col_name and row_name:
                col = p.columns.get(col_name.strip())
                row = p.rows.get(row_name.strip())
                if col is not None and row is not None:
                    return col + 1, row + 1

        # 4) Custom XY + direction
        col = p.columns.get(self.columns_dropdown.currentText())
        row = p.rows.get(self.rows_dropdown.currentText())
        if col is None or row is None:
            return None

        direction = self.directional_dropdown.currentText()
        if direction == "On":
            return col, row
        if direction == "East":
            return col + 1, row
        if direction == "South":
            return col, row + 1
        if direction in ("Southeast", "South East"):
            return col + 1, row + 1

        return col, row

    @staticmethod
    def _split_intersection(text: str) -> tuple[str | None, str | None]:
        # Accept both " & " and " &amp; "
        if " &amp; " in text:
            parts = text.split(" &amp; ", 1)
        elif " & " in text:
            parts = text.split(" & ", 1)
        else:
            return None, None
        if len(parts) != 2:
            return None, None
        return parts[0], parts[1]

    # =====================================================
    # Update Data (kept, but guarded)
    # =====================================================

    def update_combo_boxes(self) -> None:
        """Refresh location choices after a database update."""
        logging.info("Updating combo boxes.")

        if not self.parent:
            self.show_error_dialog("No Parent", "No parent window found.")
            return

        # Prefer parent.update_data() if it exists; otherwise bail cleanly.
        if not hasattr(self.parent, "update_data") or not callable(
                getattr(self.parent, "update_data")
        ):
            self.show_error_dialog(
                "Update Not Available",
                "Update service is not available in this build.\n"
                "Startup update runs automatically if enabled.",
            )
            return

        status_dialog = QDialog(self)
        status_dialog.setWindowTitle("Updating Location Data")
        status_dialog.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        layout = QVBoxLayout(status_dialog)
        status_label = QLabel(
            "Step 1: Triggering bot scrape (may take up to one minute)..."
        )
        layout.addWidget(status_label)
        status_dialog.setFixedSize(400, 100)
        status_dialog.show()
        QApplication.processEvents()

        try:
            # Step 1: Trigger update
            if not self.parent.update_data():
                # A refused snapshot may still have merged independent
                # buildings or accepted some mover sections.
                if getattr(self.parent, "_update_data_reload_attempted", False):
                    complete = self._populate_all_dropdowns()
                    self._picker_reload_pending = complete is False or bool(
                        getattr(self.parent, "_move_expiry_refresh_owed", False)
                    )
                status_label.setText("❌ Update failed.")
                QApplication.processEvents()
                QTimer.singleShot(2000, status_dialog.accept)
                return

            # Step 2: Reload from DB
            status_label.setText("Step 2: Reloading updated location data...")
            QApplication.processEvents()

            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT Name, Coordinate FROM columns ORDER BY ID")
                columns = {row[0]: row[1] for row in cursor.fetchall()}
                cursor.execute("SELECT Name, Coordinate FROM rows ORDER BY ID")
                rows = {row[0]: row[1] for row in cursor.fetchall()}

                self.parent.columns = columns
                self.parent.rows = rows

                def to_coords(col_name: str, row_name: str) -> tuple[int, int]:
                    """Resolve a street pair to map coordinates."""
                    return columns.get(col_name, 0) + 1, rows.get(row_name, 0) + 1

                cursor.execute("SELECT Name, Column, Row FROM shops")
                self.parent.shops_coordinates.clear()
                self.parent.shops_coordinates.update(
                    {
                        name: to_coords(col, row)
                        for name, col, row in cursor.fetchall()
                        if col != "NA" and row != "NA"
                    }
                )

                cursor.execute("SELECT Name, Column, Row FROM guilds")
                self.parent.guilds_coordinates.clear()
                self.parent.guilds_coordinates.update(
                    {
                        name: to_coords(col, row)
                        for name, col, row in cursor.fetchall()
                        if col != "NA" and row != "NA"
                    }
                )

            # Step 3: Populate UI dropdowns
            status_label.setText("Step 3: Populating dropdowns...")
            QApplication.processEvents()
            complete = self._populate_all_dropdowns()
            self._picker_reload_pending = complete is False or bool(
                getattr(self.parent, "_move_expiry_refresh_owed", False)
            )

            self.parent.update_minimap()

            status_label.setText("✅ Update complete.")
            QApplication.processEvents()
            QTimer.singleShot(1500, status_dialog.accept)

        except Exception as e:
            logging.exception("Failed to update combo boxes:")
            status_label.setText("❌ Update failed.")
            QApplication.processEvents()
            QTimer.singleShot(2000, status_dialog.accept)
            self.show_error_dialog("Update Failed", str(e))

    # =====================================================
    # Countdown + "Last Updated" (unchanged, but stable)
    # =====================================================

    def load_next_move_times(self) -> None:
        """Read the next shop and guild move deadlines."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                for table, attr in (
                        ("guilds", "next_guild_update"),
                        ("shops", "next_shop_update"),
                ):
                    (move_at,) = (
                        conn.execute(
                            f"SELECT {_mover_default_deadline_sql(table)}"
                        ).fetchone()
                    )
                    setattr(
                        self,
                        attr,
                        datetime.strptime(move_at, MOVE_TIME_FORMAT).replace(
                            tzinfo=timezone.utc
                        )
                        if move_at
                        else None,
                    )
        except Exception as e:
            logging.error(f"Failed to load next move times: {e}")
            self.next_guild_update = None
            self.next_shop_update = None

    def update_countdown_labels(self) -> None:
        """Refresh the time remaining until each location change."""
        now = datetime.now(timezone.utc)

        def format_countdown(next_time, label: QLabel, label_name: str):
            """Format the remaining interval for display."""
            if next_time:
                remaining = max(timedelta(), next_time - now)
                days = remaining.days
                hours, remainder = divmod(remaining.seconds, 3600)
                minutes, seconds = divmod(remainder, 60)
                label.setText(
                    f"{label_name} move at "
                    f"{next_time.strftime('%Y-%m-%d %H:%M:%S UTC')} "
                    f"or in {days}d {hours}h {minutes}m {seconds}s"
                )
            else:
                label.setText(f"{label_name} move time unknown.")

        format_countdown(self.next_guild_update, self.guildCountdownLabel, "Guilds")
        format_countdown(self.next_shop_update, self.shopCountdownLabel, "Shops")

    def update_last_updated_label(self) -> None:
        """Show when location data was last refreshed."""
        try:
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT MAX(last_scraped) FROM (
                        SELECT last_scraped FROM guilds WHERE last_scraped IS NOT NULL
                        UNION ALL
                        SELECT last_scraped FROM shops WHERE last_scraped IS NOT NULL
                    )
                    """
                )
                res = cursor.fetchone()
                if res and res[0]:
                    last = datetime.strptime(res[0], "%Y-%m-%d %H:%M:%S").replace(
                        tzinfo=timezone.utc
                    )
                    delta = datetime.now(timezone.utc) - last
                    days = delta.days
                    hours, rem = divmod(delta.seconds, 3600)
                    minutes, seconds = divmod(rem, 60)
                    self.last_updated_label.setText(
                        f"🕒 Location data last updated {days}d "
                        f"{hours}h {minutes}m {seconds}s ago"
                    )
                else:
                    self.last_updated_label.setText(
                        "🕒 Location data last updated: unknown"
                    )
        except Exception as e:
            logging.warning(f"Failed to update last_updated_label: {e}")
            self.last_updated_label.setText("🕒 Location data last updated: error")

    # =====================================================
    # Misc
    # =====================================================

    def show_error_dialog(self, title: str, message: str) -> None:
        """Display an error in the destination dialog."""
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(message, dialog))
        close_btn = QPushButton("Close", dialog)
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)
        dialog.setFixedSize(360, 120)
        dialog.exec()

    def set_external_destination(self, col: int, row: int, guild_name: str) -> None:
        """
        Allow other dialogs (e.g., Powers) to seed a destination.
        """
        self.recent_destinations_dropdown.clear()
        external_item = (f"{guild_name} - {col}, {row}", (col, row))
        self._external_destination_item = external_item
        self.recent_destinations_dropdown.addItem(*external_item)
        self.recent_destinations_dropdown.setCurrentIndex(0)
        self.set_destination()


# -----------------------
# Shopping List Tool
# -----------------------


class ShoppingListTool(QDialog):
    """Tool for managing a character’s shopping list with SQLite-backed shop data."""

    next_shop_update: datetime | None

    def __init__(
        self,
        character_name: str,
        db_path: str | Path,
        parent=None,
        color_mappings: dict | None = None,
    ) -> None:
        super().__init__(parent)

        self.setWindowTitle("Shopping List Tool")
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.setGeometry(100, 100, 700, 500)

        self.character_name = character_name
        self.db_path = db_path
        self.color_mappings = color_mappings or {}

        # Internal data model (authoritative)
        self.shopping_items: dict[str, dict[str, int]] = {}

        self.list_total = 0
        self.next_shop_update = None

        self._open_db()
        self._build_ui()

        if self.sqlite_cursor:
            self.populate_shop_dropdown()

        self.load_shop_move_time()
        self._start_timer()

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

        logging.debug("ShoppingListTool initialized for %s", character_name)

    # =====================================================
    # Database
    # =====================================================

    def _open_db(self) -> None:
        try:
            self.sqlite_connection = sqlite3.connect(self.db_path)
            self.sqlite_cursor = self.sqlite_connection.cursor()
        except sqlite3.Error as exc:
            logging.error("Failed to connect to database: %s", exc)
            self.sqlite_connection = None
            self.sqlite_cursor = None

    # =====================================================
    # UI
    # =====================================================

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)

        # ---- Filters ----
        self.shop_combobox = QComboBox()
        self.charisma_combobox = QComboBox()
        self.charisma_combobox.addItems([
            "No Charisma",
            "Charisma 1",
            "Charisma 2",
            "Charisma 3"
        ])

        if IS_ANDROID:
            # Phones: stack the two filter fields so the row fits the screen.
            filter_row = QGridLayout()
            for combo in (self.shop_combobox, self.charisma_combobox):
                combo.setMinimumWidth(0)
                combo.setSizeAdjustPolicy(
                    QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
                )
                combo.setMinimumContentsLength(6)
                combo.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
                )
            filter_row.addWidget(QLabel("Select Shop:"), 0, 0)
            filter_row.addWidget(self.shop_combobox, 0, 1)
            filter_row.addWidget(QLabel("Charisma Level:"), 1, 0)
            filter_row.addWidget(self.charisma_combobox, 1, 1)
            main_layout.addLayout(filter_row)
        else:
            filter_row = QHBoxLayout()
            filter_row.addWidget(QLabel("Select Shop:"))
            filter_row.addWidget(self.shop_combobox)
            filter_row.addSpacing(20)
            filter_row.addWidget(QLabel("Charisma Level:"))
            filter_row.addWidget(self.charisma_combobox)
            main_layout.addLayout(filter_row)

        # ---- Lists ----
        list_row = QHBoxLayout()

        self.available_items_list = QListWidget()
        self.shopping_list = QListWidget()

        left = QVBoxLayout()
        left.addWidget(QLabel("Available Items:"))
        left.addWidget(self.available_items_list)
        self.add_item_button = QPushButton("Add →")
        left.addWidget(self.add_item_button)

        right = QVBoxLayout()
        right.addWidget(QLabel("Shopping List:"))
        right.addWidget(self.shopping_list)
        self.remove_item_button = QPushButton("← Remove")
        right.addWidget(self.remove_item_button)

        list_row.addLayout(left)
        list_row.addLayout(right)
        main_layout.addLayout(list_row)

        # ---- Totals & Countdown ----
        self.total_label = QLabel()
        self.shop_countdown_label = QLabel()
        main_layout.addSpacing(10)
        main_layout.addWidget(self.total_label)
        main_layout.addWidget(self.shop_countdown_label)

        if IS_ANDROID:
            # Phones and tablets have no window title-bar close control.
            close_button = QPushButton("Close")
            close_button.setMinimumHeight(52)
            close_button.clicked.connect(self.close)
            main_layout.addWidget(close_button)

        # ---- Signals ----
        self.add_item_button.clicked.connect(self.add_item)
        self.remove_item_button.clicked.connect(self.remove_item)
        self.shop_combobox.currentIndexChanged.connect(lambda _i: self.load_items())
        self.charisma_combobox.currentIndexChanged.connect(self._refresh_prices)

        self.update_total()

    # =====================================================
    # Shop / Item Loading
    # =====================================================

    def populate_shop_dropdown(self) -> None:
        """List shops available in the local database."""
        if not self.sqlite_cursor:
            return
        try:
            self.sqlite_cursor.execute(
                "SELECT DISTINCT shop_name FROM shop_items "
                "WHERE shop_name IS NOT NULL AND TRIM(shop_name) <> ''"
            )
            shops = sorted(
                (row[0] for row in self.sqlite_cursor.fetchall()), key=str.casefold
            )
            self.shop_combobox.addItems(shops)
        except sqlite3.Error as exc:
            logging.error("Failed to populate shop dropdown: %s", exc)

    def load_items(self, preserve_selection: bool = False) -> None:
        """Populate the item list for the selected shop."""
        selected_name = None
        if preserve_selection:
            item = self.available_items_list.currentItem()
            if item:
                selected_name = item.text().split(" - ")[0]
        self.available_items_list.clear()

        if not self.sqlite_cursor:
            return

        shop = self.shop_combobox.currentText()
        if not shop:
            return

        price_column = self._price_column()

        try:
            self.sqlite_cursor.execute(
                f"""
                SELECT item_name, {price_column}
                FROM shop_items
                WHERE shop_name = ?
                """,
                (shop,),
            )

            for name, price in self.sqlite_cursor.fetchall():
                self.available_items_list.addItem(f"{name} - {price} Coins")
        except sqlite3.Error as exc:
            logging.error("Failed to load items: %s", exc)

        if selected_name is not None:
            for row in range(self.available_items_list.count()):
                row_item = self.available_items_list.item(row)
                if (
                        row_item
                        and row_item.text().split(" - ")[0] == selected_name
                ):
                    self.available_items_list.setCurrentRow(row)
                    break

    def _price_column(self) -> str:
        return {
            "No Charisma": "base_price",
            "Charisma 1": "charisma_level_1",
            "Charisma 2": "charisma_level_2",
            "Charisma 3": "charisma_level_3",
        }.get(self.charisma_combobox.currentText(), "base_price")

    # =====================================================
    # Shopping List Logic (Model-driven)
    # =====================================================

    def add_item(self) -> None:
        """Add the selected item to the shopping list."""
        item = self.available_items_list.currentItem()
        if not item:
            return

        name, price_part = item.text().split(" - ")
        price = int(price_part.split()[0])

        qty, ok = QInputDialog.getInt(self, "Quantity", f"How many {name}?", 1, 1)
        if not ok:
            return

        entry = self.shopping_items.setdefault(name, {"price": price, "quantity": 0})
        entry["price"] = price
        entry["quantity"] += qty

        self._refresh_shopping_list()

    def remove_item(self) -> None:
        """Remove the selected shopping list entry."""
        item = self.shopping_list.currentItem()
        if not item:
            return

        name = item.text().split(" - ")[0]
        entry = self.shopping_items.get(name)
        if not entry:
            return

        qty, ok = QInputDialog.getInt(
            self,
            "Remove",
            f"How many {name}?",
            1,
            1,
            entry["quantity"],
        )
        if not ok:
            return

        entry["quantity"] -= qty
        if entry["quantity"] <= 0:
            del self.shopping_items[name]

        self._refresh_shopping_list()

    def _refresh_prices(self) -> None:
        if not self.sqlite_cursor:
            return

        self.load_items(preserve_selection=True)

        shop = self.shop_combobox.currentText()
        if not shop or not self.shopping_items:
            return

        price_column = self._price_column()
        names = list(self.shopping_items.keys())

        try:
            self.sqlite_cursor.execute(
                f"""
                SELECT item_name, {price_column}
                FROM shop_items
                WHERE shop_name = ?
                  AND item_name IN ({",".join("?" * len(names))})
                """,
                (shop, *names),
            )

            for name, price in self.sqlite_cursor.fetchall():
                self.shopping_items[name]["price"] = price

        except sqlite3.Error as exc:
            logging.error("Failed to refresh prices: %s", exc)

        self._refresh_shopping_list()

    def _refresh_shopping_list(self) -> None:
        self.shopping_list.clear()

        for name, data in self.shopping_items.items():
            self.shopping_list.addItem(
                f"{name} - {data['price']} Coins - {data['quantity']}x"
            )

        self.update_total()

    # =====================================================
    # Totals & Coins
    # =====================================================

    def update_total(self) -> None:
        """Recalculate the cost of the current shopping list."""
        self.list_total = sum(
            item["price"] * item["quantity"] for item in self.shopping_items.values()
        )

        self.total_label.setText(
            f"<b>List total:</b> {self.list_total} Coins | "
            f"<b>Coins in Pocket:</b> {self.coins_in_pocket()} | "
            f"<b>Bank:</b> {self.coins_in_bank()}"
        )

    def coins_in_pocket(self) -> int:
        """Return the character's recorded pocket balance."""
        if not self.sqlite_cursor:
            return 0
        try:
            self.sqlite_cursor.execute(
                """
                SELECT pocket FROM coins
                WHERE character_id = (
                    SELECT id FROM characters WHERE name = ?
                )
                """,
                (self.character_name,),
            )
            row = self.sqlite_cursor.fetchone()
            return row[0] if row else 0
        except sqlite3.Error:
            return 0

    def coins_in_bank(self) -> int:
        """Return the character's recorded bank balance."""
        if not self.sqlite_cursor:
            return 0
        try:
            self.sqlite_cursor.execute(
                """
                SELECT bank FROM coins
                WHERE character_id = (
                    SELECT id FROM characters WHERE name = ?
                )
                """,
                (self.character_name,),
            )
            row = self.sqlite_cursor.fetchone()
            return row[0] if row else 0
        except sqlite3.Error:
            return 0

    # =====================================================
    # Countdown
    # =====================================================

    def _start_timer(self) -> None:
        self.shop_timer = QTimer(self)
        self.shop_timer.timeout.connect(self.update_shop_countdown)
        self.shop_timer.start(1000)

    def load_shop_move_time(self) -> None:
        """Read the next shop move deadline in UTC."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                (move_at,) = (
                    conn.execute(
                        f"SELECT {_mover_default_deadline_sql('shops')}"
                    ).fetchone()
                )
                self.next_shop_update = (
                    datetime.strptime(move_at, MOVE_TIME_FORMAT).replace(
                        tzinfo=timezone.utc
                    )
                    if move_at
                    else None
                )
        except (sqlite3.Error, ValueError, TypeError):
            self.next_shop_update = None

    def update_shop_countdown(self) -> None:
        """Refresh the remaining time before shops move."""
        now = datetime.now(timezone.utc)
        if self.next_shop_update:
            remaining = max(timedelta(), self.next_shop_update - now)
            days = remaining.days
            hours, rem = divmod(remaining.seconds, 3600)
            minutes, seconds = divmod(rem, 60)
            text = (
                f"Shops move at "
                f"{self.next_shop_update.strftime('%Y-%m-%d %H:%M:%S UTC')} "
                f"or in {days}d {hours}h {minutes}m {seconds}s"
            )
        else:
            text = "Shops move time unknown."

        self.shop_countdown_label.setText(text)

    # =====================================================
    # Cleanup
    # =====================================================

    def closeEvent(self, event):
        """
        Defensive close to avoid crashes when cursor/conn failed or were assigned
        incorrectly.
        """
        for attr in ("cursor", "conn", "connection"):
            obj = getattr(self, attr, None)
            if obj is None:
                continue
            try:
                close = getattr(obj, "close", None)
                if callable(close):
                    close()
            except (RuntimeError, sqlite3.Error, OSError):
                logging.debug("Resource already closed", exc_info=True)
        event.accept()


# -----------------------
# Damage Calculator Tool
# -----------------------

from dataclasses import dataclass

REQUIRED_WEAPONS = {
    "Vial of Holy Water",
    "Garlic Spray",
    "Wooden Stake",
}


# NOTE:
# Scrolls of Turning are intentionally excluded:
# - probabilistic damage
# - minor impact
# - not guaranteed → unsuitable for deterministic planning


@dataclass
class Weapon:
    """Describe a weapon available to the damage calculator."""

    name: str
    prices: list[int]  # indexed by charisma level


class DamageCalculator(QDialog):
    """Dialog for calculating weapons needed to reduce a target BP."""

    def __init__(
        self,
        db_connection: sqlite3.Connection,
        parent=None,
        color_mappings: dict | None = None,
    ) -> None:
        super().__init__(parent)

        self.db_connection = db_connection
        self.color_mappings = color_mappings or {}
        self.charisma_level = 0

        self.setWindowTitle("Damage Calculator")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.setMinimumWidth(450)

        self._build_ui()
        self._load_valid_shops()

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

        logging.debug("DamageCalculator initialized")

    # =====================================================
    # UI
    # =====================================================

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        # ---- Shop selector ----
        shop_layout = QHBoxLayout()
        shop_layout.addWidget(QLabel("Shop:"))
        self.shop_dropdown = QComboBox()
        shop_layout.addWidget(self.shop_dropdown)
        layout.addLayout(shop_layout)

        # ---- Target BP ----
        bp_layout = QHBoxLayout()
        bp_layout.addWidget(QLabel("Target BP:"))
        self.bp_input = QLineEdit()
        self.bp_input.setValidator(PySide6.QtGui.QIntValidator(0, 100_000_000))
        bp_layout.addWidget(self.bp_input)
        layout.addLayout(bp_layout)

        # ---- Charisma ----
        charisma_layout = QHBoxLayout()
        charisma_layout.addWidget(QLabel("Charisma Level:"))
        self.charisma_dropdown = QComboBox()
        self.charisma_dropdown.addItems([
            "No Charisma",
            "Charisma 1",
            "Charisma 2",
            "Charisma 3"
        ])
        self.charisma_dropdown.currentIndexChanged.connect(self._update_charisma_level)
        charisma_layout.addWidget(self.charisma_dropdown)
        layout.addLayout(charisma_layout)

        # ---- Results ----
        self.result_display = QTextEdit()
        self.result_display.setReadOnly(True)
        self.result_display.setPlaceholderText("Weapons needed will be displayed here.")
        layout.addWidget(self.result_display)

        self.total_cost_label = QLabel("Total Cost: 0 Coins")
        layout.addWidget(self.total_cost_label)

        # ---- Controls ----
        self.calc_button = QPushButton("Calculate")
        self.calc_button.clicked.connect(self.calculate_damage)

        if IS_ANDROID:
            # Phones: Calculate and Close side by side, large enough to tap.
            controls_row = QHBoxLayout()
            self.calc_button.setMinimumHeight(52)
            self.calc_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            close_button = QPushButton("Close")
            close_button.setMinimumHeight(52)
            close_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            close_button.clicked.connect(self.reject)
            controls_row.addWidget(self.calc_button)
            controls_row.addWidget(close_button)
            layout.addLayout(controls_row)
        else:
            layout.addWidget(self.calc_button)

        self.setLayout(layout)

    # =====================================================
    # Shop / Inventory
    # =====================================================

    def _load_valid_shops(self) -> None:
        """
        Populate shop dropdown with only shops that sell
        all required weapons.
        """
        self.shops: dict[str, dict[str, Weapon]] = {}

        try:
            cursor = self.db_connection.cursor()

            cursor.execute("SELECT DISTINCT Name FROM shops")
            shop_names = [row[0] for row in cursor.fetchall()]

            for shop in shop_names:
                inventory = self._load_shop_inventory(cursor, shop)
                if self._inventory_is_valid(inventory):
                    self.shops[shop] = inventory

            self.shop_dropdown.addItems(sorted(self.shops.keys(), key=str.casefold))

            # Default to Discount Magic if present
            if "Discount Magic" in self.shops:
                self.shop_dropdown.setCurrentText("Discount Magic")

            if not self.shops:
                self.calc_button.setEnabled(False)
                self.result_display.setText(
                    "No shops found that sell all required weapons."
                )

            logging.debug(
                "Loaded %d valid shops for DamageCalculator",
                len(self.shops),
            )

        except sqlite3.Error as e:
            logging.error("Failed to load shop data: %s", e)
            self.calc_button.setEnabled(False)

    @staticmethod
    def _load_shop_inventory(
        cursor: sqlite3.Cursor,
        shop_name: str,
    ) -> dict[str, Weapon]:
        """
        Load weapon prices for a shop into a Weapon map.
        """
        cursor.execute(
            """
            SELECT item_name,
                   base_price,
                   charisma_level_1,
                   charisma_level_2,
                   charisma_level_3
            FROM shop_items
            WHERE shop_name = ?
            """,
            (shop_name,),
        )

        inventory: dict[str, Weapon] = {}
        for name, p0, p1, p2, p3 in cursor.fetchall():
            if name in REQUIRED_WEAPONS:
                inventory[name] = Weapon(
                    name=name,
                    prices=[p0, p1, p2, p3],
                )
        return inventory

    @staticmethod
    def _inventory_is_valid(inventory: dict[str, Weapon]) -> bool:
        return REQUIRED_WEAPONS.issubset(inventory.keys())

    # =====================================================
    # State
    # =====================================================

    def _update_charisma_level(self) -> None:
        self.charisma_level = self.charisma_dropdown.currentIndex()

    # =====================================================
    # Core Calculation (absolute, deterministic)
    # =====================================================

    def calculate_damage(self) -> None:
        """Update the results for the selected combat options."""
        self.result_display.clear()

        try:
            target_bp = int(self.bp_input.text())
            if target_bp <= 0:
                raise ValueError
        except ValueError:
            self.result_display.setText("Please enter a valid positive BP value.")
            return

        shop_name = self.shop_dropdown.currentText()
        shop_inventory = self.shops.get(shop_name)

        if not shop_inventory:
            self.result_display.setText(
                "Selected shop does not sell all required weapons."
            )
            return

        vial = shop_inventory["Vial of Holy Water"]
        spray = shop_inventory["Garlic Spray"]
        stake = shop_inventory["Wooden Stake"]

        vial_cost = vial.prices[self.charisma_level]
        spray_cost = spray.prices[self.charisma_level]
        stake_cost = stake.prices[self.charisma_level]

        remaining_bp = target_bp
        total_cost = 0
        total_hits = 0
        output = []

        # ---- Vials (BP > 1350) ----
        vial_hits = 0
        while remaining_bp > 1350:
            damage = math.floor(remaining_bp * 0.6)
            remaining_bp -= damage
            vial_hits += 1
            total_cost += vial_cost
            total_hits += 1

        if vial_hits:
            output.append(
                f"{shop_name} - Vial of Holy Water - Qty: {vial_hits} - "
                f"Total Cost: {vial_hits * vial_cost:,} coins"
            )

        # ---- Sprays (BP > 200) ----
        spray_hits = 0
        while remaining_bp > 200:
            remaining_bp -= 75
            spray_hits += 1
            total_cost += spray_cost
            total_hits += 1

        if spray_hits:
            output.append(
                f"{shop_name} - Garlic Spray - Qty: {spray_hits} - "
                f"Total Cost: {spray_hits * spray_cost:,} coins"
            )

        # ---- Stake (BP ≤ 200) ----
        if 0 < remaining_bp <= 200:
            total_cost += stake_cost
            total_hits += 1
            output.append(
                f"{shop_name} - Wooden Stake - Qty: 1 - "
                f"Total Cost: {stake_cost:,} coins"
            )

        output.append(f"Totals: Hits: {total_hits} Coins: {total_cost:,}")

        self.result_display.setText("\n".join(output))
        self.total_cost_label.setText(f"Total Cost: {total_cost:,} Coins")

        logging.debug(
            "Damage calc: BP=%d shop=%s hits=%d cost=%d",
            target_bp,
            shop_name,
            total_hits,
            total_cost,
        )


# -----------------------
# Powers Reference Tool
# -----------------------


class PowersDialog(QDialog):
    """
    Dialog displaying power information with destination-setting functionality.
    """

    next_guild_update: datetime | None

    def __init__(
        self,
        parent: QWidget,
        character_x: int,
        character_y: int,
        db_path: str | Path,
        color_mappings: dict | None = None,
    ) -> None:
        super().__init__(parent)

        self.parent = cast("RBCCommunityMap", parent)
        self.character_x = character_x
        self.character_y = character_y
        self.db_path = db_path
        self.color_mappings = color_mappings or {}

        self.setWindowTitle("Powers Information")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.setMinimumSize(600, 400)

        self._open_db()
        self._build_ui()

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

        self.load_powers()
        self._load_guild_move_time()
        self._start_timer()

        logging.debug(
            "PowersDialog initialized at (%d, %d)",
            character_x,
            character_y,
        )

    # =====================================================
    # Database
    # =====================================================

    def _open_db(self) -> None:
        try:
            self.db_connection = sqlite3.connect(self.db_path)
        except sqlite3.Error as exc:
            logging.error("Failed to connect to database: %s", exc)
            self.db_connection = None

    # =====================================================
    # UI
    # =====================================================

    def _build_ui(self) -> None:
        if IS_ANDROID:
            # Phones: stack the power list above the details panel.
            main_layout = QVBoxLayout(self)
        else:
            main_layout = QHBoxLayout(self)

        # ---- Power list ----
        self.powers_list = QListWidget()
        self.powers_list.itemClicked.connect(self.load_power_info)
        if IS_ANDROID:
            self.powers_list.setMaximumHeight(130)
        main_layout.addWidget(self.powers_list)

        # ---- Details panel ----
        self.details_panel = QVBoxLayout()

        self.guild_countdown_label = QLabel("Guilds move time unknown.")
        self.guild_countdown_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.guild_countdown_label.setStyleSheet(
            "font-size: 9pt; color: gray; margin-bottom: 4px;"
        )
        self.details_panel.addWidget(self.guild_countdown_label)

        self.power_name_label = self._create_labeled_field("Power")
        self.guild_label = self._create_labeled_field("Guild")
        self.cost_label = self._create_labeled_field("Cost")
        self.quest_info_text = self._create_labeled_field("Quest Info", QTextEdit)
        self.skill_info_text = self._create_labeled_field("Skill Info", QTextEdit)

        self.set_destination_button = QPushButton("Set Destination")
        self.set_destination_button.setEnabled(False)
        self.set_destination_button.clicked.connect(self.set_destination)

        if IS_ANDROID:
            # Phones: Set Destination and Close share a row; both are large
            # enough to tap and the Close button is always visible.
            buttons_row = QHBoxLayout()
            self.set_destination_button.setMinimumHeight(52)
            self.set_destination_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            close_button = QPushButton("Close")
            close_button.setMinimumHeight(52)
            close_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            close_button.clicked.connect(self.reject)
            buttons_row.addWidget(self.set_destination_button)
            buttons_row.addWidget(close_button)
            self.details_panel.addLayout(buttons_row)
        else:
            self.details_panel.addWidget(self.set_destination_button)

        main_layout.addLayout(self.details_panel)
        self.setLayout(main_layout)

    T = TypeVar("T", QLabel, QTextEdit)

    def _create_labeled_field(
        self,
        label_text: str,
        widget_type: Type[T] = QLabel,
    ) -> T:
        label = QLabel(f"<b>{label_text}:</b>", self)
        widget = widget_type(self)
        if isinstance(widget, QTextEdit):
            widget.setReadOnly(True)
            if IS_ANDROID:
                widget.setMaximumHeight(110)
        elif isinstance(widget, QLabel) and IS_ANDROID:
            widget.setWordWrap(True)
        self.details_panel.addWidget(label)
        self.details_panel.addWidget(widget)
        return widget

    # =====================================================
    # Power Loading
    # =====================================================

    def load_powers(self) -> None:
        """Populate the power list from the local database."""
        if not self.db_connection:
            return

        try:
            cursor = self.db_connection.cursor()
            cursor.execute("SELECT name FROM powers ORDER BY name ASC")
            for (name,) in cursor.fetchall():
                self.powers_list.addItem(name)
            logging.debug(
                "Loaded %d powers",
                self.powers_list.count(),
            )
        except sqlite3.Error as exc:
            logging.error("Failed to load powers: %s", exc)
            QMessageBox.critical(
                self,
                "Database Error",
                "Failed to load powers",
            )

    def load_power_info(self, item: QListWidgetItem) -> None:
        """Show the selected power's cost, guild, quest and skill details."""
        power_name = item.text()

        try:
            cursor = self.db_connection.cursor()
            cursor.execute(
                """
                SELECT name, guild, cost, quest_info, skill_info
                FROM powers
                WHERE name = ?
                """,
                (power_name,),
            )
            row = cursor.fetchone()
            if not row:
                raise ValueError("No power details")

            name, guild, cost, quest, skill = row

            self.power_name_label.setText(name)
            self.guild_label.setText(guild or "Unknown")
            self.cost_label.setText(f"{cost} coins" if cost is not None else "Unknown")
            self.quest_info_text.setPlainText(quest or "None")
            self.skill_info_text.setPlainText(skill or "None")

            self._resolve_destination_for_power(name, guild)

        except (sqlite3.Error, ValueError) as exc:
            logging.error(
                "Failed to load power info for %s: %s",
                power_name,
                exc,
            )
            QMessageBox.warning(
                self,
                "Error",
                f"Failed to load details for '{power_name}'",
            )

    # =====================================================
    # Destination Resolution
    # =====================================================

    def _resolve_destination_for_power(
        self,
        power_name: str,
        guild: str | None,
    ) -> None:
        if power_name == "Battle Cloak":
            self._enable_nearest_peacekeeper_mission()
            return

        if not guild:
            self.set_destination_button.setEnabled(False)
            return

        # Power descriptions use an apostrophe that the map's mission names omit.
        if guild.startswith("Peacekeeper's Mission "):
            guild = guild.replace("Peacekeeper's", "Peacekeepers", 1)
        if coords := self.parent.guilds_coordinates.get(guild):
            self._configure_destination_button(guild, *coords)
        else:
            self.set_destination_button.setEnabled(False)

    def _enable_nearest_peacekeeper_mission(self) -> None:
        missions = {
            name: (col, row)
            for name, (col, row) in self.parent.guilds_coordinates.items()
            if name.startswith("Peacekeepers Mission ")
               and col is not None
               and row is not None
        }
        if not missions:
            # Keep Battle Cloak usable before the first guild feed refresh.
            for number, (street, avenue) in enumerate(
                    (("Emerald", "67th"), ("Unicorn", "33rd"), ("Emerald", "33rd")),
                    start=1
            ):
                col, row = self.parent.columns.get(street), self.parent.rows.get(avenue)
                if col is not None and row is not None:
                    missions[f"Peacekeepers Mission {number}"] = (col + 1, row + 1)

        # noinspection PyNonOverlappingComparison
        if not missions or self.character_x is None or self.character_y is None:
            self.set_destination_button.setEnabled(False)
            return

        current = (self.character_x + 1, self.character_y + 1)
        name = min(
            missions,
            key=lambda mission: self.parent.calculate_ap_cost(
                current, missions[mission]
            ),
        )
        self._configure_destination_button(name, *missions[name])

    def _configure_destination_button(
        self,
        guild: str,
        col: int | str | None,
        row: int | str | None,
    ) -> None:
        if col is None or row is None:
            self.set_destination_button.setEnabled(False)
            return
        try:
            col_val = int(col)
            row_val = int(row)
        except (TypeError, ValueError):
            self.set_destination_button.setEnabled(False)
            return

        self.set_destination_button.setEnabled(True)
        self.set_destination_button.setProperty("guild", guild)
        self.set_destination_button.setProperty("Column", col_val)
        self.set_destination_button.setProperty("Row", row_val)

    # =====================================================
    # Destination Action
    # =====================================================

    def set_destination(self) -> None:
        """Navigate to the guild that teaches the selected power."""
        guild = self.set_destination_button.property("guild")
        col = self.set_destination_button.property("Column")
        row = self.set_destination_button.property("Row")
        generation = None

        # A guild can move (or its location expire) while this window is open.
        # Use the map's current location; missions never move.
        if guild and not str(guild).startswith("Peacekeepers Mission"):
            # Apply any move whose time has passed (the timer may not have fired
            # yet, e.g. right after resume) and any owed map reload, so an
            # expired square is never saved.
            self.parent.expire_moved_locations_now()
            with MAP_DATA_LOCK:
                pending = getattr(self.parent, "_move_expiry_refresh_owed", False)
                generation = getattr(self.parent, "_map_data_generation", 0)
                current = self.parent.guilds_coordinates.get(guild)
            if pending:
                QMessageBox.warning(
                    self,
                    "Location Refresh Pending",
                    "Guild locations could not be refreshed. Try again shortly.",
                )
                return
            if current is None:
                QMessageBox.warning(
                    self,
                    "Location Unknown",
                    f"{guild} has moved and its new location isn't known yet. "
                    "Try Update Data or check the guild list later.",
                )
                return
            if tuple(current) != (col, row):
                self._configure_destination_button(guild, *current)
                col = self.set_destination_button.property("Column")
                row = self.set_destination_button.property("Row")

        if (
                not self.set_destination_button.isEnabled()
                or not guild
                or not self.parent.selected_character
        ):
            QMessageBox.warning(
                self,
                "Error",
                "No character selected or invalid destination",
            )
            return

        character_id = self.parent.selected_character["id"]

        try:
            saved = self.parent.set_map_destination(
                character_id, (col, row), expected_map_generation=generation
            )
            if not saved:
                QMessageBox.warning(
                    self,
                    "Location Refresh Pending",
                    "Guild locations changed while saving. Try again.",
                )
                return

            QMessageBox.information(
                self,
                "Success",
                f"Destination set to {guild} at ({col}, {row})",
            )

        except sqlite3.Error as exc:
            logging.error("Failed to set destination: %s", exc)
            QMessageBox.critical(
                self,
                "Database Error",
                "Failed to set destination",
            )

    # =====================================================
    # Guild Timer
    # =====================================================

    def _start_timer(self) -> None:
        self.guild_timer = QTimer(self)
        self.guild_timer.timeout.connect(self.update_guild_countdown)
        self.guild_timer.start(1000)

    def _load_guild_move_time(self) -> None:
        try:
            with sqlite3.connect(self.db_path) as conn:
                (move_at,) = (
                    conn.execute(
                        f"SELECT {_mover_default_deadline_sql('guilds')}"
                    ).fetchone()
                )
                self.next_guild_update = (
                    datetime.strptime(move_at, MOVE_TIME_FORMAT).replace(
                        tzinfo=timezone.utc
                    )
                    if move_at
                    else None
                )
        except (sqlite3.Error, ValueError, TypeError):
            self.next_guild_update = None

    def update_guild_countdown(self) -> None:
        """Refresh the remaining time before guilds move."""
        now = datetime.now(timezone.utc)
        if self.next_guild_update:
            remaining = max(timedelta(), self.next_guild_update - now)
            days = remaining.days
            hours, rem = divmod(remaining.seconds, 3600)
            minutes, seconds = divmod(rem, 60)
            text = (
                f"Guilds move at "
                f"{self.next_guild_update.strftime('%Y-%m-%d %H:%M:%S UTC')} "
                f"or in {days}d {hours}h {minutes}m {seconds}s"
            )
        else:
            text = "Guilds move time unknown."

        self.guild_countdown_label.setText(text)

    # =====================================================
    # Cleanup
    # =====================================================

    def closeEvent(self, event):
        """
        Defensive close to avoid crashes when cursor/conn failed or were assigned
        incorrectly.
        """
        for attr in ("cursor", "conn", "connection"):
            obj = getattr(self, attr, None)
            if obj is None:
                continue
            try:
                close = getattr(obj, "close", None)
                if callable(close):
                    close()
            except (RuntimeError, sqlite3.Error, OSError):
                logging.debug("Resource already closed", exc_info=True)
        event.accept()


# -----------------------
# Log Viewer
# -----------------------


class LogViewer(QDialog):
    """A dialog window to view and optionally send application logs."""

    def __init__(
        self,
        parent: QWidget,
        log_directory: str | Path,
        color_mappings: dict | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Log Viewer")
        self.setWindowIcon(APP_ICON)
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.resize(900, 600)

        self.color_mappings = color_mappings or {}
        self.log_directory = log_directory
        self.current_log_lines = []

        # Layouts
        if IS_ANDROID:
            # Phones: log list on top, log text below, so the Close button
            # stays inside the screen.
            main_layout = QVBoxLayout(self)
            left_layout = QVBoxLayout()
            right_layout = QVBoxLayout()
        else:
            main_layout = QHBoxLayout(self)
            left_layout = QVBoxLayout()
            right_layout = QVBoxLayout()

        # File List
        self.log_list = QListWidget()
        self.log_list.itemClicked.connect(self.load_log)
        left_layout.addWidget(QLabel("Available Logs"))
        left_layout.addWidget(self.log_list)

        # Populate Log Files
        for file in sorted(os.listdir(log_directory), reverse=True):
            if file.endswith(".log"):
                self.log_list.addItem(file)

        # Log Viewer Text Area
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)

        # Filter checkboxes
        self.levels = {
            "DEBUG": QCheckBox("DEBUG"),
            "INFO": QCheckBox("INFO"),
            "WARNING": QCheckBox("WARNING"),
            "ERROR": QCheckBox("ERROR"),
            "CRITICAL": QCheckBox("CRITICAL"),
        }
        for cb in self.levels.values():
            cb.setChecked(True)
            cb.stateChanged.connect(self.apply_filter)

        filter_box = QGroupBox("Log Level Filters")
        if IS_ANDROID:
            # Five checkboxes in one row are wider than a phone screen.
            filter_layout = QGridLayout()
            for idx, cb in enumerate(self.levels.values()):
                filter_layout.addWidget(cb, idx // 3, idx % 3)
        else:
            filter_layout = QHBoxLayout()
            for cb in self.levels.values():
                filter_layout.addWidget(cb)
        filter_box.setLayout(filter_layout)

        # Buttons
        delete_button = QPushButton("Delete Log")
        delete_button.clicked.connect(self.delete_log)

        close_button = QPushButton("Close")
        close_button.clicked.connect(self.close)

        button_layout = QHBoxLayout()
        button_layout.addWidget(delete_button)
        button_layout.addStretch(1)
        button_layout.addWidget(close_button)

        # Assemble Right Layout
        right_layout.addWidget(QLabel("Log Contents"))
        right_layout.addWidget(self.log_text)
        right_layout.addWidget(filter_box)
        right_layout.addLayout(button_layout)

        # Final Layout
        if IS_ANDROID:
            self.log_list.setMaximumHeight(130)
            delete_button.setMinimumHeight(52)
            close_button.setMinimumHeight(52)
            delete_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            close_button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            main_layout.addLayout(left_layout)
            main_layout.addLayout(right_layout, 1)
        else:
            main_layout.addLayout(left_layout, 2)
            main_layout.addLayout(right_layout, 5)

        # Apply theme if provided
        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

    def _log_file_path(self, name: str) -> str | None:
        """Resolve a log-list entry to a file inside the log directory.

        Containment is checked on the resolved path, but the lexical path is
        returned so deleting a listed symlink removes the link itself rather
        than the file it points at.
        """
        filename = os.path.basename(name or "")
        if not filename or filename in (".", ".."):
            return None
        # noinspection PyTypeChecker
        root = os.path.realpath(os.fspath(self.log_directory))
        resolved = os.path.realpath(os.path.join(root, filename))
        try:
            if os.path.commonpath((resolved, root)) != root:
                return None
        except ValueError:
            return None
        return os.path.join(self.log_directory, filename)

    def load_log(self, item: QListWidgetItem):
        """Read the selected log into the viewer."""
        file_path = self._log_file_path(item.text())
        if file_path is None:
            QMessageBox.critical(self, "Error", "Invalid log file name.")
            return
        try:
            with open(file_path, encoding="utf-8") as f:
                self.current_log_lines = f.readlines()
            self.apply_filter()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Could not open file: {e}")

    def apply_filter(self):
        """Display only log entries matching the current filter."""
        enabled_levels = [level for level, cb in self.levels.items() if cb.isChecked()]
        filtered = [
            line
            for line in self.current_log_lines
            if any(level in line for level in enabled_levels)
        ]
        self.log_text.setPlainText("".join(filtered))

    def delete_log(self):
        """Remove the selected log after confirmation."""
        selected_item = self.log_list.currentItem()
        if not selected_item:
            QMessageBox.warning(
                self, "No File Selected", "Please select a log file first."
            )
            return

        filename = selected_item.text()
        file_path = self._log_file_path(filename)
        if file_path is None:
            QMessageBox.critical(self, "Error", "Invalid log file name.")
            return

        confirm = QMessageBox.warning(
            self,
            "WARNING!",
            "Are you sure you want to delete this log file?\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if confirm != QMessageBox.StandardButton.Yes:
            return

        try:
            os.remove(file_path)
            self.log_list.takeItem(self.log_list.currentRow())
            self.log_text.clear()
            self.current_log_lines = []
            # noinspection PyUnresolvedReferences
            QMessageBox.information(
                self, "Deleted", f"Successfully deleted: {filename}", QMessageBox.Ok
            )

        except Exception as delete_error:
            try:
                with open(file_path, "w", encoding="utf-8") as f:
                    f.truncate(0)
                self.current_log_lines = []
                self.log_text.clear()
                # noinspection PyUnresolvedReferences
                QMessageBox.information(
                    self,
                    "Cleared Instead",
                    f"Could not delete '{filename}' (in use), "
                    "so its contents were cleared instead.",
                    QMessageBox.Ok,
                )
            except Exception as clear_error:
                QMessageBox.critical(
                    self,
                    "Error",
                    f"Failed to delete or clear the log file:\n{delete_error}\n\n"
                    f"Also failed to clear contents:\n{clear_error}",
                )

    @staticmethod
    def copy_log_file_to_clipboard(file_path: str):
        """Copy the log for use in a support request."""
        mime_data = QMimeData()
        mime_data.setUrls([QUrl.fromLocalFile(file_path)])
        QApplication.clipboard().setMimeData(mime_data)


# -----------------------
# Discord Menu
# -----------------------


class DiscordServerDialog(QDialog):
    """
    Read-only dialog listing community Discord servers.

    Each entry opens the server invite link in the default browser.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        db_path: str | Path = DB_PATH,
        color_mappings: dict | None = None,
    ):
        super().__init__(parent)

        self.db_path = db_path
        self.color_mappings = color_mappings or {}

        self.setWindowTitle("Community Discord Servers")
        if IS_ANDROID:
            configure_android_dialog(self)
        else:
            self.setMinimumSize(400, 300)
        self.setWindowIcon(APP_ICON)

        self._build_ui()
        self._load_servers()

        if self.color_mappings:
            apply_theme_to_widget(self, self.color_mappings)

    # =====================================================
    # UI
    # =====================================================

    def _build_ui(self) -> None:
        self.layout = QVBoxLayout(self)

        self.info_label = QLabel("Click a server name to open its Discord invite link.")
        self.layout.addWidget(self.info_label)

        self.button_container = QVBoxLayout()
        self.layout.addLayout(self.button_container)

        self.layout.addStretch(1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        if IS_ANDROID:
            close_btn.setMinimumHeight(52)
        self.layout.addWidget(close_btn)

    # =====================================================
    # Data Loading
    # =====================================================

    def _load_servers(self) -> None:
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT name, invite_link FROM discord_servers ORDER BY name "
                    "COLLATE NOCASE ASC"
                )
                servers = cursor.fetchall()

        except sqlite3.Error as exc:
            logging.error(
                "Failed to load Discord servers: %s",
                exc,
            )
            QMessageBox.critical(
                self,
                "Database Error",
                "Unable to load Discord server list.",
            )
            servers = []

        if not servers:
            self._show_empty_state()
            return

        for name, link in servers:
            self._add_server_button(name, link)

    # =====================================================
    # Helpers
    # =====================================================

    def _add_server_button(self, name: str, invite_link: str) -> None:
        btn = QPushButton(name)
        btn.setToolTip(invite_link)
        btn.clicked.connect(lambda _, url=invite_link: self._open_link(url))
        self.button_container.addWidget(btn)

    @staticmethod
    def _open_link(url: str) -> None:
        open_external_url(url)

    def _show_empty_state(self) -> None:
        label = QLabel("No Discord servers are currently configured.")
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        label.setStyleSheet("color: gray;")
        self.button_container.addWidget(label)


# -----------------------
# Compass Overlay
# -----------------------

from dataclasses import dataclass


@dataclass
class CompassRoute:
    """Store a route label and the details shown by the compass."""

    label: str
    ap_cost: int
    description: str
    path: list
    bg_color: PySide6.QtGui.QColor
    text_color: PySide6.QtGui.QColor


class CompassOverlay(QDialog):
    """
    Floating compass window showing Direct and Transit routes,
    sorted by AP cost.
    """

    def __init__(self, direct_route_info, transit_route_info, parent=None):
        """
        Args:
            direct_route_info: (ap_cost, description, path)
            transit_route_info: (ap_cost, description, path)
        """
        super().__init__(parent)

        self.setWindowTitle("Compass Routes")
        self.setFixedSize(200, 150)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

        self.routes: list[CompassRoute] = []
        self._build_routes(direct_route_info, transit_route_info)
        self._build_ui()

    # =====================================================
    # Route Construction
    # =====================================================

    def _build_routes(self, direct, transit) -> None:
        self.routes = [
            CompassRoute(
                label="Direct Route",
                ap_cost=direct[0],
                description=direct[1],
                path=direct[2],
                bg_color=PySide6.QtGui.QColor("green"),
                text_color=PySide6.QtGui.QColor("white"),
            ),
            CompassRoute(
                label="Transit Route",
                ap_cost=transit[0],
                description=transit[1],
                path=transit[2],
                bg_color=PySide6.QtGui.QColor(128, 0, 128),
                text_color=PySide6.QtGui.QColor("white"),
            ),
        ]

        self.routes.sort(key=lambda r: r.ap_cost)

    # =====================================================
    # UI
    # =====================================================

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        header = QLabel("Shortest Available Route:")
        header.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(header)

        self.route_list = QListWidget()
        self.route_list.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(self.route_list)

        self._populate_route_list()

        self.route_list.itemClicked.connect(self._route_selected)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)

    def _populate_route_list(self) -> None:
        self.route_list.clear()

        for route in self.routes:
            item = QListWidgetItem(
                f"{route.label} — {route.ap_cost} AP\n{route.description}"
            )
            item.setBackground(route.bg_color)
            item.setForeground(route.text_color)
            item.setData(Qt.ItemDataRole.UserRole, route)
            self.route_list.addItem(item)

    # =====================================================
    # Refresh
    # =====================================================

    def refresh(self, direct_route_info, transit_route_info) -> None:
        """
        Update overlay with new route data.
        """
        self._build_routes(
            direct_route_info,
            transit_route_info,
        )
        self._populate_route_list()

    # =====================================================
    # Selection
    # =====================================================

    def _route_selected(self, item: QListWidgetItem) -> None:
        route: CompassRoute = item.data(Qt.ItemDataRole.UserRole)

        compass_parent = self.parent()
        if route and compass_parent is not None:
            # noinspection PyUnresolvedReferences
            compass_parent.set_compass_display_from_overlay(
                route.label,
                (route.ap_cost, route.description, route.path),
            )


# -----------------------
# Main Entry Point
# -----------------------


def _self_check(output_path: str | None = None) -> int:
    """Validate frozen resources and keyring packaging without starting Qt."""
    backend = keyring.get_keyring()
    backend_name = f"{type(backend).__module__}.{type(backend).__name__}"
    try:
        entry_points = importlib_metadata.entry_points(group="keyring.backends")
    except TypeError:  # Python versions with the older entry-points API
        # noinspection PyUnresolvedReferences
        entry_points = importlib_metadata.entry_points().get("keyring.backends", ())
    entry_point_names = sorted(entry_point.name for entry_point in entry_points)

    expected_backends = {
        "win32": ("Windows", "keyring.backends.Windows"),
        "darwin": ("macOS", "keyring.backends.macOS"),
    }.get(sys.platform, ("SecretService", "libsecret", "chainer"))
    import_errors = []
    for module_name in (
            expected_backends[1:]
            if sys.platform in {"win32", "darwin"}
            else (
                    "keyring.backends.SecretService",
                    "keyring.backends.libsecret",
                    "keyring.backends.chainer",
            )
    ):
        try:
            __import__(module_name)
        except Exception as exc:  # pragma: no cover - platform-specific imports
            import_errors.append(f"{module_name}: {exc}")

    resources = {
        "images": IMAGES_DIR,
        "css": APP_DIR / "css",
        "help": APP_DIR / "docs" / "help",
    }
    lines = [
        f"version={VERSION_NUMBER}",
        f"keyring_backend={backend_name}",
        f"keyring_entry_points={','.join(entry_point_names)}",
        f"app_dir={APP_DIR}",
        *(
            f"resource_{name}={path.exists()}:{path}"
            for name, path in resources.items()
        ),
        f"backend_import_errors={';'.join(import_errors)}",
    ]
    output = "\n".join(lines) + "\n"
    if output_path:
        Path(output_path).write_text(output, encoding="utf-8")
    elif getattr(sys, "stdout", None) is not None:
        print(output, end="")

    required_entry_point = set(expected_backends[:1])
    valid = (
        all(path.exists() for path in resources.values())
        and required_entry_point.intersection(entry_point_names)
        and not import_errors
    )
    # A frozen package must never silently fall back to fail.Keyring. Linux
    # package jobs verify backend availability through their installed smoke test;
    # live unlocked-collection behavior remains covered on the Mint VM.
    valid = valid and not backend_name.endswith("fail.Keyring")
    return 0 if valid else 1


def _frame_shows_test_page(image) -> bool:
    """True if a grabbed frame shows the #3366cc test-page background.

    Requires a substantial fraction of samples to match the known test
    color, so blank white/black frames cannot pass.
    """
    if image.isNull():
        return False
    target = (0x33, 0x66, 0xCC)
    matching = total = 0
    for y in range(0, image.height(), 8):
        for x in range(0, image.width(), 8):
            color = image.pixelColor(x, y)
            total += 1
            if color.alpha() > 0 and all(
                    abs(channel - want) <= 32
                            for channel, want in zip(
                        (color.red(), color.green(), color.blue()), target
                    )
            ):
                matching += 1
    return total > 0 and matching / total > 0.5


def _gui_self_check_negative() -> int:
    """Feed a synthetic blank frame through the render predicate; it must fail."""
    image = PySide6.QtGui.QImage(64, 64, PySide6.QtGui.QImage.Format.Format_ARGB32)
    image.fill(PySide6.QtGui.QColor(255, 255, 255, 255))
    return 0 if not _frame_shows_test_page(image) else 1


def _gui_self_check(render_check: bool = True) -> int:
    """Load a page through Qt WebEngine and exit when it is ready.

    With *render_check* the window is shown and, after the page finishes
    loading, a grabbed frame must contain painted (non-black, non-transparent)
    pixels — proving WebEngine actually renders, not just initializes.
    """
    app = QApplication(sys.argv)
    webview = QWebEngineView()
    webview.resize(320, 240)
    result = {"ok": False, "rendered": False}

    def has_painted_pixels() -> bool:
        """Check whether the browser has drawn visible content."""
        handle = webview.windowHandle()
        if not handle or not handle.isExposed():
            return False
        return _frame_shows_test_page(webview.grab().toImage())

    def verify() -> None:
        """Record the result of the browser rendering check."""
        result["rendered"] = webview.isVisible() and has_painted_pixels()
        app.quit()

    def finish(ok: bool) -> None:
        """Complete the browser probe after the page load signal."""
        result["ok"] = ok
        if not ok:
            app.quit()
        elif render_check:
            QTimer.singleShot(1000, verify)
        else:
            app.quit()

    webview.loadFinished.connect(finish)
    webview.setHtml(
        "<html><body style='margin:0;background:#3366cc'>"
        "<p style='color:#fff;font-size:40px'>RBC Map</p></body></html>"
    )
    webview.show()
    QTimer.singleShot(20_000, app.quit)
    app.exec()
    webview.deleteLater()
    return 0 if result["ok"] and (not render_check or result["rendered"]) else 1


def main() -> None:
    """Dispatch diagnostic modes or start the interactive map."""
    self_check_path = next(
        (arg.split("=", 1)[1] for arg in sys.argv if arg.startswith("--self-check=")),
        None,
    )
    if "--self-check" in sys.argv or self_check_path:
        raise SystemExit(_self_check(self_check_path))
    if "--self-check-gui" in sys.argv:
        raise SystemExit(_gui_self_check())
    if "--self-check-gui=load" in sys.argv:
        raise SystemExit(_gui_self_check(render_check=False))
    if "--self-check-gui=negative" in sys.argv:
        raise SystemExit(_gui_self_check_negative())

    if IS_ANDROID:
        from PySide6.QtWebView import QtWebView

        QtWebView.initialize()
    app = QApplication.instance() or QApplication(sys.argv)

    images_dir = APP_DIR / "images"

    app_icon = PySide6.QtGui.QIcon(str(images_dir / "favicon.ico"))
    QApplication.setWindowIcon(app_icon)

    splash = SplashScreen(str(images_dir / "loading.png"))
    splash.show()
    splash.show_message("Starting up...")

    try:
        main_window = RBCCommunityMap(splash=splash)
        if IS_ANDROID:
            # The show call is queued in _finalize_setup(). Close the splash
            # from the event loop after it. splash.finish() pumps events inside
            # this Python call (GIL held), which can deadlock the same way.
            QMetaObject.invokeMethod(
                splash, "close", Qt.ConnectionType.QueuedConnection
            )
        else:
            main_window.show()
            splash.finish(main_window)
    except Exception as exc:
        logging.critical("Fatal startup error", exc_info=exc)
        splash.close()
        QMessageBox.critical(
            None,
            "Startup Error",
            "The application failed to start.\n\n"
            "Please check the log files for details.",
        )
        sys.exit(1)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
