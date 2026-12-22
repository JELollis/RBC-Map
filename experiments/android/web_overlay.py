"""Inject the map/navigation overlay into the game web page (JS/CSS injection).

On Android the browser is a native ``QWebView`` window, so Qt widgets cannot
draw over the page.  The overlay is instead injected into the page as a
``<style>`` element plus an DOM element, built from ``MapState`` (the same map
render, nearest-location info and compass routes as the desktop minimap).

- The map image is ``MapState.render_map()`` encoded as a PNG data URL.
- Zoom buttons in the overlay change the browser page zoom setting (the same
  ``window.__rbcSetBrowserZoom`` function used by
  ``AndroidBrowserBackend.set_zoom_factor``).  They never change the 3x3 map.
- On a phone the overlay is a compact floating panel that starts minimized.
  On a large screen (``>= WIDE_LAYOUT_MIN_WIDTH`` CSS pixels) it switches to
  the wide, PC-style side panel layout with a larger map.
- Overlay actions (recenter, destination, routes, zoom) are queued in
  ``window.__rbcOverlayActions``; ``WebOverlayInjector.poll_actions()`` reads
  them and applies them to ``MapState``.  No QWebChannel is needed.
"""

from __future__ import annotations

import json
from html import escape

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QTimer
from PySide6.QtGui import QPixmap

from browser_backend import BROWSER_ZOOM_JS

OVERLAY_ID = "rbc-map-overlay"
OVERLAY_STYLE_ID = "rbc-map-overlay-style"
WIDE_LAYOUT_MIN_WIDTH = 700
OVERLAY_MAP_SIZE = 300

OVERLAY_CSS = """
#rbc-map-overlay {
  position: fixed !important;
  right: 10px;
  bottom: 10px;
  z-index: 2147483000;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: min(300px, calc(100vw - 20px));
  max-height: calc(100vh - 20px);
  overflow: auto;
  padding: 6px 8px 8px 8px;
  color: #ffffff;
  background: rgba(18, 23, 30, 0.94);
  border: 1px solid #526070;
  border-radius: 10px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.5);
  font-family: sans-serif;
  font-size: 12px;
  line-height: 1.35;
  text-align: left;
  white-space: normal;
}
#rbc-map-overlay.wide {
  left: 10px;
  right: auto;
  top: 10px;
  bottom: 10px;
  width: min(340px, 38vw);
  max-height: none;
  font-size: 13px;
  overflow: auto;
}
#rbc-map-overlay .rbc-overlay-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
#rbc-map-overlay .rbc-overlay-title {
  font-weight: bold;
  font-size: 13px;
}
#rbc-map-overlay .rbc-overlay-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 4px;
}
#rbc-map-overlay.collapsed .rbc-overlay-body {
  display: none;
}
#rbc-map-overlay .rbc-overlay-map {
  display: block;
  width: 100%;
  max-width: 200px;
  height: auto;
  margin: 4px auto;
  border: 1px solid #526070;
  background: #000000;
}
#rbc-map-overlay.wide .rbc-overlay-map {
  max-width: 300px;
}
#rbc-map-overlay .rbc-overlay-text {
  white-space: pre-line;
  overflow-wrap: anywhere;
}
#rbc-map-overlay .rbc-overlay-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
#rbc-map-overlay button {
  box-sizing: border-box;
  margin: 0;
  padding: 5px 8px;
  color: #ffffff;
  background: #344154;
  border: 1px solid #6f8199;
  border-radius: 5px;
  font: inherit;
  cursor: pointer;
  text-transform: none;
}
#rbc-map-overlay button:disabled {
  opacity: 0.5;
  cursor: default;
}
#rbc-map-overlay button:active {
  background: #52657d;
}
#rbc-map-overlay select {
  flex: 1 1 110px;
  min-width: 0;
  box-sizing: border-box;
  margin: 0;
  padding: 4px;
  color: #ffffff;
  background: #263140;
  border: 1px solid #6f8199;
  border-radius: 5px;
  font: inherit;
}
#rbc-map-overlay .rbc-overlay-zoom {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
}
"""


