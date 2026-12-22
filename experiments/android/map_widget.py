"""Map widgets and actions extracted from the desktop app for Android.

The rendering, nearest-location routes, compass route choices, recenter,
click-to-recenter and info text come from ``main_1.0.6.py``.  The Android probe
uses real city street coordinates with sample locations and never opens the
production database, accounts, or game services.

``main_1.0.6.py`` is unchanged.  ``CompactNavigationOverlay`` replaces the
desktop splitter panel/toolbar with one collapsible floating panel over the
full-screen map.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from map_data import (
    CITY_LIMIT_ALIASES,
    COLOR_MAPPINGS,
    DEFAULT_MAP_ICONS,
    ICON_FILES,
    sample_map_state,
)


def canonical_street_label(name: str | None) -> str | None:
    if name is None:
        return None
    return CITY_LIMIT_ALIASES.get(name, name)


def canonical_street_names_by_coordinate(streets: dict[str, int]) -> dict[int, str]:
    names: dict[int, str] = {}
    for name, coordinate in streets.items():
        current = names.get(coordinate)
        if current is None or (
            current in CITY_LIMIT_ALIASES and name not in CITY_LIMIT_ALIASES
        ):
            names[coordinate] = name
    return names


class MapState:
    """Platform-neutral map state and actions from the desktop minimap."""

    def __init__(self, data: dict | None = None, images_dir: Path | None = None):
        data = data or sample_map_state()
        self._listeners: list[callable] = []
        self.columns = dict(data["columns"])
        self.rows = dict(data["rows"])
        self.character_x = data["character_x"]
        self.character_y = data["character_y"]
        self.character_square = tuple(data["character_square"])
        self.zoom_level = int(data["zoom_level"])
        self.column_start = int(data["column_start"])
        self.row_start = int(data["row_start"])
        self.banks_coordinates = dict(data["banks_coordinates"])
        self.taverns_coordinates = dict(data["taverns_coordinates"])
        self.transits_coordinates = dict(data["transits_coordinates"])
        self.shops_coordinates = dict(data["shops_coordinates"])
        self.guilds_coordinates = dict(data["guilds_coordinates"])
        self.places_of_interest_coordinates = dict(
            data["places_of_interest_coordinates"]
        )
        self.user_buildings_coordinates = dict(data["user_buildings_coordinates"])
        self.selected_character = {"id": 1, "name": "Probe"}
        self.destination: tuple[int, int] | None = None
        self.selected_route_label: str | None = None
        self.selected_route_description: str | None = None
        self.selected_route_path: list[tuple[int, int]] | None = None
        self.manual_route_selection = False
        self._manual_route_key = None
        self.compass_text = "Compass: None"
        self.info: dict[str, str] = {}
        self.minimap_size = 300
        self.is_updating_minimap = False

        self.color_mappings = {
            key: QColor(value) for key, value in COLOR_MAPPINGS.items()
        }
        self.minimap_background_color = QColor("#000000")
        self.minimap_text_colors = {key: QColor("white") for key in COLOR_MAPPINGS}
        self.minimap_border_colors = {key: QColor("white") for key in COLOR_MAPPINGS}
        self.minimap_route_colors = {
            "bank": QColor(self.color_mappings["bank"]),
            "tavern": QColor(self.color_mappings["tavern"]),
            "transit": QColor(self.color_mappings["transit"]),
            "direct": QColor("#008000"),
            "transit_route": QColor(170, 0, 170),
        }
        self.map_icons = self._load_icons(images_dir or Path(__file__).with_name("images"))
        self.refresh_compass_state()
        self.update_info_frame()

    @staticmethod
    def _load_icons(images_dir: Path) -> dict[str, QPixmap]:
        icons = {}
        for key in DEFAULT_MAP_ICONS:
            pixmap = QPixmap(str(images_dir / ICON_FILES[key]))
            if pixmap.isNull():
                raise FileNotFoundError(f"missing map icon: {ICON_FILES[key]}")
            icons[key] = pixmap
        return icons

    def add_listener(self, callback) -> None:
        self._listeners.append(callback)

    def _emit_changed(self) -> None:
        for callback in list(self._listeners):
            callback()

    # -----------------------
    # Lookups and routes
    # -----------------------

    @staticmethod
    def find_nearest_location(x: int, y: int, locations):
        distances = [(max(abs(lx - x), abs(ly - y)), (lx, ly)) for lx, ly in locations]
        distances.sort()
        return distances

    def find_nearest_tavern(self, x: int, y: int):
        return self.find_nearest_location(
            x, y, list(self.taverns_coordinates.values())
        )

    def find_nearest_transit(self, x: int, y: int):
        return self.find_nearest_location(
            x, y, list(self.transits_coordinates.values())
        )

    def _resolve_xy_from_labels(self, col_name, row_name):
        x = self.columns.get(col_name) if col_name is not None else None
        y = self.rows.get(row_name) if row_name is not None else None
        return x, y

    def _nearest_from_mapping(self, current_x: int, current_y: int, mapping: dict):
        min_distance = float("inf")
        nearest = None
        for key, pair in mapping.items():
            if isinstance(pair, (tuple, list)) and len(pair) == 2:
                col_label, row_label = pair
            elif isinstance(key, str) and " & " in key:
                col_label, row_label = [p.strip() for p in key.split(" & ", 1)]
            else:
                continue
            x, y = self._resolve_xy_from_labels(col_label, row_label)
            if x is None or y is None:
                continue
            d = abs(x - current_x) + abs(y - current_y)
            if d < min_distance:
                min_distance = d
                nearest = (x, y)
        return nearest

    def find_nearest_bank(self, current_x: int, current_y: int):
        return self._nearest_from_mapping(
            current_x, current_y, self.banks_coordinates
        )

    def _route_start(self) -> tuple[int, int]:
        square = getattr(self, "character_square", None)
        if square is not None:
            return square
        return (
            self.column_start + self.zoom_level // 2,
            self.row_start + self.zoom_level // 2,
        )

    @staticmethod
    def calculate_ap_cost(start: tuple[int, int], end: tuple[int, int]) -> int:
        return max(abs(start[0] - end[0]), abs(start[1] - end[1]))

    def goto_location(self, col_name: str, row_name: str) -> None:
        if col_name in self.columns:
            self.column_start = self.columns[col_name] - self.zoom_level // 2
        if row_name in self.rows:
            self.row_start = self.rows[row_name] - self.zoom_level // 2
        self.update_minimap()

    # -----------------------
    # Compass actions
    # -----------------------

    def _route_selection_key(self):
        selected = getattr(self, "selected_character", None)
        character_id = selected.get("id") if isinstance(selected, dict) else None
        destination = tuple(self.destination) if self.destination else None
        return character_id, destination

    def _select_compass_route(self, direct_route, transit_route):
        if (
            self.manual_route_selection
            and getattr(self, "_manual_route_key", None) != self._route_selection_key()
        ):
            self.manual_route_selection = False
        if self.manual_route_selection:
            if self.selected_route_label == "Direct Route":
                return direct_route
            if self.selected_route_label == "Transit Route":
                return transit_route
        selected = direct_route if direct_route[0] <= transit_route[0] else transit_route
        self.selected_route_label = (
            "Direct Route" if selected == direct_route else "Transit Route"
        )
        return selected

    def get_compass_routes(self):
        def get_arrow_description(start, end):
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
        direct_ap = max(abs(dest_x - current_x), abs(dest_y - current_y))
        direct_desc = get_arrow_description(
            (current_x, current_y), (dest_x, dest_y)
        )
        direct_path = [(current_x, current_y), (dest_x, dest_y)]
        direct_route = (direct_ap, direct_desc, direct_path)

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
            dir1 = get_arrow_description(
                (current_x, current_y), char_transit_coords
            )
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

    def refresh_compass_state(self) -> None:
        if not self.destination:
            self.compass_text = "Compass: None"
            self.selected_route_label = None
            self.selected_route_description = None
            self.selected_route_path = None
            self.manual_route_selection = False
            return
        direct_route, transit_route = self.get_compass_routes()
        selected = self._select_compass_route(direct_route, transit_route)
        self.selected_route_path = selected[2]
        self.selected_route_description = selected[1]
        self.compass_text = f"Compass: {selected[1]}"

    def set_compass_display_from_overlay(self, label: str, route_info) -> None:
        self.selected_route_label = label
        self.manual_route_selection = True
        self._manual_route_key = self._route_selection_key()
        _ap_cost, direction_desc, path_coords = route_info
        self.selected_route_description = direction_desc
        self.selected_route_path = path_coords
        self.compass_text = f"Compass: {direction_desc}"
        self.update_minimap()

    # -----------------------
    # Map actions
    # -----------------------

    def recenter_minimap(self) -> None:
        if self.zoom_level == 3:
            zoom_offset = -1
        elif self.zoom_level == 5:
            zoom_offset = 0
        elif self.zoom_level == 7:
            zoom_offset = 1
        else:
            zoom_offset = -(self.zoom_level // 2)
        self.column_start = self.character_x - zoom_offset
        self.row_start = self.character_y - zoom_offset
        self.update_minimap()

    def recenter_from_click(self, click_x: int, click_y: int, map_size: int) -> None:
        block_size = map_size // self.zoom_level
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
        self.update_minimap()

    def set_destination(self, coords: tuple[int, int] | None) -> None:
        self.destination = tuple(coords) if coords else None
        self.update_minimap()

    def clear_destination(self) -> None:
        self.destination = None
        self.update_minimap()

    def destination_options(self) -> list[tuple[str, tuple[int, int]]]:
        options: list[tuple[str, tuple[int, int]]] = []
        for name, coords in self.taverns_coordinates.items():
            if None not in coords:
                options.append((f"Tavern · {name}", tuple(coords)))
        for name, coords in self.transits_coordinates.items():
            if None not in coords:
                options.append((f"Transit · {name}", tuple(coords)))
        for key, pair in self.banks_coordinates.items():
            if isinstance(pair, (tuple, list)) and len(pair) == 2:
                x, y = self._resolve_xy_from_labels(pair[0], pair[1])
                if x is not None and y is not None:
                    options.append((f"Bank · {key}", (x + 1, y + 1)))
        for kind, mapping in (
            ("Shop", self.shops_coordinates),
            ("Guild", self.guilds_coordinates),
            ("Place", self.places_of_interest_coordinates),
            ("Lair", self.user_buildings_coordinates),
        ):
            for name, coords in mapping.items():
                if None not in coords:
                    options.append((f"{kind} · {name}", tuple(coords)))
        return options

    # -----------------------
    # Info frame
    # -----------------------

    def get_intersection_name(self, coords) -> str:
        x, y = coords
        canonical_columns = canonical_street_names_by_coordinate(self.columns)
        canonical_rows = canonical_street_names_by_coordinate(self.rows)
        column_name = canonical_columns.get(x)
        row_name = canonical_rows.get(y)
        if not column_name:
            column_name = canonical_columns.get(x - 1)
        if not row_name:
            row_name = canonical_rows.get(y - 1)
        if column_name and row_name:
            return f"{column_name} & {row_name}"
        if column_name:
            return f"{column_name} & Unknown Row"
        if row_name:
            return f"Unknown Column & {row_name}"
        return f"{x}, {y}"

    def update_info_frame(self) -> None:
        current_x, current_y = self._route_start()
        info: dict[str, str] = {}

        nearest_bank = self.find_nearest_bank(current_x, current_y)
        if nearest_bank:
            adjusted_bank_coords = (nearest_bank[0] + 1, nearest_bank[1] + 1)
            bank_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), adjusted_bank_coords
            )
            bank_intersection = self.get_intersection_name(adjusted_bank_coords)
            info["bank"] = f"Bank\n{bank_intersection} - AP: {bank_ap_cost}"

        nearest_transit = self.find_nearest_transit(current_x, current_y)
        if nearest_transit:
            transit_coords = nearest_transit[0][1]
            transit_name = next(
                (
                    name
                    for name, coords in self.transits_coordinates.items()
                    if coords == transit_coords
                ),
                "Transit",
            )
            transit_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), transit_coords
            )
            transit_intersection = self.get_intersection_name(transit_coords)
            info["transit"] = (
                f"Transit - {transit_name}\n"
                f"{transit_intersection} - AP: {transit_ap_cost}"
            )

        nearest_tavern = self.find_nearest_tavern(current_x, current_y)
        if nearest_tavern:
            tavern_coords = nearest_tavern[0][1]
            tavern_name = next(
                (
                    name
                    for name, coords in self.taverns_coordinates.items()
                    if coords == tavern_coords
                ),
                "Tavern",
            )
            tavern_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), tavern_coords
            )
            tavern_intersection = self.get_intersection_name(tavern_coords)
            info["tavern"] = (
                f"{tavern_name}\n{tavern_intersection} - AP: {tavern_ap_cost}"
            )

        if self.destination:
            destination_coords = self.destination
            destination_ap_cost = self.calculate_ap_cost(
                (current_x, current_y), destination_coords
            )
            destination_intersection = self.get_intersection_name(
                destination_coords
            )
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
            info["destination"] = (
                f"{destination_label_text}\n"
                f"{destination_intersection} - AP: {destination_ap_cost}"
            )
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
                char_transit_name = next(
                    (
                        name
                        for name, coords in self.transits_coordinates.items()
                        if coords == char_transit_coords
                    ),
                    "Transit",
                )
                dest_transit_name = next(
                    (
                        name
                        for name, coords in self.transits_coordinates.items()
                        if coords == dest_transit_coords
                    ),
                    "Transit",
                )
                destination_name = place_name if place_name else "Set Destination"
                info["transit_destination"] = (
                    f"{destination_name} - {char_transit_name} to "
                    f"{dest_transit_name}\n"
                    f"{self.get_intersection_name(dest_transit_coords)} "
                    f"- Total AP: {total_ap_via_transit}"
                )
            else:
                info["transit_destination"] = "Transit Route Info Unavailable"
        else:
            info["destination"] = "No Destination Set"
            info["transit_destination"] = "No Destination Set"
        self.info = info

    def update_minimap(self) -> None:
        if self.is_updating_minimap:
            return
        self.is_updating_minimap = True
        try:
            self.refresh_compass_state()
            self.update_info_frame()
            self._emit_changed()
        finally:
            self.is_updating_minimap = False

    # -----------------------
    # Rendering (port of draw_minimap)
    # -----------------------

    def _poi_style_key(self, name: str) -> str:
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

    def render_map(self, size: int) -> QPixmap:
        """Render the minimap pixmap; mirrors the desktop draw_minimap."""
        pixmap = QPixmap(size, size)
        painter = QPainter(pixmap)
        painter.fillRect(0, 0, size, size, self.minimap_background_color)
        block_size = size // self.zoom_level
        font_size = max(8, block_size // 4)
        border_size = 1
        font = painter.font()
        font.setPointSize(font_size)
        painter.setFont(font)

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

        def draw_label_box(
            x, y, width, base_height, bg_color, text, label_style=None
        ):
            icon_key = icon_for_style.get(label_style)
            icon_pixmap = self.map_icons.get(icon_key) if icon_key else None
            if icon_pixmap is not None and not icon_pixmap.isNull():
                cfont = painter.font()
                cfont.setPointSize(max(4, min(8, width // 8)))
                painter.setFont(cfont)
                fm = QFontMetrics(cfont)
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
                    line_h + 3,
                    min(wrapped.height() + 4, line_h * 2 + 4, max_cap),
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
                    self.minimap_border_colors.get(label_style, QColor("white"))
                )
                painter.drawRect(QRect(x, cap_y, width, cap_h))
                painter.setPen(
                    self.minimap_text_colors.get(label_style, QColor("white"))
                )
                painter.drawText(
                    QRect(x + 1, cap_y + 1, max(1, width - 2), cap_h - 2),
                    Qt.AlignmentFlag.AlignHCenter
                    | Qt.AlignmentFlag.AlignVCenter
                    | Qt.TextFlag.TextWordWrap,
                    text,
                )
                return

            label_font = painter.font()
            if self.zoom_level == 3:
                label_font.setPointSize(max(4, min(8, width // 4)))
            elif self.zoom_level == 5:
                label_font.setPointSize(max(4, min(7, width // 5)))
            elif self.zoom_level == 7:
                label_font.setPointSize(max(4, min(6, width // 6)))
            painter.setFont(label_font)
            label_font_metrics = QFontMetrics(label_font)
            if self.zoom_level >= 5:
                wrapped_rect = label_font_metrics.boundingRect(
                    QRect(0, 0, width, 1000),
                    Qt.AlignmentFlag.AlignHCenter
                    | Qt.AlignmentFlag.AlignTop
                    | Qt.TextFlag.TextWordWrap,
                    text,
                )
                label_box_height = min(wrapped_rect.height() + 4, base_height)
            else:
                label_box_height = base_height
            painter.fillRect(QRect(x, y, width, label_box_height), bg_color)
            painter.setPen(
                self.minimap_border_colors.get(label_style, QColor("white"))
            )
            painter.drawRect(QRect(x, y, width, label_box_height))
            text_rect = QRect(x, y, width, label_box_height)
            painter.setPen(
                self.minimap_text_colors.get(label_style, QColor("white"))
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

        canonical_columns = canonical_street_names_by_coordinate(self.columns)
        canonical_rows = canonical_street_names_by_coordinate(self.rows)
        for i in range(self.zoom_level):
            for j in range(self.zoom_level):
                column_index = self.column_start + j
                row_index = self.row_start + i
                x0, y0 = j * block_size, i * block_size
                painter.setPen(QColor("white"))
                painter.drawRect(
                    x0, y0, block_size - border_size, block_size - border_size
                )
                column_name = canonical_columns.get(column_index)
                row_name = canonical_rows.get(row_index)
                if (
                    column_index < 1
                    or column_index > 200
                    or row_index < 1
                    or row_index > 200
                ):
                    rect = QRect(
                        x0 + border_size,
                        y0 + border_size,
                        block_size - 2 * border_size,
                        block_size - 2 * border_size,
                    )
                    painter.fillRect(rect, self.color_mappings["edge"])
                elif column_index % 2 == 0 or row_index % 2 == 0:
                    rect = QRect(
                        x0 + border_size,
                        y0 + border_size,
                        block_size - 2 * border_size,
                        block_size - 2 * border_size,
                    )
                    painter.fillRect(rect, self.color_mappings["street"])
                else:
                    rect = QRect(
                        x0 + border_size,
                        y0 + border_size,
                        block_size - 2 * border_size,
                        block_size - 2 * border_size,
                    )
                    painter.fillRect(rect, self.color_mappings["alley"])
                if column_name and row_name:
                    label_text = f"{column_name} & {row_name}"
                    label_height = block_size // 3
                    draw_label_box(
                        x0 + 2,
                        y0 + 2,
                        block_size - 4,
                        label_height,
                        self.color_mappings["intersect"],
                        label_text,
                        "intersect",
                    )

        def label_height_for_zoom():
            if self.zoom_level >= 5:
                current_font = painter.font()
                current_font.setPointSize(
                    max(4, min(7, block_size // 5))
                    if self.zoom_level == 5
                    else max(4, min(6, block_size // 6))
                )
                metrics = QFontMetrics(current_font)
                line_height = metrics.lineSpacing()
                return min(line_height * 2 + 4, block_size)
            return block_size // 3

        for bank_key in self.banks_coordinates.keys():
            if " & " not in bank_key:
                continue
            col_name, row_name = bank_key.split(" & ")
            col = self.columns.get(col_name, 0)
            row = self.rows.get(row_name, 0)
            if col is not None and row is not None:
                draw_label_box(
                    (col + 1 - self.column_start) * block_size,
                    (row + 1 - self.row_start) * block_size,
                    block_size,
                    label_height_for_zoom(),
                    self.color_mappings["bank"],
                    "BANK",
                    "bank",
                )

        def draw_mapping(mapping, color_key, style_key):
            for name, (column_index, row_index) in mapping.items():
                if column_index is not None and row_index is not None:
                    draw_label_box(
                        (column_index - self.column_start) * block_size,
                        (row_index - self.row_start) * block_size,
                        block_size,
                        label_height_for_zoom(),
                        self.color_mappings[color_key],
                        name,
                        style_key,
                    )

        draw_mapping(self.taverns_coordinates, "tavern", "tavern")
        draw_mapping(self.transits_coordinates, "transit", "transit")
        draw_mapping(
            self.user_buildings_coordinates, "user_building", "user_building"
        )
        draw_mapping(self.shops_coordinates, "shop", "shop")
        draw_mapping(self.guilds_coordinates, "guild", "guild")
        for name, (column_index, row_index) in (
            self.places_of_interest_coordinates.items()
        ):
            if column_index is not None and row_index is not None:
                style_key = self._poi_style_key(name)
                color = self.color_mappings.get(
                    style_key, self.color_mappings["placesofinterest"]
                )
                draw_label_box(
                    (column_index - self.column_start) * block_size,
                    (row_index - self.row_start) * block_size,
                    block_size,
                    label_height_for_zoom(),
                    color,
                    name,
                    style_key,
                )

        current_x, current_y = self._route_start()
        nearest_tavern = self.find_nearest_tavern(current_x, current_y)
        nearest_bank = self.find_nearest_bank(current_x, current_y)
        nearest_transit = self.find_nearest_transit(current_x, current_y)

        if nearest_tavern:
            nearest_tavern_coords = nearest_tavern[0][1]
            painter.setPen(
                QPen(self.minimap_route_colors.get("tavern", QColor("orange")), 3)
            )
            painter.drawLine(
                (current_x - self.column_start) * block_size + block_size // 2,
                (current_y - self.row_start) * block_size + block_size // 2,
                (nearest_tavern_coords[0] - self.column_start) * block_size
                + block_size // 2,
                (nearest_tavern_coords[1] - self.row_start) * block_size
                + block_size // 2,
            )
        if nearest_bank:
            painter.setPen(
                QPen(self.minimap_route_colors.get("bank", QColor("blue")), 3)
            )
            painter.drawLine(
                (current_x - self.column_start) * block_size + block_size // 2,
                (current_y - self.row_start) * block_size + block_size // 2,
                (nearest_bank[0] + 1 - self.column_start) * block_size
                + block_size // 2,
                (nearest_bank[1] + 1 - self.row_start) * block_size
                + block_size // 2,
            )
        if nearest_transit:
            nearest_transit_coords = nearest_transit[0][1]
            painter.setPen(
                QPen(self.minimap_route_colors.get("transit", QColor("red")), 3)
            )
            painter.drawLine(
                (current_x - self.column_start) * block_size + block_size // 2,
                (current_y - self.row_start) * block_size + block_size // 2,
                (nearest_transit_coords[0] - self.column_start) * block_size
                + block_size // 2,
                (nearest_transit_coords[1] - self.row_start) * block_size
                + block_size // 2,
            )

        if (
            self.destination is not None
            and self.selected_route_label == "Direct Route"
            and self.selected_route_path
            and len(self.selected_route_path) >= 2
        ):
            painter.setPen(
                QPen(self.minimap_route_colors.get("direct", QColor("green")), 3)
            )
            painter.drawLine(
                (current_x - self.column_start) * block_size + block_size // 2,
                (current_y - self.row_start) * block_size + block_size // 2,
                (self.destination[0] - self.column_start) * block_size
                + block_size // 2,
                (self.destination[1] - self.row_start) * block_size
                + block_size // 2,
            )

        if (
            self.destination is not None
            and self.selected_route_label == "Transit Route"
            and self.selected_route_path
            and len(self.selected_route_path) >= 2
        ):
            painter.setPen(
                QPen(
                    self.minimap_route_colors.get(
                        "transit_route", QColor(170, 0, 170)
                    ),
                    3,
                )
            )
            dest_x, dest_y = self.destination
            nearest_transit_to_player = self.find_nearest_transit(
                current_x, current_y
            )
            nearest_transit_to_dest = self.find_nearest_transit(dest_x, dest_y)
            same_transit = False
            if nearest_transit_to_player and nearest_transit_to_dest:
                same_transit = (
                    nearest_transit_to_player[0][1]
                    == nearest_transit_to_dest[0][1]
                )
            if same_transit:
                painter.drawLine(
                    (current_x - self.column_start) * block_size + block_size // 2,
                    (current_y - self.row_start) * block_size + block_size // 2,
                    (dest_x - self.column_start) * block_size + block_size // 2,
                    (dest_y - self.row_start) * block_size + block_size // 2,
                )
            else:
                def segment(start, end):
                    px1 = (start[0] - self.column_start) * block_size + block_size // 2
                    py1 = (start[1] - self.row_start) * block_size + block_size // 2
                    px2 = (end[0] - self.column_start) * block_size + block_size // 2
                    py2 = (end[1] - self.row_start) * block_size + block_size // 2
                    if (
                        not (px1 < 0 and px2 < 0)
                        and not (px1 > size and px2 > size)
                        and not (py1 < 0 and py2 < 0)
                        and not (py1 > size and py2 > size)
                    ):
                        painter.drawLine(px1, py1, px2, py2)

                if nearest_transit_to_player:
                    segment(
                        (current_x, current_y),
                        nearest_transit_to_player[0][1],
                    )
                if nearest_transit_to_dest and self.destination:
                    segment(nearest_transit_to_dest[0][1], (dest_x, dest_y))

        painter.end()
        return pixmap

    # -----------------------
    # Probe helper
    # -----------------------

    @staticmethod
    def color_pixel_count(
        pixmap: QPixmap, target: QColor, tolerance: int = 24, step: int = 2
    ) -> int:
        image = pixmap.toImage()
        count = 0
        for y in range(0, image.height(), step):
            for x in range(0, image.width(), step):
                color = image.pixelColor(x, y)
                if (
                    abs(color.red() - target.red()) <= tolerance
                    and abs(color.green() - target.green()) <= tolerance
                    and abs(color.blue() - target.blue()) <= tolerance
                ):
                    count += 1
        return count


class MapCanvas(QWidget):
    """Responsive map canvas; click recenters like the desktop minimap."""

    def __init__(self, state: MapState, parent=None):
        super().__init__(parent)
        self.state = state
        self._pixmap: QPixmap | None = None
        self._map_size = 0
        self._map_x = 0
        self._map_y = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(96, 96)
        self.state.add_listener(self.refresh)
        self.refresh()

    def map_size_for_widget(self) -> int:
        return max(96, min(self.width(), self.height()))

    def refresh(self) -> None:
        size = self.map_size_for_widget()
        self._map_size = size
        self._map_x = max(0, (self.width() - size) // 2)
        self._map_y = max(0, (self.height() - size) // 2)
        self.state.minimap_size = size
        self._pixmap = self.state.render_map(size)
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.refresh()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.state.minimap_background_color)
        if self._pixmap is not None:
            painter.drawPixmap(self._map_x, self._map_y, self._pixmap)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pixmap is not None:
            point = event.position().toPoint()
            click_x = point.x() - self._map_x
            click_y = point.y() - self._map_y
            if 0 <= click_x < self._map_size and 0 <= click_y < self._map_size:
                self.state.recenter_from_click(click_x, click_y, self._map_size)
                return
        super().mousePressEvent(event)


class CompactNavigationOverlay(QFrame):
    """Collapsible phone navigation overlay with the real map actions."""

    def __init__(self, state: MapState, canvas: MapCanvas, parent=None):
        super().__init__(parent)
        self.state = state
        self.canvas = canvas
        self.collapsed = False
        self.setObjectName("compactNavOverlay")
        self.setStyleSheet(
            "#compactNavOverlay {"
            " background-color: rgba(18, 23, 30, 235);"
            " border: 2px solid #526070;"
            " border-radius: 10px;"
            "}"
            "#compactNavOverlay QLabel { color: white; background: transparent; }"
            "#compactNavOverlay QPushButton {"
            " color: white; background-color: #344154;"
            " border: 1px solid #6f8199; border-radius: 5px;"
            " padding: 5px 8px;"
            "}"
            "#compactNavOverlay QPushButton:pressed { background-color: #52657d; }"
            "#compactNavOverlay QComboBox {"
            " color: white; background-color: #263140;"
            " border: 1px solid #6f8199; border-radius: 5px; padding: 4px;"
            "}"
            "#compactNavOverlay QScrollArea { background: transparent; border: none; }"
        )
        self._docked = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 10)
        outer.setSpacing(5)

        header = QHBoxLayout()
        self.title_label = QLabel("Navigation")
        font = self.title_label.font()
        font.setBold(True)
        self.title_label.setFont(font)
        header.addWidget(self.title_label)
        header.addStretch(1)
        self.toggle_button = QPushButton("Minimize")
        self.toggle_button.clicked.connect(self.toggle_collapsed)
        header.addWidget(self.toggle_button)
        outer.addLayout(header)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(4)

        self.location_label = QLabel()
        self.location_label.setWordWrap(True)
        body_layout.addWidget(self.location_label)

        self.compass_label = QLabel()
        self.compass_label.setWordWrap(True)
        body_layout.addWidget(self.compass_label)

        self.route_row = QHBoxLayout()
        self.direct_button = QPushButton("Direct")
        self.direct_button.clicked.connect(self.select_direct_route)
        self.route_row.addWidget(self.direct_button)
        self.transit_button = QPushButton("Transit")
        self.transit_button.clicked.connect(self.select_transit_route)
        self.route_row.addWidget(self.transit_button)
        body_layout.addLayout(self.route_row)

        self.destination_label = QLabel()
        self.destination_label.setWordWrap(True)
        body_layout.addWidget(self.destination_label)
        self.transit_destination_label = QLabel()
        self.transit_destination_label.setWordWrap(True)
        body_layout.addWidget(self.transit_destination_label)

        dest_row = QHBoxLayout()
        self.destination_combo = QComboBox()
        self.destination_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.destination_combo.setMinimumContentsLength(8)
        self.destination_combo.setMinimumWidth(0)
        self.destination_combo.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        for label, _coords in self.state.destination_options():
            self.destination_combo.addItem(label)
        dest_row.addWidget(self.destination_combo, 1)
        self.set_button = QPushButton("Set")
        self.set_button.clicked.connect(self.apply_destination)
        dest_row.addWidget(self.set_button)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_destination)
        dest_row.addWidget(self.clear_button)
        body_layout.addLayout(dest_row)

        action_row = QHBoxLayout()
        self.recenter_button = QPushButton("Recenter")
        self.recenter_button.clicked.connect(self.state.recenter_minimap)
        action_row.addWidget(self.recenter_button)
        body_layout.addLayout(action_row)

        self.bank_label = QLabel()
        self.bank_label.setWordWrap(True)
        body_layout.addWidget(self.bank_label)
        self.transit_label = QLabel()
        self.transit_label.setWordWrap(True)
        body_layout.addWidget(self.transit_label)
        self.tavern_label = QLabel()
        self.tavern_label.setWordWrap(True)
        body_layout.addWidget(self.tavern_label)
        body_layout.addStretch(1)
        self.body.setStyleSheet("background: transparent;")

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidget(self.body)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scroll_area.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.scroll_area.viewport().setStyleSheet("background: transparent;")
        outer.addWidget(self.scroll_area, 1)
        self.state.add_listener(self.refresh)
        self.refresh()
        self.set_collapsed(True)

    def refresh(self) -> None:
        self.location_label.setText(
            f"Location: {self.state.get_intersection_name(self.state.character_square)}"
        )
        self.compass_label.setText(self.state.compass_text)
        self.destination_label.setText(self.state.info.get("destination", ""))
        self.transit_destination_label.setText(
            self.state.info.get("transit_destination", "")
        )
        self.bank_label.setText(self.state.info.get("bank", ""))
        self.transit_label.setText(self.state.info.get("transit", ""))
        self.tavern_label.setText(self.state.info.get("tavern", ""))
        self.direct_button.setEnabled(self.state.destination is not None)
        self.transit_button.setEnabled(self.state.destination is not None)
        self.adjustSize()

    def toggle_collapsed(self) -> None:
        self.collapsed = not self.collapsed
        self.scroll_area.setVisible(not self.collapsed)
        self.toggle_button.setText("Expand" if self.collapsed else "Minimize")
        self.adjustSize()
        self.reposition()

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed != self.collapsed:
            self.toggle_collapsed()

    def apply_destination(self) -> None:
        options = self.state.destination_options()
        index = self.destination_combo.currentIndex()
        if 0 <= index < len(options):
            self.state.set_destination(options[index][1])

    def clear_destination(self) -> None:
        self.state.clear_destination()

    def select_direct_route(self) -> None:
        if self.state.destination is None:
            return
        direct_route, _transit_route = self.state.get_compass_routes()
        self.state.set_compass_display_from_overlay("Direct Route", direct_route)

    def select_transit_route(self) -> None:
        if self.state.destination is None:
            return
        _direct_route, transit_route = self.state.get_compass_routes()
        self.state.set_compass_display_from_overlay("Transit Route", transit_route)

    def set_docked(self, docked: bool) -> None:
        """Dock the panel beside the map on wide screens."""
        if docked == self._docked:
            return
        self._docked = docked
        if docked:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.setSizePolicy(
                QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
            )
        else:
            self.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
            )

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        if self._docked:
            margin = 10
            width = min(360, max(240, parent.width() // 2 - margin))
            self.setFixedWidth(width)
            return
        margin = 10
        width = min(360, max(240, parent.width() - 2 * margin))
        self.setFixedWidth(width)
        self.adjustSize()
        available = max(0, parent.height() - 2 * margin)
        height = min(self.sizeHint().height(), available)
        height = max(height, min(self.minimumSizeHint().height(), available))
        self.setFixedHeight(height)
        x = max(margin, parent.width() - width - margin)
        y = max(margin, parent.height() - height - margin)
        self.move(x, y)
        self.raise_()


WIDE_LAYOUT_MIN_WIDTH = 700


class MapWorkspace(QWidget):
    """Full-screen map canvas with one floating or docked overlay."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = MapState()
        self.row_layout = QHBoxLayout(self)
        self.row_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = MapCanvas(self.state, self)
        self.row_layout.addWidget(self.canvas, 1)
        self.overlay = CompactNavigationOverlay(self.state, self.canvas, self)
        self._update_layout()
        self.overlay.reposition()
        self.canvas.installEventFilter(self)

    def _update_layout(self) -> None:
        wide = self.width() >= WIDE_LAYOUT_MIN_WIDTH
        if wide != self.overlay._docked:
            if wide:
                self.overlay.set_docked(True)
                self.row_layout.addWidget(self.overlay)
            else:
                self.row_layout.removeWidget(self.overlay)
                self.overlay.set_docked(False)
            self.overlay.reposition()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_layout()
        self.overlay.reposition()

    def eventFilter(self, source, event) -> bool:
        if source is self.canvas and event.type() == QEvent.Type.Resize:
            self.overlay.reposition()
        return super().eventFilter(source, event)
