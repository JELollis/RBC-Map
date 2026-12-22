"""Host checks for gate 3 map widget, actions, and compact overlay.

Run with the host build venv:

    /home/jonathan/rbc-android/env/bin/python \
        experiments/android/check_map_widget.py

The checks run offscreen. They use the standalone probe map data (real city
street tables, sample locations) and never open the production database.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from map_widget import MapCanvas, MapState, MapWorkspace  # noqa: E402


def find_combo_index(overlay, prefix: str) -> int:
    for index in range(overlay.destination_combo.count()):
        if overlay.destination_combo.itemText(index).startswith(prefix):
            return index
    raise AssertionError(f"destination option not found: {prefix}")


def main() -> int:
    app = QApplication.instance() or QApplication([])
    state = MapState()

    # Real city street tables and sample locations are loaded.
    assert len(state.columns) == 102
    assert len(state.rows) == 102
    assert state.get_intersection_name((42, 42)) == "Kraken & 21st"
    for key, pixmap in state.map_icons.items():
        assert not pixmap.isNull(), f"icon did not load: {key}"
    for key in (
        "banks_coordinates",
        "taverns_coordinates",
        "transits_coordinates",
        "shops_coordinates",
        "guilds_coordinates",
        "places_of_interest_coordinates",
        "user_buildings_coordinates",
    ):
        assert getattr(state, key), f"missing sample map data: {key}"

    # Recenter centers the drawing square (character_square) in the viewport.
    assert (state.column_start, state.row_start) == (41, 41)
    assert state.column_start + state.zoom_level // 2 == state.character_square[0]
    assert state.row_start + state.zoom_level // 2 == state.character_square[1]

    # Real map rendering produces a non-empty pixmap.
    base = state.render_map(300)
    assert not base.isNull()
    assert base.width() == 300 and base.height() == 300
    colors = {
        base.toImage().pixelColor(x, y).rgb()
        for x in range(0, 300, 10)
        for y in range(0, 300, 10)
    }
    assert len(colors) >= 4, f"map looks blank: {len(colors)} colors"
    green = QColor("#008000")
    purple = QColor(170, 0, 170)
    base_green = state.color_pixel_count(base, green, tolerance=4)
    base_purple = state.color_pixel_count(base, purple, tolerance=4)

    # Nearest-location info is populated with AP costs.
    for key in ("bank", "transit", "tavern"):
        assert key in state.info and "AP:" in state.info[key], state.info
    assert state.info["destination"] == "No Destination Set"
    assert state.compass_text == "Compass: None"

    # The game board is fixed at 3x3; the mobile map has no zoom actions.
    assert state.zoom_level == 3
    assert not hasattr(state, "zoom_in")
    assert not hasattr(state, "zoom_out")

    # Click-to-recenter and recenter actions.
    state.recenter_from_click(50, 50, 300)
    assert (state.column_start, state.row_start) == (40, 40)
    state.recenter_minimap()
    assert (state.column_start, state.row_start) == (41, 41)

    # Go-to-location action from the desktop navigation panel.
    state.goto_location("Alder", "4th")
    assert (state.column_start, state.row_start) == (3, 7)
    state.recenter_minimap()

    # Workspace + compact overlay are in the same window (no second top-level).
    app.processEvents()
    workspace = MapWorkspace()
    workspace.resize(360, 720)
    workspace.show()
    app.processEvents()
    state = workspace.state
    base_green = state.color_pixel_count(state.render_map(300), green, tolerance=4)
    base_purple = state.color_pixel_count(
        state.render_map(300), purple, tolerance=4
    )
    overlay = workspace.overlay
    assert isinstance(workspace.canvas, MapCanvas)
    assert overlay.isWindow() is False
    assert overlay.parentWidget() is workspace
    assert overlay.geometry().right() <= workspace.width()
    assert overlay.geometry().bottom() <= workspace.height()
    # The overlay starts minimized so the map stays visible on a phone.
    assert overlay.collapsed is True
    assert overlay.body.isVisible() is False
    collapsed_height = overlay.height()
    overlay.toggle_collapsed()
    app.processEvents()
    assert overlay.collapsed is False
    assert overlay.body.isVisible() is True
    expanded_height = overlay.height()
    assert expanded_height > collapsed_height
    overlay.toggle_collapsed()
    app.processEvents()
    assert overlay.collapsed is True
    assert overlay.body.isVisible() is False
    assert overlay.height() < expanded_height
    overlay.toggle_collapsed()
    app.processEvents()
    assert overlay.collapsed is False
    assert overlay.body.isVisible() is True

    # Set-destination action through the compact overlay combo.
    overlay.destination_combo.setCurrentIndex(
        find_combo_index(overlay, "Tavern · The Brass Raven")
    )
    overlay.apply_destination()
    app.processEvents()
    assert state.destination == (41, 43)
    assert state.selected_route_label == "Direct Route"
    assert state.selected_route_path == [(42, 42), (41, 43)]
    assert state.compass_text.startswith("Compass: 1")
    assert "AP: 1" in state.info["destination"]
    assert "Total AP:" in state.info["transit_destination"]
    direct_pixmap = state.render_map(300)
    direct_green = state.color_pixel_count(direct_pixmap, green, tolerance=4)
    assert direct_green > base_green + 20, (
        f"direct route line not drawn: {base_green} -> {direct_green}"
    )

    # Manual Transit Route selection from the compass overlay actions.
    overlay.select_transit_route()
    app.processEvents()
    assert state.selected_route_label == "Transit Route"
    assert state.manual_route_selection is True
    assert state.selected_route_path and len(state.selected_route_path) == 4
    transit_pixmap = state.render_map(300)
    transit_purple = state.color_pixel_count(transit_pixmap, purple, tolerance=4)
    assert transit_purple > base_purple + 20, (
        f"transit route line not drawn: {base_purple} -> {transit_purple}"
    )

    # A new destination clears a manual route choice (desktop behavior).
    overlay.destination_combo.setCurrentIndex(
        find_combo_index(overlay, "Bank · Kraken & 21st")
    )
    overlay.apply_destination()
    app.processEvents()
    assert state.destination == (43, 43)
    assert state.manual_route_selection is False
    assert state.selected_route_label in {"Direct Route", "Transit Route"}

    # Clear destination resets compass and destination info.
    overlay.clear_destination()
    app.processEvents()
    assert state.destination is None
    assert state.compass_text == "Compass: None"
    assert state.info["destination"] == "No Destination Set"
    assert state.info["transit_destination"] == "No Destination Set"

    # Overlay has no zoom buttons; Recenter is wired to the real action.
    assert not hasattr(overlay, "zoom_in_button")
    assert not hasattr(overlay, "zoom_out_button")
    assert state.zoom_level == 3
    overlay.recenter_button.click()
    assert (state.column_start, state.row_start) == (41, 41)

    workspace.close()
    app.processEvents()

    # Short narrow workspace: the expanded overlay stays inside it and
    # scrolls its body instead of overflowing.
    short = MapWorkspace()
    short.resize(360, 142)
    short.show()
    app.processEvents()
    short.overlay.toggle_collapsed()
    app.processEvents()
    geo = short.overlay.geometry()
    assert not short.overlay._docked
    assert short.overlay.collapsed is False
    assert geo.left() >= 0 and geo.top() >= 0, geo
    assert geo.right() <= short.width(), (geo, short.size())
    assert geo.bottom() <= short.height(), (geo, short.size())
    short.overlay.toggle_collapsed()
    app.processEvents()
    geo = short.overlay.geometry()
    assert geo.bottom() <= short.height(), (geo, short.size())

    # Wide workspace: the panel docks beside the map, so map and panel do not
    # cover each other.
    wide = MapWorkspace()
    wide.resize(780, 360)
    wide.show()
    app.processEvents()
    wide.overlay.toggle_collapsed()
    app.processEvents()
    assert wide.overlay._docked is True
    assert wide.canvas.geometry().right() < wide.overlay.geometry().left()
    assert wide.overlay.geometry().right() <= wide.width()
    assert wide.overlay.geometry().bottom() <= wide.height()
    wide.resize(780, 142)
    app.processEvents()
    assert wide.overlay._docked is True
    assert wide.overlay.geometry().bottom() <= wide.height()
    wide.resize(360, 720)
    app.processEvents()
    assert wide.overlay._docked is False
    assert wide.overlay.geometry().right() <= wide.width()
    assert wide.overlay.geometry().bottom() <= wide.height()
    wide.close()
    short.close()
    app.processEvents()
    del overlay, workspace, state, base, direct_pixmap, transit_pixmap, short, wide
    import gc

    gc.collect()
    print("map widget and compact overlay checks passed")
    return 0


if __name__ == "__main__":
    exit_code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # PySide6 6.12 offscreen can abort during interpreter finalization after
    # QPixmap/QPainter use; all assertions above have already run and passed.
    os._exit(exit_code)
