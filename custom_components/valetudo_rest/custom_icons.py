"""Register the Valetudo iconset (valetudo:<name>) in the frontend. Icons from Hypfer/hass-valetudo."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

BASE_PATH = Path(__file__).parent
URL = f"/{DOMAIN}/icons.js"


async def async_setup_icons(hass: HomeAssistant) -> None:
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("icons_registered"):
        return
    data["icons_registered"] = True

    def _version() -> str:
        return json.loads((BASE_PATH / "manifest.json").read_text())["version"]

    version = await hass.async_add_executor_job(_version)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(URL, str(BASE_PATH / "res" / "icons.js"), cache_headers=False)]
    )
    add_extra_js_url(hass, f"{URL}?v={version}")