def pixmap_data_url(pixmap: QPixmap) -> str:
    """Encode a pixmap as a PNG data URL for an ``<img>`` element."""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    try:
        pixmap.save(buffer, "PNG")
    finally:
        buffer.close()
    return "data:image/png;base64," + bytes(data.toBase64()).decode("ascii")


def overlay_state_payload(state) -> dict:
    """Return the overlay text and destination options for *state*."""
    return {
        "location": "Location: "
        + state.get_intersection_name(state.character_square),
        "compass": state.compass_text,
        "destination": state.info.get("destination", ""),
        "transit_destination": state.info.get("transit_destination", ""),
        "bank": state.info.get("bank", ""),
        "transit": state.info.get("transit", ""),
        "tavern": state.info.get("tavern", ""),
        "direct_disabled": state.destination is None,
        "transit_disabled": state.destination is None,
        "options": [label for label, _coords in state.destination_options()],
    }


def build_overlay_html(state, map_data_url: str) -> str:
    """Build the overlay DOM markup.  Text is HTML-escaped."""
    payload = overlay_state_payload(state)
    options = "".join(
        f'<option value="{index}">{escape(label)}</option>'
        for index, label in enumerate(payload["options"])
    )
    direct_disabled = " disabled" if payload["direct_disabled"] else ""
    transit_disabled = " disabled" if payload["transit_disabled"] else ""
    return (
        f'<div id="{OVERLAY_ID}" class="rbc-overlay">'
        '<div class="rbc-overlay-header">'
        '<span class="rbc-overlay-title">RBC Map</span>'
        '<button type="button" id="rbc-overlay-toggle">Expand</button>'
        "</div>"
        '<div class="rbc-overlay-body" id="rbc-overlay-body">'
        f'<img class="rbc-overlay-map" id="rbc-overlay-map" alt="minimap"'
        f' src="{escape(map_data_url)}">'
        f'<div class="rbc-overlay-text" id="rbc-overlay-location">'
        f'{escape(payload["location"])}</div>'
        f'<div class="rbc-overlay-text" id="rbc-overlay-compass">'
        f'{escape(payload["compass"])}</div>'
        '<div class="rbc-overlay-row">'
        f'<button type="button" id="rbc-overlay-direct" data-action="direct"'
        f"{direct_disabled}>Direct</button>"
        f'<button type="button" id="rbc-overlay-transit" data-action="transit"'
        f"{transit_disabled}>Transit</button>"
        "</div>"
        f'<div class="rbc-overlay-text" id="rbc-overlay-destination">'
        f'{escape(payload["destination"])}</div>'
        f'<div class="rbc-overlay-text" id="rbc-overlay-transit-destination">'
        f'{escape(payload["transit_destination"])}</div>'
        '<div class="rbc-overlay-row">'
        f'<select id="rbc-overlay-destination-select">{options}</select>'
        '<button type="button" id="rbc-overlay-set"'
        ' data-action="set_destination">Set</button>'
        '<button type="button" id="rbc-overlay-clear"'
        ' data-action="clear_destination">Clear</button>'
        "</div>"
        '<div class="rbc-overlay-row">'
        '<button type="button" id="rbc-overlay-recenter"'
        ' data-action="recenter">Recenter</button>'
        '<span class="rbc-overlay-zoom">'
        '<button type="button" id="rbc-overlay-zoom-out"'
        ' aria-label="Zoom out">-</button>'
        '<span id="rbc-overlay-zoom-label">100%</span>'
        '<button type="button" id="rbc-overlay-zoom-in"'
        ' aria-label="Zoom in">+</button>'
        "</span>"
        "</div>"
        f'<div class="rbc-overlay-text" id="rbc-overlay-bank">'
        f'{escape(payload["bank"])}</div>'
        f'<div class="rbc-overlay-text" id="rbc-overlay-transit-info">'
        f'{escape(payload["transit"])}</div>'
        f'<div class="rbc-overlay-text" id="rbc-overlay-tavern">'
        f'{escape(payload["tavern"])}</div>'
        "</div>"
        "</div>"
    )


