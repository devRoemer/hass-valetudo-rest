"""Frontend files: the Valetudo iconset (valetudo:<name>, icons from Hypfer/hass-valetudo) and the tile card
features for multi-room selection (res/room-select.js)."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

BASE_PATH = Path(__file__).parent
FRONTEND_FILES = ("icons.js", "room-select.js")


async def async_setup_icons(hass: HomeAssistant) -> None:
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("icons_registered"):
        return
    data["icons_registered"] = True

    def _version() -> str:
        return json.loads((BASE_PATH / "manifest.json").read_text())["version"]

    version = await hass.async_add_executor_job(_version)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(f"/{DOMAIN}/{name}", str(BASE_PATH / "res" / name), cache_headers=False) for name in FRONTEND_FILES]
    )
    for name in FRONTEND_FILES:
        add_extra_js_url(hass, f"/{DOMAIN}/{name}?v={version}")
