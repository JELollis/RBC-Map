"""Regression checks for automatic and manually selected compass routes."""

from typing import Any
import ast
from pathlib import Path
from types import SimpleNamespace
from bs4 import BeautifulSoup
from entry_point import main_path

ROOT = Path(__file__).resolve().parents[1]
MAIN = main_path()


class Label:
    """Record the most recent compass text without starting Qt."""

    def __init__(self):
        self.text = None

    # noinspection PyMissingOrEmptyDocstring,PyPep8Naming
    def setText(self, text):
        self.text = text


def load_methods():
    """Extract the route and page handlers for the compass scenarios."""
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    names = {
        "_select_compass_route",
        "_route_selection_key",
        "refresh_compass_state",
        "update_minimap",
        "get_compass_routes",
        "_route_start",
        "recenter_minimap",
        "process_html",
        "extract_coordinates_from_html",
    }
    cls = next(
        node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "RBCCommunityMap"
    )
    methods = [
        node
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    # noinspection PyUnresolvedReferences
    assert {node.name for node in methods} == names
    namespace: dict[str, Any] = {
        "logging": __import__("logging"),
        "BeautifulSoup": BeautifulSoup,
        "_CURRENT_CHARACTER": object(),
    }
    exec(
        compile(ast.Module(body=methods, type_ignores=[]), str(MAIN), "exec"), namespace
    )
    return namespace


# noinspection PyMissingOrEmptyDocstring
def automatic_route_recalculates_after_position_change():
    namespace = load_methods()
    refresh = namespace["refresh_compass_state"]
    routes = {
        "value": (
            (8, "4→", [(1, 1), (5, 5)]),
            (3, "Transit", [(1, 1), (2, 2), (8, 8)]),
        )
    }
    app = SimpleNamespace(
        destination=(8, 8),
        manual_route_selection=False,
        selected_route_label=None,
        selected_route_description=None,
        selected_route_path=None,
        ap_direction_label=Label(),
        get_compass_routes=lambda: routes["value"],
    )
    app._select_compass_route = namespace["_select_compass_route"].__get__(app)
    app._route_selection_key = namespace["_route_selection_key"].__get__(app)
    refresh(app)
    assert app.selected_route_label == "Transit Route"
    assert app.selected_route_path == routes["value"][1][2]

    routes["value"] = (
        (2, "→", [(4, 4), (8, 8)]),
        (9, "Transit", [(4, 4), (5, 5), (8, 8)]),
    )
    refresh(app)
    assert app.selected_route_label == "Direct Route"
    assert app.selected_route_path == routes["value"][0][2]
    assert app.ap_direction_label.text == "Compass: →"


# noinspection PyMissingOrEmptyDocstring
def manual_route_selection_remains_sticky():
    # noinspection DuplicatedCode
    namespace = load_methods()
    refresh = namespace["refresh_compass_state"]
    direct = (2, "→", [(4, 4), (8, 8)])
    transit = (9, "Transit", [(4, 4), (5, 5), (8, 8)])
    app = SimpleNamespace(
        destination=(8, 8),
        manual_route_selection=True,
        selected_route_label="Transit Route",
        selected_route_description=None,
        selected_route_path=None,
        ap_direction_label=Label(),
        get_compass_routes=lambda: (direct, transit),
        selected_character={"id": 1},
        _manual_route_key=(1, (8, 8)),
    )
    app._select_compass_route = namespace["_select_compass_route"].__get__(app)
    app._route_selection_key = namespace["_route_selection_key"].__get__(app)
    refresh(app)
    assert app.selected_route_label == "Transit Route"
    assert app.selected_route_path == transit[2]
    assert app.ap_direction_label.text == "Compass: Transit"


# noinspection PyMissingOrEmptyDocstring
def update_minimap_recalculates_compass_when_destination_set():
    namespace = load_methods()
    refreshes = []
    app = SimpleNamespace(
        is_updating_minimap=False,
        destination=(8, 8),
        refresh_compass_state=lambda: refreshes.append(True),
        draw_minimap=lambda: None,
        update_info_frame=lambda: None,
    )
    namespace["update_minimap"](app)
    assert refreshes == [True], "position updates must re-evaluate the compass route"
    assert app.is_updating_minimap is False

    refreshes.clear()
    app.destination = None
    namespace["update_minimap"](app)
    assert refreshes == [True], (
        "a missing destination must clear compass state before drawing"
    )


# noinspection PyMissingOrEmptyDocstring
def manual_route_selection_is_scoped_to_character_and_destination():
    # noinspection DuplicatedCode
    namespace = load_methods()
    refresh = namespace["refresh_compass_state"]
    direct = (2, "→", [(4, 4), (8, 8)])
    transit = (9, "Transit", [(4, 4), (5, 5), (8, 8)])

    # noinspection PyMissingOrEmptyDocstring
    def app_for(character_id, destination):
        app = SimpleNamespace(
            destination=destination,
            manual_route_selection=True,
            selected_route_label="Transit Route",
            selected_route_description=None,
            selected_route_path=None,
            ap_direction_label=Label(),
            get_compass_routes=lambda: (direct, transit),
            selected_character={"id": character_id},
            _manual_route_key=(1, (8, 8)),  # character 1 chose transit toward (8, 8)
        )
        app._select_compass_route = namespace["_select_compass_route"].__get__(app)
        app._route_selection_key = namespace["_route_selection_key"].__get__(app)
        refresh(app)
        return app

    same = app_for(1, (8, 8))
    assert same.selected_route_label == "Transit Route", (
        "the same character and destination keep the choice"
    )
    other_character = app_for(2, (8, 8))
    assert other_character.selected_route_label == "Direct Route", (
        "another character's target uses the shortest route"
    )
    assert other_character.manual_route_selection is False
    other_destination = app_for(1, (9, 9))
    assert other_destination.selected_route_label == "Direct Route", (
        "a different destination uses the shortest route"
    )


# noinspection PyMissingOrEmptyDocstring
def routes_start_from_the_character_not_the_viewport():
    namespace = load_methods()
    app = SimpleNamespace(
        zoom_level=3,
        column_start=0,
        row_start=0,
        refresh_compass_state=lambda: None,
        destination=(30, 21),
        update_minimap=lambda: None,
        find_nearest_transit=lambda x, y: [],
        calculate_ap_cost=lambda a, b: max(abs(a[0] - b[0]), abs(a[1] - b[1])),
    )
    for name in (
            "_route_start",
            "recenter_minimap",
            "extract_coordinates_from_html",
            "process_html",
    ):
        setattr(app, name, namespace[name].__get__(app))
    page = (
        '<span class="intersect">Aardvark and 1st</span><table><tr>'
        + ('<td class="cityblock"></td>' * 5)
        + "</tr></table>"
    )
    app.process_html(page, learn=False)
    before = namespace["get_compass_routes"](app)
    assert before[0][2][0] == (1, 1)
    for zoom in (5, 7):
        app.zoom_level = zoom
        app.process_html(page, learn=False)
        assert namespace["get_compass_routes"](app) == before, (
            "zoom must not change the route"
        )
    # The map controls move the viewport; the character stays where it is.
    app.column_start, app.row_start = 50, 60
    after = namespace["get_compass_routes"](app)
    assert after == before, "moving the minimap view must not change the route"

    # The info frame and the minimap's route lines measure from the same square.
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    cls = next(
        n
            for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap"
    )
    for name in ("update_info_frame", "draw_minimap"):
        source = ast.unparse(
            next(
                n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name
            )
        )
        assert (
                "self._route_start()" in source
                and "self.column_start + self.zoom_level // 2" not in source
        ), name

    # A hidden guild is stored at Cobalt + 1 and 28th + 1 in map coordinates.
    # The character standing there must have a zero-AP route at every zoom.
    guild_page = (ROOT / "tools/fixtures/hidden_guild.html").read_text(encoding="utf-8")
    app.destination = (111, 57)
    for zoom in (3, 5, 7):
        app.zoom_level = zoom
        app.process_html(guild_page, learn=False)
        direct = namespace["get_compass_routes"](app)[0]
        assert direct == (0, "0⦿", [(111, 57), (111, 57)]), direct

    # Before any page has placed the character, the viewport center is used.
    fresh = SimpleNamespace(column_start=5, row_start=6, zoom_level=3)
    assert namespace["_route_start"](fresh) == (6, 7)


if __name__ == "__main__":
    automatic_route_recalculates_after_position_change()
    manual_route_selection_remains_sticky()
    manual_route_selection_is_scoped_to_character_and_destination()
    routes_start_from_the_character_not_the_viewport()
    update_minimap_recalculates_compass_when_destination_set()
    print("all compass-route checks passed")