def build_inject_script(
    state, map_data_url: str, zoom_factor: float = 1.0
) -> str:
    """Return JavaScript that injects the overlay style and DOM element.

    Values are JSON-encoded, so map names or CSS cannot break out of the
    injected script.  Safe to call again; the old overlay is replaced.
    """
    css = json.dumps(OVERLAY_CSS)
    html = json.dumps(build_overlay_html(state, map_data_url))
    zoom = json.dumps(float(zoom_factor))
    wide = json.dumps(WIDE_LAYOUT_MIN_WIDTH)
    return f"""(function(){{
{BROWSER_ZOOM_JS}
var style=document.getElementById({json.dumps(OVERLAY_STYLE_ID)});
if(!style){{style=document.createElement('style');style.id={json.dumps(OVERLAY_STYLE_ID)};style.type='text/css';(document.head||document.documentElement).appendChild(style);}}
style.textContent={css};
var old=document.getElementById({json.dumps(OVERLAY_ID)});
if(old&&old.parentNode){{old.parentNode.removeChild(old);}}
if(typeof window.__rbcOverlayResizeHandler==='function'){{window.removeEventListener('resize',window.__rbcOverlayResizeHandler);}}
var holder=document.createElement('div');
holder.innerHTML={html};
var root=holder.firstElementChild;
if(!root){{return false;}}
(document.body||document.documentElement).appendChild(root);
window.__rbcOverlayActions=window.__rbcOverlayActions||[];
window.__rbcOverlayLayout=function(){{
  var el=document.getElementById({json.dumps(OVERLAY_ID)});
  if(!el){{return null;}}
  var isWide=window.innerWidth>={wide};
  if(typeof window.__rbcOverlayCollapsed==='undefined'){{window.__rbcOverlayCollapsed=!isWide;}}
  el.classList.toggle('wide',isWide);
  el.classList.toggle('collapsed',!!window.__rbcOverlayCollapsed);
  var toggle=document.getElementById('rbc-overlay-toggle');
  if(toggle){{toggle.textContent=window.__rbcOverlayCollapsed?'Expand':'Minimize';}}
  return isWide;
}};
window.__rbcOverlayResizeHandler=window.__rbcOverlayLayout;
window.addEventListener('resize',window.__rbcOverlayResizeHandler);
window.__rbcOverlayLayout();
root.addEventListener('click',function(ev){{
  var btn=ev.target&&ev.target.closest?ev.target.closest('button'):null;
  if(!btn||!root.contains(btn)){{return;}}
  if(btn.id==='rbc-overlay-toggle'){{
    var el=document.getElementById({json.dumps(OVERLAY_ID)});
    window.__rbcOverlayCollapsed=!(el&&el.classList.contains('collapsed'));
    window.__rbcOverlayLayout();
    return;
  }}
  if(btn.id==='rbc-overlay-zoom-in'||btn.id==='rbc-overlay-zoom-out'){{
    var dz=btn.id==='rbc-overlay-zoom-in'?0.1:-0.1;
    var current=Number(window.__rbcBrowserZoomFactor)||1;
    var f=window.__rbcSetBrowserZoom(current+dz);
    window.__rbcOverlayActions.push({{action:'zoom',factor:f}});
    return;
  }}
  var action=btn.getAttribute('data-action');
  if(!action){{return;}}
  var payload={{action:action}};
  if(action==='set_destination'){{
    var sel=document.getElementById('rbc-overlay-destination-select');
    payload.index=sel?sel.selectedIndex:-1;
  }}
  window.__rbcOverlayActions.push(payload);
}});
window.__rbcSetBrowserZoom({zoom});
return true;}})()"""


