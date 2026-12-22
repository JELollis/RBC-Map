# Changelog — RBC Community Map

Release history for the RBC Community Map application, oldest first.

- **Current development version:** 1.0.6, `main_1.0.6.py` on the `dev` branch.
- **Latest stable release:** [1.0.5](#version-105--keyring-credentials-packaged-installers--fixes), with
  the release snapshot on the
  [`version/1.0.5`](https://github.com/JELollis/RBC-Map/tree/version/1.0.5) branch.
- **Earlier versions:** each is preserved on its own `version/<number>` branch
  as `main_<number>.py`.

Entries for versions before 0.12.0 were reconstructed from the archived source
files and are less detailed than later entries.

---

## Version 0.1.0 — Tkinter prototype

**💡 Summary**

Version 0.1.0 of the RBCMap app is a functional prototype built with tkinter, focusing on a minimap interface and manual
street navigation using dropdowns and zooming. This version is highly procedural and uses no class-based structure.

**🧩 Key Features in 0.1.0**

🗺️ Minimap
Grid-style minimap rendered using a Canvas.

Visualizes intersections of N-S and E-W streets.

Dynamically adjusts based on zoom_level.

Clickable grid allows repositioning the viewport (on_minimap_click).

🧭 Zoom Controls
Buttons for "Zoom In" and "Zoom Out".

Zoom affects how many streets are shown in the viewport (range 3–10).

🏙️ Street Navigation
Dropdowns for selecting a specific N-S and E-W intersection.

“Go” button jumps the map to that location via go_to_location().

📌 Map Refresh & Extra Buttons

“Refresh Map” – calls update_minimap().

“Discord” – placeholder for community link.

“Modify Buildings” – placeholder for webpage/editor.

**📦 Placeholder Functions**

Functions like open_webpage(), open_discord(), and set_destination() exist but are unimplemented — suggesting planned
features like building editing, community integration, and character destination logic.

**🛠️ Utilities**

generate_ew_streets() builds E-W street names from 1st to 100th with ordinal suffixes.

Static N-S street list contains both natural and thematic naming (e.g., “Pine”, “Torment”, “Despair”).

**🧱 Technical Notes**

Hardcoded GUI using absolute grid placements.

Pure procedural code — no object-oriented design.

No data persistence or external file/database integration.

Initial zoom logic and bounds checking are in place for stability.

---

## Version 0.2.0 — Data-driven landmark overlays

🚀 Summary
Version 0.2.0 introduces data-driven enhancements to the map rendering logic and begins to externalize key configuration
data, indicating a move toward modularity and semantic enrichment of the map. It remains procedural and GUI-based, using
tkinter, but introduces data overlay logic and better street metadata.

📌 Key Enhancements Over 0.1.0

1. Landmark Overlays
   Introduced color-coding for specific locations:

blue → Banks

orange → Pubs

red → Transit points

gray → Normal intersections

Determined by checking (ns_street, ew_street) membership in banks, pubs, and transits.

2. Data Externalization
   New import: from variables import *

Suggests landmark data (banks, pubs, transits) now reside in a separate variables.py module.

Moves away from hardcoding everything in main, enabling easier expansion/maintenance.

3. Visual Refinement
   Changed alley color from blue → black, clearly separating structural roads from data-flagged locations.

Cleaned up layout by switching label order in dropdowns to N-S first, then E-W (likely for readability).

🧠 Architectural Implications
Although still not object-oriented, this update clearly shows domain-aware thinking — streets are now data-bearing, not
just labels.

The minimap canvas becomes semantically meaningful beyond layout, taking first steps toward a GIS-style data layer
system.

🧭 GUI & Interaction Logic
GUI layout and functionality are largely unchanged from 0.1.0.

Retains the same controls, buttons, and logic for zoom, refresh, and movement.

Placeholder functions (set_destination, open_discord, open_webpage) still do nothing — their implementation remains
pending.

---

## Version 0.3.0 — Initial refactor (Tkinter OOP)

**Key changes:**

First version to introduce class-based design with CityMapApp.

Clean separation of:

GUI setup (setup_gui)

Logic for zooming, refreshing, and updating maps

Integrated proximity logic: nearest bank/pub/transit display.

Map display using two canvases (map_canvas, minimap_canvas).

Dropdowns for selecting X/Y streets (rows/columns).

Uses rows and columns dicts for grid logic.

> **Assessment:** Experimental OO version, still using tkinter, but paving the way for future Qt refactor.

---

## Version 0.3.1 — Partial rework + abstracted map logic

**Key changes:**

Introduced a Map class encapsulating core minimap data (zoom, center).

Partial backslide to procedural code in UI setup.

Minimap placeholder logic present, but not implemented.

Suggests a transitional stage from 0.3.0 to something Qt-based.

> **Assessment:** Attempt to modularize backend (Map class) before a full GUI transition.

---

## Version 0.3.2 — PyQt5 migration begins

**Key changes:**

Switched GUI toolkit from tkinter to PyQt5.

Replaced Canvas with QLabel + QPixmap for drawing.

Introduced sidebar with:

Minimap

Closest location buttons

Combo boxes for street selection

Zoom/Go/Destination controls

Refresh, Discord, and Website buttons

Basic structure for character list panel added.

Map rendering was still placeholder (load_minimap()), no actual drawing logic.

> **Assessment:** Foundation of the modern UI — PyQt5 layout, modular widgets, and QWebEngine for in-game site.

---

## Version 0.3.3 — Minimap rendering engine implemented

**Key changes:**

Fully functional minimap drawing using QPainter on QPixmap.

Differentiates cell types:

Alleys, street edges, banks, pubs, transits, user buildings

Labels added to:

Named intersections

User buildings

Adds click detection on minimap (mouse events).

Combo box to go to a specific location using street names.

> **Assessment:** This version solidified the interactive PyQt-based minimap engine, replacing prior tkinter logic.

---

## Version 0.3.4 — Enhanced Qt layout + post-load coordination

**Key changes:**

Live HTML parsing from embedded WebView using BeautifulSoup.

Extracts player coordinates (x, y) and recenters minimap dynamically.

Greatly improved integration between map UI and game logic.

Map render logic abstracted to draw_minimap(), coordinates validated, text centered precisely.

> **Assessment:** Fully matured prototype of Qt-based RBCMap — bridging game backend data and GUI map interaction.

---

## Version 0.4.0 — Enhanced HTML integration & drawing logic

**Key changes:**

Adds extract_coordinates_from_html() using BeautifulSoup.

Pulls player coordinates dynamically from the embedded web view.

Minimap centers based on real in-game location.

Introduced structured minimap drawing via draw_minimap(), with:

Street overlays

Color-coded special locations (banks, pubs, transits, user buildings)

Destination setting stub added (Set Destination button).

✅ Introduced web-integrated positioning and a persistent GUI foundation.

---

## Version 0.4.1 — Nearest-location line drawing

**Key additions:**

Draws lines to 1st/2nd/3rd closest banks, pubs, and transits from center.

Implements closest_level logic tied to three new buttons.

☠️ Bug note: Selecting the closest levels other than 1 causes stack buffer overflow.

⚠️ Functionally ambitious but structurally unstable. Good idea, flawed execution.

---

## Version 0.4.2 — Stability rework, feature isolation

**Changes:**

Removed interactive closest-location levels due to instability.

Simplified to show only nearest (1st) bank/pub/transit.

Preserved:

Map rendering

Real-time location pulling from HTML

Zoom and go-to logic

Prepared code for restoring closest_level logic later.

🔁 Rollback and cleanup patch, focusing on reliability and readiness for persistence.

---

## Version 0.4.3 — Destination logic & visual feedback

**Major additions:**

Implements:

Persistent destination setting via pickle

Green path to destination drawn on minimap

Restores draw_location() abstraction, applies to all entity types.

Adds find_nearest_*() logic to draw paths to the closest pub, bank, and transit station.

Maintains full parsing/rendering integrity from earlier versions.

🎯 Feature complete version for:

Destination persistence

Full nearest-location visual feedback

Refined GUI controls

---

## Version 0.5.0 — First database-driven release

**Highlights:**

Introduced connect_to_database() with fallback to remote host.

Loaded columns, rows, banks, taverns, transits, user buildings, and color_mappings from MySQL.

draw_minimap() adjusted to reflect color mappings from DB (color_map).

HTML extraction now pulls from `<span class='intersect'>`.

✅ First integration of live data from a structured MySQL schema.

---

## Version 0.5.1 — Qt color fix & code clarity

**Changes:**

Converts color strings from DB directly into QColor objects in color_map.

Ensures all dynamic visual updates (e.g. edges, alleys, etc.) honor the loaded palette.

Renamed color_map → self.color_map inside the class for scope clarity.

🧠 Improved visual configuration and reduced hardcoded rendering logic.

---

## Version 0.5.2 — Shops & guilds integrated

**Additions:**

Loads shops and guilds from the database.

Parses their coordinates and next update timestamps.

Includes logic for rendering shop/guild icons on minimap.

Drawn using same draw_location() routine with new categories.

🎯 Adds merchant and faction overlays with live update hooks (timestamp support).

---

## Version 0.5.3 — Improved HTML coordinate extraction

**Enhancements:**

Improved fallback HTML parsing:

Now checks for `<input name="x">` and `<input name="y">` if `<span class='intersect'>` is missing.

Alternative fallback: parses `<td class='street'>` block with embedded `<form>`.

More robust against A View in the Dark HTML variations.

🛡️ Enhanced HTML fault tolerance in response to inconsistent site markup.

---

## Version 0.5.4 — Data scraper & next-update forecasting

Major New Logic:

Adds scrape_avitd_data():

Scrapes guilds and shops from the A View in the Dark site.

Updates DB rows with next update timestamps.

Adds:

extract_next_update_time()

update_guild(), update_shop()

update_guilds(), update_shops()

get_next_update_times() exposed for use in UI/notifications.

**🔄 Fully automated sync of key game structures to app backend via web scraping.**

---

## Version 0.6.0 — Modular cleanup + persistence prep

**Changes:**

Cleaned database schema queries, including color_mappings, shops, and guilds with next_update.

Refactored data loading into load_data() with tight dictionary comprehensions.

get_next_update_times() pulls guilds and shops update cycles.

🔗 Reliable DB-backed backend with clean data type safety.

---

## Version 0.6.1 — placesofinterest & fault-resilient DB reads

Improvements:

Integrated placesofinterest table from DB.

Improved resilience on coordinate mapping: filters out entries with None from failed columns.get(...).

Reduced potential for GUI crashes from missing data.

🛡️ Adds soft failure protections in data loading.

---

## Version 0.6.2 — Setup scripts & AP cost UI

**Key additions:**

Added automatic module installation prompt (pip install) with delay-based relaunch (great for first-time users).

load_characters() tied into dropdown, allowing users to select, add, or remove characters.

Minor GUI tweaks for padding and layout alignment.

**📦 Packs usability improvements and setup streamlining.**

---

## Version 0.6.3 — Character login + logging system

**Major upgrades:**

🔑 Character login/logout via in-game site using QWebEngineView JS injection.

Logs out current character → injects name/password → logs back in

**🧾 Logging system added:**

logs/rbc_YYYY-MM-DD.log

Uses `logging.debug`, `info`, `warning`, and `error`

**🗃 Character list transitioned from QComboBox → QListWidget for better interactivity.**

🎨 GUI polish: Highlighted labels (banks, taverns, destination), “Coming Soon” website dialog.

**📁 Added ensure_directories_exist() to create logs/ and sessions/ if missing.**

🧠 Smart automation, session persistence, and robust logging define this release.

---

## Version 0.7.0 — Final PyQt5 build

The last release on PyQt5. It refines the A View in the Dark scraping
helpers (`update_guilds()`, `update_shops()`) and the "Coming Soon" website
dialog ahead of the toolkit change.

> **Correction:** earlier copies of this changelog listed the PySide6
> migration under 0.7.0. The archived `main_0.7.0.py` still imports PyQt5;
> the switch to PySide6 shipped in 0.7.1.

---

## Version 0.7.1 — Migration to PySide6, theme customization & persistent cookies

**Toolkit migration:**

Switched from PyQt5 to PySide6.

Introduced QWebEngineProfile for persistent cookies.

Modularized HTML, database, and logging setup.

Persistent character management with a fallback when no characters exist.

**New Features:**

Added load_theme_settings() and apply_theme() for UI color theming.

Implemented persistent QWebEngineProfile with stored cookies in sessions/cookies.

Abstracted cookie handling:

Load/save cookies via pickle

Auto-reapply cookies to quiz.ravenblack.net

🎨 Theming + 🍪 cookies = UX enhancement and session persistency.

---

## Version 0.7.2 — SQLite cookie storage & character persistence

**Upgrades:**

Replaced pickle-based cookies with SQLite-backed cookie DB (cookies.db).

Introduced:

initialize_cookie_db(), save_cookie_to_db(), load_cookies_from_db()

Character persistence logic now loads last active character automatically.

AVITDScraper integrated into app load to update DB automatically.

💾 First use of SQLite local state. Better for scaling.

---

## Version 0.7.3 — Componentization, multi-dialog system, JS injection

Massive Refactor:

App now includes:

DatabaseViewer for tab-based DB browsing

ThemeCustomizationDialog for visual tuning

SetDestinationDialog and CharacterDialog modularized

JavaScript logging via inject_console_logging()

Supports reading JS console logs from WebView.

Expanded load_data() to include new POIs.

**🧱 RBCMap becomes a modular, maintainable toolkit, not just a map viewer.**

---

## Version 0.8.0 — SQLite conversion & persistent UX foundation

**Changes:**

Fully transitioned backend from MySQL to SQLite for offline and portable deployment.

connect_to_database() and load_data() now point to local rbc_map_data.db.

Introduced theme, coin, and cookie persistence tables under a centralized sessions/ directory.

Modularized:

initialize_cookie_db()

initialize_coins_db()

initialize_database() with full schema validation.

**🔄 Major pivot from cloud-bound to standalone desktop-first architecture.**

---

## Version 0.8.1 — Secure state, schema checking & expanded dialogs

**New Features:**

Full schema validation and column-type checking added to initialize_database().

cryptography.Fernet encryption support added for sensitive data (e.g., passwords).

Dialog-based modularity extended:

CharacterDialog

ThemeCustomizationDialog

SetDestinationDialog

Database settings, cookies, and theme colors now stored securely and validated at launch.

**🧱 Hardened the foundation with encryption + full schema introspection logic.**

---

## Version 0.8.2 — Damage calculator & extended POI coverage

**Major additions:**

New DamageCalculator dialog tool:

Input: Target BP

Calculates hit counts for:

Holy Water

Garlic Spray

Wooden Stake

Computes charisma-discounted prices and total coin cost

Load logic updated to support:

shop_items pricing with charisma scaling

Live coin balance integration per character

🎯 Adds gameplay planning tools, bridging map navigation with action economics.

---

## Version 0.9.0 — Encrypted local state & database formalization

**Key enhancements:**

Switched to fully encrypted storage for sensitive data (e.g., character passwords) using cryptography.Fernet.

Finalized SQLite schema:

Adds powers, placesofinterest, shop_items, and recent_destinations.

Adds foreign key constraints and default population for banks, colors, guilds, powers, POIs, etc.

Resilient modular initialization:

initialize_database() builds all tables with INSERT OR IGNORE seeding.

Extensive documentation headers added to all sections.

**🧱 Formalized DB schema, added encryption, and enhanced modular infrastructure.**

---

## Version 0.9.1 — Full class registry + role documentation

**Structural & UX enhancements:**

Refined class/module documentation throughout:

RBCCommunityMap, CharacterDialog, DamageCalculatorUI, ShoppingListTool, etc.

Each class/function described by purpose and feature scope.

Bundled all primary features into top-level main.py docstring (great for onboarding devs).

Expanded installer safety: checks module availability at runtime and exits cleanly if missing.

**📘 Offers full application self-documentation, onboarding ease, and structural transparency.**

---

## Version 0.10.0 — Unified application structure

**Highlights:**

Refactored RBCCommunityMap into a comprehensive, class-based application core.

Integrated:

Encrypted character handling

Cookie/session persistence

Theme and CSS injection

Full webview interaction via JS + HTML parsing

Created tools:

Damage Calculator

Shopping List Tool

Database Viewer

Powers and Guilds UI

🎯 Sets the gold standard structure for all major features in a centralized GUI shell

---

## Version 0.10.1 — Debugging and display refinement

**Changes:**

Introduced fine-grained JavaScript console logging hooks via QWebChannel.

Improved load-time handling for coin balances and minimap center recalculations.

Fixed redundant/inactive menu entries (e.g., go back/forward).

🔧 Focused on event hooks, cleanup, and edge-case polish

---

## Version 0.10.2 — Metadata extraction & info frame enhancements

**Enhancements:**

Added update_info_frame() showing:

AP cost estimates

Closest location summaries

Dynamically calculates movement costs using calculate_ap_cost().

Expanded extract_coins_from_html() to support deeper page parsing for accurate balance updates.

🔁 Reinforces app’s value as a real-time tracker and planner

---

## Version 0.10.3 — Feature polishing & schema finalization

**Final additions:**

Hardened initialize_database() with:

Over a dozen normalized tables (banks, cookies, shop_items, coins, POIs, guilds, etc.)

INSERT OR IGNORE bootstrap logic for default records

check_required_modules() now validates environment dependencies at launch.

Fully documented top-level application, classes, and methods (self-contained docset).

**🧱 Locked in a fully seeded local database, supports upgrades without manual user intervention.**

---

## Version 0.11.0 — Feature consolidation & keyboard navigation

**Additions:**

Introduced WASD keybindings with database-configurable modes.

All major tools — Minimap, Powers, Damage Calculator, Shopping List — consolidated into main UI.

RBCCommunityMap now supports:

move_character(), setup_keybindings(), zoom_in/out

Major module imports refactored into clean sections for readability.

Documentation headers massively improved.

📌 Solidifies RBCMap as a full-featured modular app

---

## Version 0.11.1 — Visual and table coverage patch

**Enhancements:**

Fixes inconsistencies in theme customization (widget padding, font scaling).

UI consistency polish: spacing and alignment adjusted in dialogs.

Expanded create_tables() to include `css_profiles`, `custom_css`, and several migration-safe defaults.

**🧱 Focused on visual polish and database table consistency**

---

## Version 0.11.2 — Splash screen & loading feedback

**New Features:**

Added SplashScreen class using QSplashScreen, visually indicating loading status.

Webview error handling improved — logs load issues more precisely.

Ensured compatibility of web engine initialization on slower machines (fixes some black-screen issues).

First version where startup dependencies are shown as "loading..." at splash.

🎨 First steps toward full UX onboarding flow and startup feedback

---

## Version 0.11.3 — Final pre-refactor polish

**Changes:**

Tightened the internal module structure ahead of the 0.12.0 refactor.

Logging messages refined, paths shortened to use relative sessions/, logs/, etc.

Final patch before major 0.12.0 directory and architecture shift.

🧼 Focused on cleanup and refactor readiness.

---

## Version 0.12.0 — Monolithic architecture with enhanced modularity

- **Monolithic structure** retained in `main_0.12.0.py` with improved internal modularity for maintainability.
- **`create_tables()` and `insert_initial_data()`** define and seed all SQLite tables, eliminating manual pre-seeding.
- **`check_and_install_modules()`** ensures required Python packages are installed at startup.
- **QSplashScreen** splash screen enhances startup UX with loading feedback.

### 🛠️ Core Features Solidified

- **RBCCommunityMap** unifies key UI components:
    - Minimap rendering with dynamic overlays
    - Zoom and movement logic
    - WASD keyboard navigation
    - Theme application
    - Character persistence
- **Persistent data** for characters, cookies, destinations, coins, and logging settings via SQLite.
- **Expanded dialog system** integrates modular tools:
    - `DamageCalculator`, `ShoppingListTool`, `ThemeCustomizationDialog`, `CSSCustomizationDialog`, `DatabaseViewer`,
      `PowersDialog`, `SetDestinationDialog`, `CharacterDialog`
    - Each tool operates independently with DB hooks, input validation, and polished UI.

### 💡 New Technical Capabilities

- **Logging** uses `logging.FileHandler` with dynamic log level from DB.
- **Auto-directory setup** creates `logs/`, `sessions/`, and `images/` at launch.
- **Real-time JavaScript logging and CSS injection** for webview interaction.
- **Coordinate mapping and color customization** stored in DB, extensible via `color_mappings` and `css_profiles`.

### 🧬 Schema and Data Foundations

- Over 20 SQLite tables, including `characters`, `coins`, `banks`, `shops`, `guilds`, `taverns`, `placesofinterest`,
  `color_mappings`, `custom_css`, `rows`, `columns`, `powers`, `discord_servers`.
- Tables seeded with default data using `INSERT OR IGNORE` for first-time installs and upgrade-safe bootstrapping.

---

## Version 0.12.1 — Compass overlay, move countdowns & character switching

This entry was missing from earlier copies of the changelog; it was reconstructed
from the archived `main_0.12.1.py`.

### ✅ Key changes in v0.12.1

- 🧭 **Compass overlay**: a new `CompassOverlay` dialog lists routes to
  destinations with direction arrows and AP-cost labels.
- ⏳ **Move countdowns**: countdown labels for the next guild and shop moves.
- 👥 **Character switching**: switching characters now sets the login cookie
  and logs in directly (replacing the separate logout step), and restores each
  character's last destination.
- 🎨 **Theming**: themes can be applied to individual widgets and dialogs.
- ✅ **Dialog validation**: dialogs validate input before accepting.

---

## Version 0.13.0 — Major internal refactor

Version 0.13.0 introduces substantial internal changes while retaining a monolithic file structure. All location
scraping logic has been **fully removed** and replaced with a modern system that pulls shop and guild data from a live
Discord bot-powered JSON endpoint (`locations.json`).

### ✅ Key Changes in v0.13.0

- 🔁 **Scraper Replaced**: No more scraping from AVITD or Terrible API in-app. Now syncs to `locations.json` from the
  Discord bot.
- 🧭 **Countdown Timers**: Set Destination and Powers dialogs now show **next shop/guild move time** and **live
  countdowns**.
- 🏷️ **Nickname-Based Dropdowns**: Canonical building names now normalized to internal nicknames in all dropdowns
  (e.g., "Ace Pawn" → "Ace Porn").
- 🖌️ **Minimap Rendering Stabilized**: Refined `draw_minimap()` logic ensures label rendering is clean and
  consistent at all zoom levels.
- 🪵 **Log Viewer Improved**: Filterable logs now support persistent logging level preference and visibility toggling
  in-app.
- 🧠 **SetDestinationDialog Improvements**:
    - Auto-fetches latest data on open
    - Manual "Update Data" triggers external API scrape via the bot
    - Countdown to next update clearly displayed
- 🛡️ **Startup and Error Handling**:
    - Webview loads are validated and logged
    - Nickname normalization handled on input and dropdown population

### 💡 Notable Refactor Milestones

- Replaced all instances of `scrape_*()` logic with `fetch_locations_json()`.
- Added persistent log level storage in the database.
- Updated schema to track last scrape time per source.
- Optimized coordinate display logic for improved grid clarity.

> This is the final monolithic version before future potential modularization or mobile/packaged deployment revisions.

---

## Version 0.13.1 — Minimap & stability fixes

A small maintenance release on top of 0.13.0's monolithic rewrite, focused on
minimap rendering correctness and general cleanup.

### ✅ Key Changes in v0.13.1

- 🗺️ **Minimap rendering fix**: corrected label/grid drawing issues that could
  appear at certain zoom levels.
- 🧹 Iterative fixes and `.gitignore` housekeeping across the testing build.

> 0.13.1 is the baseline the subsequent 0.13.2 security work builds on.

---

## Version 0.13.2 — Security & robustness update

Version 0.13.2 is a small security and robustness update on v0.13.1, still
packaged as a single file.

### ✅ Key Changes in v0.13.2

- 🔒 **Safer login injection**: login form JavaScript is now built with
  `json.dumps`, preventing accidental/unsafe JS string construction from
  character names or passwords.
- ⏱️ **Request timeouts**: external HTTP calls use a default 10s timeout so a
  slow or dead endpoint can no longer block background threads.
- 📦 **Fail-fast dependencies**: removed runtime pip auto-install; missing
  dependencies are now reported clearly and packagers must provide them.

### 💡 Notable Internal Work

- Refactored imports and reorganized SQLite table/data setup.
- Updated Qt color usage and tightened type hints in the main script.
- Cleaned up external API URLs (removed the `/wsgi/` path segment).

---

## Version 0.13.3.0 — Security & robustness continued

Version 0.13.3.0 continues the 0.13.2 security and robustness work, still
packaged as a single file. It was developed in the former `testing/` folder
and carries forward the safe login injection, request-timeout handling, and
fail-fast dependency reporting introduced in 0.13.2.

> 0.13.3.0 is the starting point of the 0.14.0 development line.

---

## Version 0.14.0 — Pre-release development line (formerly 0.13.3.1)

The development line that became release 1.0.0. It began as 0.13.3.1 in the
former `testing/` folder and was renamed to 0.14.0. It was never released on its
own and has no `version/0.14.0` branch; `main_1.0.0.py` replaced
`main_0.14.0.py` on `dev`.

### 🛡️ Security & robustness

- 🔒 **Credential redaction in logs:** the `ip` cookie's password portion is
  masked (`user#####`) before it is written to the on-disk debug logs. Login
  and logout remain distinguishable (logout logs as `user#`); cookie storage
  and login injection are unchanged.
- ⏱️ **Request timeouts on manual update:** the "Update Data" action applies a
  timeout to all outbound HTTP calls, so a dead or slow network can no longer
  hang the UI thread.

### 🗺️ Location data

- All server-owned map locations (banks, taverns, transits, user buildings and
  places of interest, plus guilds and shops) are synchronized from the update
  service at launch and reconciled against the local database.
- Updates use a tokenless `/refresh` request and poll until fresh data arrives;
  the response status is validated, the manual-update poll budget is bounded,
  and polled data is accepted only when `last_updated` strictly advances.
- **Contribute Discovered Locations** (opt-in, with a first-run prompt): newly
  discovered non-moving locations can be reported anonymously, with a cooldown
  guard and a skip-list for curated points of interest. Community building data
  is pulled from `community_buildings.json` and `buildings_seed.json`.

### 🎨 Appearance

- Minimap colors and the whole-app theme are derived from the active game CSS,
  with `blood.css` defaults. Fixed a color/background-color parsing issue that
  hid some labels.
- Tile and building artwork for future minimap tiling is staged under
  `images/`; it is not yet used by the app.

### 🐛 Bug fixes

- Fixed the `SetDestinationDialog` acceptance check, which compared against a
  Qt signal (`QDialog.accepted`) instead of `QDialog.DialogCode.Accepted` and
  left the post-dialog refresh unreachable.
- Fixed a fallback path that aliased two runtime dictionaries to one object (`columns = rows = {}`).

### 🧹 Internal cleanup

- De-duplicated the token → trigger → wait → fetch update flow into a shared
  `fetch_location_update()` helper used by the startup worker and the manual
  "Update Data" action.
- Added `requirements.txt`, mirroring the in-code dependency validation map.

---

## Version 1.0.0 — First stable release

The first 1.0 release, built from the 0.14.0 development line and archived on
the `version/1.0.0` branch as `main_1.0.0.py`. It includes everything listed
under 0.14.0, plus:

### 📁 Per-user data directory

- Logs, sessions, and the SQLite database are stored in a per-user directory
  instead of next to the script:
    - Windows: `%LOCALAPPDATA%\RBC-Map`
    - macOS / Linux: `$XDG_DATA_HOME/RBC-Map` (default `~/.local/share/RBC-Map`)
- Bundled assets (such as `images/`) are resolved next to the executable in
  packaged (Nuitka) builds and next to the script otherwise.

### 🐧 Linux

- Software-rendering fallback for virtual machines with incomplete GPU
  support: Chromium GPU compositing is disabled and Qt Quick / OpenGL use
  software rendering, so the embedded browser and app widgets still draw.
- The main window explicitly requests minimize, maximize, and system-menu
  controls, and has a minimum size of 900×600, for desktops that otherwise
  omit them.

### 📘 Documentation

- Refreshed the README, help documentation, and screenshots for the release.

## Version 1.0.5 — Keyring credentials, packaged installers & fixes

The first release with packaged installers (Windows, macOS, Debian/Ubuntu,
Fedora and Arch). Development versions 1.0.3 and 1.0.4 lived only on `dev` and
were never released separately; their changes ship here as 1.0.5.

### 🔐 Saved sign-in and credential storage

- Characters without a saved session cookie now submit the saved credentials
  after the login form is ready and capture the resulting session cookie.
  The app recognizes RavenBlack's signed-out login fields and recovers by
  submitting the saved password when a stored cookie is rejected.
- Asynchronous login callbacks and retries are bound to a per-request ID so
  stale results from a previous character cannot clear or consume the
  current login's state; switching to a character without a saved cookie
  signs out first so another session is not reused. Queueing a newer
  password login also invalidates any pending saved-cookie check, so a
  stale callback cannot displace the newer attempt.
- Passwords and session-cookie values are stored through the operating
  system credential store (`keyring`) instead of plaintext SQLite values,
  with legacy-data migration on startup. Entries are scoped by a persistent
  per-database namespace, including one-time migration of entries created
  by the earlier bare-ID implementation; failed character creates and
  edits remain atomic, and edits restore the previous secret if the
  database commit fails.
- On Linux, keyring calls are bounded (3 seconds) and a hung backend is
  quarantined until restart; an opt-in `RBC_MAP_CREDENTIAL_STORAGE=sqlite`
  profile keeps credentials in a separate `RBC-Map-SQLite` data folder for
  systems without a usable keyring. Timed-out writes make an atomic commit
  decision so a late backend completion cannot replace a credential after
  rollback, and the Secret Service lock check works through chained
  backends while respecting backend precedence and read fallback order.
- Legacy Chromium cookie stores are removed recursively, including
  `Network/Cookies*` files.
- Added a Linux installation guide covering Mint/Ubuntu package requirements,
  native-package alternatives, keyring setup, and the plaintext SQLite fallback.

### 🗺️ Map data and community updates

- Database update failures propagate to their callers so startup and
  manual refreshes can report unsuccessful updates.
- Incomplete or malformed building payloads no longer erase existing local
  building data.
- Transit observations canonicalize trailing `Station` labels and keep one
  transit row per map cell, preventing duplicate names such as `Calliope`
  and `Calliope Station`.
- Manual update status text warns that the bot refresh may take up to one
  minute; the "Update Data" help now correctly describes requesting shop,
  guild, and community building locations from the update service.

### 🐧 Linux startup and layout

- Webview destination state is initialized before early load callbacks,
  and first-launch logging tolerates a schema that has not been created
  yet while still reporting other errors.
- The navigation panel width is user-resizable and its contents respond to
  available window height and panel width; dragging the splitter rescales
  the minimap. The panel keeps a minimum width that fits the character
  buttons.

### 🛠️ Maintenance

- Bumped the version to 1.0.5; the entry point is now `main_1.0.5.py`.
- **Shopping List Tool:** changing the Charisma level now reloads the
  Available Items list at the selected discount prices instead of only
  repricing items already on the list, so prices update even with an
  empty shopping list.
- **Saved data carried over on upgrade:** 1.0.0 moved the database and
  session data to the per-user data folder but never copied the old data,
  so upgrading users started with no saved characters, settings, or
  logins. On launch, the app now copies `sessions/` (or
  `testing/sessions/`) from next to the script into the data folder when
  the new database is missing or has no saved characters. Originals are
  left untouched, browser-profile files already in the data folder are
  kept, a replaced empty database is kept as
  `rbc_map_data.db.pre-migration`, and a failed copy is retried next
  launch. The migration happens at most once (recorded by
  `.legacy-migration-done` in the sessions folder), so deleting characters
  later never brings old ones back.
- Runtime dependencies are pinned to the locally validated versions.
- Added a Python validation workflow with syntax, Unicode-token,
  regression, and release-tree checks.
- CI now runs the Shopping List Charisma repricing regression check (AUD-048).
- Added startup-layout, auto-login, credential-store, database-update, and
  legacy-migration regression checks, including Linux keyring timeout and
  chained-backend coverage.
- Added controlled cross-platform release packaging workflows with frozen
  resource/keyring self-checks, user-data-preserving Windows installation,
  and unsigned artifact handling pending code-signing approval.
- Hardened release packaging with one resolved source commit per workflow,
  cross-platform checksum artifacts, macOS-safe resource assertions, explicit
  NSIS discovery, and installed Linux launcher smoke tests.
- Fixed the Arch packaging job to install every declared dependency before
  the package installation test, and added the legacy-migration regression suite
  to CI so it runs on every validation build.
- Extended legacy data migration to pre-1.0 Windows install locations (`%LOCALAPPDATA%` and Program Files session
  folders), hardened POSIX data
  directory and database file permissions to `0700`/`0600`, and added a real
  X11 (Xvfb) smoke check for installed Linux packages alongside the existing
  offscreen check.
- Added the historical `RBC Community Map` Program Files folder name and
  UAC VirtualStore locations to Windows legacy-data migration so upgrades
  from 32-bit, older, and virtualized installations retain their saved characters
  and settings.
- Strengthened the GUI self-check to verify WebEngine actually paints pixels (shown window, exposed handle, non-blank
  frame) on X11/Windows/macOS; the
  offscreen Linux run keeps a load-only mode.
- Build separate Apple Silicon and Intel macOS DMGs. In Arch CI, run the
  packaged-app smoke checks as the unprivileged builder so GNOME Keyring
  starts inside the build container.
- Use the host C++ and GLib runtimes in Linux packages to avoid graphics-driver
  and desktop-module conflicts. Check the Debian installer on Ubuntu 24.04.
- Removed the tracked `scratch.py` design-demo artifact from the release
  tree.
- Reintegrated credential storage into the single monolithic application
  file; no separate runtime module is required.
- Corrected stale BeautifulSoup and crowdsourced-reporting documentation
  and refreshed the README and help documentation.
- Show Power, Guild, and Cost captions once in the Powers Information details panel.
- Populate catalog shop names even when the location feed supplies no shop coordinates.

## Development fixes on `dev`

- Newly learned shop, guild, and community-building locations refresh the
  in-session minimap without loading saved credentials or requiring a manual
  data update. Discovery refreshes reuse the active theme's cached
  background textures instead of re-downloading them.
- Automatic compass routes now recalculate as the player moves, including
  after transit arrival, while manually selected overlay routes remain sticky.
- Street selectors now follow canonical database ID order, hide duplicate full
  city-limit aliases, and consistently display `NCL`/`WCL` at the map borders.
- Legacy border-building rows using full city-limit aliases are normalized
  instead of duplicated, and recent destinations continue to show their names.
- Bank selector mappings and transit deduplication also use canonical border
  labels, including cleanup of legacy alias-spelled duplicate rows.
- Alias-aware transit and recent-history lookups now filter in SQLite instead
  of scanning every table row for each remote-feed entry.
- Added post-migration location indexes for building tables so those filtered
  lookups remain efficient as community data grows and schema rebuilds cannot
  leave the indexes missing until the next launch.
- Power Reference now routes to the same guild square as the main destination
  picker and records the destination in Recents. Battle Cloak uses the nearest
  known Peacekeepers Mission square.
- Adding a character clears the previous character's route during sign-in and
  loads the new profile's saved destination after login. Characters without a
  saved destination show **No Destination Set**.
- Release builds now take their version from a single `RELEASE_VERSION`
  setting in the release workflow. Package names, artifact names, the entry
  point and the frozen self-checks all follow it, and a new
  `tools/check_release_version.py` check fails if a hard-coded version is left
  behind or the setting no longer matches `VERSION_NUMBER`. The regression
  check scripts locate `main_<version>.py` through `tools/entry_point.py`, so
  a version bump no longer breaks them.
- The Windows installer's `.sha256` file now uses an LF line ending, matching
  the Linux and macOS checksum files.
- The bundled Fern theme now appears in the CSS dialog as an available
  profile (not active by default). It is read from `css/fern.css`, so app
  updates to the theme apply; editing and applying it saves your own copy.
  Deleting it is permanent, and an existing profile named Fern is never
  overwritten.
- Stored CSS profiles keep their original rule order, so `@import` lines (such as theme fonts) load again. CSS is
  injected into the game page as a
  JSON string, so backticks or `${...}` in a theme can no longer break it.
- Shop and guild locations are learned from a tavern barman's tip ("The
  closest shop to here is …, right by … and …", "… is right next to … and …
  today"). Only names already in the shop and guild lists are accepted, quotes
  are matched loosely, and both streets must exist.
- Standing on a hidden guild now records that guild's location, since guilds
  are not drawn as map buildings the page learner can see.
- Both are reported once per session, like other discovered locations, when **Contribute Discovered Locations** is on.
- Location reporting is now off until you opt in: before the first-start
  prompt is answered, and if the saved choice can't be read, nothing is sent.
  The first-start prompt and turning reporting on in Settings both show the
  same terms, and Settings requires **I Agree**. The terms and README now say
  that a report can show roughly where your character was, since a building
  is reported where you find it.
- The 15 guild names are seeded at startup, so barman tips and hidden guilds
  are recognized before the first data sync. Tip matching ignores apostrophes,
  and a page replayed with Back can no longer restore an older shop or guild
  location learned earlier in the session.
- If you opted in to location sharing under the earlier terms, sharing is
  paused and the updated terms are shown once at startup; it resumes only if
  you agree. Peacekeepers Missions are never moved by a barman tip.
- "<name> stole N coins from you" now deducts the stolen coins; the coin
  parser read the vampire's name as the amount and failed. A coin-parsing
  failure also no longer stops locations being learned from the same page.
- Pocket coins: a balance shown on the page is no longer adjusted again by
  a theft, gift, find, deposit or withdrawal on the same page, and minimap
  zoom or Back/Forward no longer change your coins: only freshly loaded
  pages update them, so an older page can't overwrite your current balance.
- Every coin event line on a page now counts: if you were robbed (or given
  coins) several times while idle, each one is applied, not just the first.
- Shop and guild locations are cleared when their scheduled move time passes (at launch if it passed while the app was
  closed, and by a timer while it
  runs), so the map no longer shows pre-move locations. Peacekeepers Missions
  are not affected.
- Shop and guild locations you find in game (map, barman tip, or standing on
  a guild) are time-stamped. A data update keeps any you found after the
  update's snapshot was taken, instead of resetting them.
- Local sightings also survive equal-second snapshot timestamps. Power Reference
  waits for an owed expiry reload before saving a moving guild's destination.
- Setting a guild destination from Power Reference first applies any move
  whose time has passed and any map reload still owed, so an expired guild
  square is never saved.
- Locations are stored under their real names. The location feed, community data and building seed
  used different spellings. Examples include "Bakers Tavern" for "Baker's
  Tavern", "Scrolls ‘n’ Stuff" for
  "Scrolls 'n' Stuff", "Ace Porn" for "Ace Pawn". These differences put duplicate
  entries in the dropdowns and left one copy without a location. Every
  spelling now resolves to the real name, existing duplicates are merged at
  startup (keeping the copy that knows a location), and learning from the map
  or a barman tip only updates a location. Building names are also read with
  the page's own spacing, which had produced `D 'dary Manor`.
- Location dropdowns sort alphabetically ignoring case, so lowercase names
  and newly learned locations appear in order. Street dropdowns keep their
  order: ABC streets as they appear on the map, numbered streets by number.
- New opt-in reporter credit, chosen in the same dialog where you agree to
  share discovered locations (the first-start prompt, or Settings →
  "Contribute Discovered Locations"). It is its own optional checkbox, so
  agreeing to share never turns it on. When it is on, the locations you
  share are credited to the character you choose:
  one of your saved characters or a typed name, so a thrall that sits in a
  bar collecting tips can credit your main. The name is sent as the report's
  credit, which the update bot already stores and publishes with the
  location. Credit is off by default and is sent only while Contribute
  Discovered Locations is on. The sharing terms now say a character name is
  included only with this option on.
  If you already share, the update pauses sharing and shows the new credit
  option. Sharing resumes only if you agree.
- Turning off Contribute Discovered Locations now holds after a restart even
  when the setting can't be saved to the database (for example while it is
  locked): the opt-out is kept in a small file beside the database, and if
  that fails too, the app says the setting may turn back on at restart.
- Discovered-location reports are now retried instead of being lost for the
  rest of the session: a sighting only counts as sent after the server
  accepts it, and connection failures, server errors (5xx) and rate limiting (429) release it for the next sighting
  while permanent rejections (other
  4xx) stay suppressed. Sightings queued while reporting is off stay
  reportable once it is turned on.
- Bumped the version to 1.0.6; the entry point is now `main_1.0.6.py`.
- The Database Viewer no longer shows stored passwords or session-cookie
  values; those cells read "•••••• (hidden)".
- Minimap textures from a theme are only downloaded over https, only when the
  server sends an image, and only up to 4 MB.
- One malformed entry in the community-buildings feed is now skipped on its
  own instead of discarding the whole merge.
- Deleting a character now also removes its coin balance, destinations,
  recent destinations and last-active record, so no orphaned rows remain in
  the database.
- The Log Viewer only opens and deletes files inside the log folder; a crafted
  list entry can no longer read or delete files elsewhere.
- Closing the app during its startup data refresh now waits for the worker to stop before exiting.
- Partial refreshes preserve shop or guild data the server omitted. The shared freshness timestamp advances only when
  both datasets are present.
- A malformed or future server timestamp is no longer stored as the freshness timestamp, and one stored by an earlier
  build no longer stops a corrected update from downloading.
- The PDF, Word and EPUB help no longer contain dead links. Splitting the
  guide into one topic per section had turned 35 cross-section references into
  links to a page that is never generated, so they did nothing when clicked;
  the exports are rebuilt and those references are now plain text there,
  because a section no longer has a page of its own to link to. The compiled
  CHM keeps its links. A new `tools/check_help_bundle.py` check now runs in
  CI and verifies the help sources, the `.hhp`/`.hhc` topic lists and the
  four exported files.
- Agreeing to share discovered locations with a renamed reporter credit no
  longer credits reports to the previous name when the rename cannot be
  saved; credit turns off instead (reports are shared without a name until
  a credit is saved), with a warning that says so. If turning credit off
  can't be recorded either, it stays off only for this session, and the
  previous name may return after a restart; the warning says so too.
- An untrusted, future-dated server timestamp is no longer used as the cutoff
  for keeping locations learned in game, so those sightings survive the
  refresh instead of being cleared by it.
- Merging duplicate sightings no longer clears the stored building revision,
  so a refresh at the same revision keeps the buildings learned in game. A
  snapshot that replaces the building tables still clears it, including one
  written by an older build.
- The Damage Calculator's shop list no longer fails when an item row has no
  shop name.
- A refresh now expires shop and guild sightings whose move time has passed
  before it restores locations learned in game, so pre-move coordinates are
  not restored with a fresh deadline. Locations from an earlier feed copy are
  no longer treated as in-game sightings when the server timestamp cannot be
  trusted.
- A database created by the previous build replaces its building-revision
  triggers on the next update, so existing installations get the same protection
  as a fresh one.
- A shop or guild found in game after its move time no longer keeps that
  passed move time through a refresh, so it expires with the feed's next
  schedule instead of staying on the map.
- A shop or guild refresh that is older than the data already stored (for
  example a slow startup update finishing after a manual Update Data) no
  longer resets locations to the older data. Shops and guilds each remember
  the update they last applied, so this holds even after an update that
  carried no building list.
- The freshness timestamp now advances only when the update also carried a
  well-formed building list, so a later update at the same timestamp still
  refreshes stale buildings.
- A feed spelling of a shop or guild that differs from the stored name (and
  isn't a listed real name) now updates the stored row, so the location and
  the shop's inventory stay under one name. A newer in-game sighting under
  such a spelling is kept on that same row, so the place is not shown twice.
- If redrawing the map after a discovery fails, the redraw is retried within
  a minute instead of waiting for a manual update.
- A manual Direct/Transit choice now applies only to the character and
  destination it was made for, and compass routes start from your character
  even after moving the minimap view with the map controls; the nearest-place
  lines and the info panel measure from your character too.
- Coin balances from a page are no longer written to a different character
  when you switch characters while the page is loading, or when you select a
  character while the first page is still loading.
- The README now notes that a custom stylesheet loading resources from other
  sites makes requests to them, like the Fern theme.
- Arriving on a hidden guild at the northern city limits is now learned at
  every minimap zoom, not only at zoom 3.
- The map checks timestamps against the server time supplied with each
  download. An incorrect PC clock can no longer make fresh shop and guild
  data look invalid.