def build_update_script(state, map_data_url: str) -> str:
    """Return JavaScript that updates an already injected overlay in place."""
    payload = overlay_state_payload(state)
    return f"""(function(){{
var root=document.getElementById({json.dumps(OVERLAY_ID)});
if(!root){{return false;}}
var img=document.getElementById('rbc-overlay-map');
if(img){{img.src={json.dumps(map_data_url)};}}
var texts={json.dumps({k: payload[k] for k in (
    "location", "compass", "destination", "transit_destination",
    "bank", "transit", "tavern",
)})};
var ids={{location:'rbc-overlay-location',compass:'rbc-overlay-compass',destination:'rbc-overlay-destination',transit_destination:'rbc-overlay-transit-destination',bank:'rbc-overlay-bank',transit:'rbc-overlay-transit-info',tavern:'rbc-overlay-tavern'}};
for(var key in ids){{
  var el=document.getElementById(ids[key]);
  if(el&&typeof texts[key]==='string'){{el.textContent=texts[key];}}
}}
var select=document.getElementById('rbc-overlay-destination-select');
if(select){{
  var labels={json.dumps(payload["options"])};
  var selected=select.selectedIndex;
  while(select.firstChild){{select.removeChild(select.firstChild);}}
  for(var i=0;i<labels.length;i++){{
    var opt=document.createElement('option');
    opt.value=String(i);
    opt.textContent=labels[i];
    select.appendChild(opt);
  }}
  if(selected>=0&&selected<labels.length){{select.selectedIndex=selected;}}
}}
var direct=document.getElementById('rbc-overlay-direct');
if(direct){{direct.disabled={json.dumps(bool(payload["direct_disabled"]))};}}
var transit=document.getElementById('rbc-overlay-transit');
if(transit){{transit.disabled={json.dumps(bool(payload["transit_disabled"]))};}}
return true;}})()"""


class WebOverlayInjector(QObject):
    """Inject and update the web overlay for one browser backend and map state."""

    def __init__(self, backend, state, parent: QObject | None = None):
        super().__init__(parent)
        self.backend = backend
        self.state = state
        self.injected = False
        backend.load_finished.connect(self._on_load_finished)
        state.add_listener(self.update)

    def _on_load_finished(self, ok: bool) -> None:
        self.injected = False
        if ok:
            # Let the page finish layout before injecting the overlay.
            QTimer.singleShot(150, self.inject)

    def _map_data_url(self) -> str:
        return pixmap_data_url(self.state.render_map(OVERLAY_MAP_SIZE))

    def inject(self) -> None:
        """Inject (or re-inject) the overlay into the current page."""
        script = build_inject_script(
            self.state, self._map_data_url(), self.backend.zoom_factor()
        )
        self.backend.run_javascript(script, self._on_injected)

    def _on_injected(self, value: object) -> None:
        self.injected = bool(value)

    def update(self) -> None:
        """Push new map and info to an injected overlay."""
        if not self.injected:
            return
        self.backend.run_javascript(
            build_update_script(self.state, self._map_data_url())
        )

    def poll_actions(self, callback=None) -> None:
        """Read queued overlay actions and apply them to the map state."""
        script = (
            "(function(){var q=window.__rbcOverlayActions||[];"
            "window.__rbcOverlayActions=[];return JSON.stringify(q);})()"
        )
        self.backend.run_javascript(
            script, lambda value: self._dispatch(value, callback)
        )

    def _dispatch(self, value: object, callback=None) -> None:
        try:
            parsed = json.loads(value) if value else []
        except (TypeError, ValueError):
            parsed = []
        actions: list[dict] = []
        for item in parsed if isinstance(parsed, list) else []:
            if not isinstance(item, dict):
                continue
            actions.append(item)
            self._apply_action(item)
        if callback is not None:
            callback(actions)

    def _apply_action(self, item: dict) -> None:
        action = item.get("action")
        if action == "recenter":
            self.state.recenter_minimap()
        elif action == "clear_destination":
            self.state.clear_destination()
        elif action == "set_destination":
            index = item.get("index", -1)
            options = self.state.destination_options()
            if (
                isinstance(index, int)
                and 0 <= index < len(options)
            ):
                self.state.set_destination(options[index][1])
        elif action in ("direct", "transit"):
            if self.state.destination is None:
                return
            direct_route, transit_route = self.state.get_compass_routes()
            if action == "direct":
                self.state.set_compass_display_from_overlay(
                    "Direct Route", direct_route
                )
            else:
                self.state.set_compass_display_from_overlay(
                    "Transit Route", transit_route
                )
        elif action == "zoom":
            factor = item.get("factor")
            if isinstance(factor, (int, float)) and not isinstance(
                factor, bool
            ):
                self.backend.set_zoom_factor(float(factor))
