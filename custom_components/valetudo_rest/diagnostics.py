"""Diagnostics download."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

TO_REDACT = {CONF_HOST, CONF_PASSWORD, CONF_USERNAME, "bssid", "ssid", "ips", "mac", "macAddress", "host"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict[str, Any]:
    c = entry.runtime_data
    data = asdict(c.data) if c.data else {}
    if data.get("map"):
        m = data["map"]
        data["map"] = {
            "metaData": m.get("metaData"),
            "size": m.get("size"),
            "pixelSize": m.get("pixelSize"),
            "layers": [{"type": l.get("type"), "metaData": l.get("metaData")} for l in m.get("layers") or []],
            "entities": [{"__class": e.get("__class"), "type": e.get("type")} for e in m.get("entities") or []],
        }
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "robot": c.robot,
        "system_id": c.system_id,
        "version": c.version,
        "firmware": c.firmware,
        "capabilities": sorted(c.capabilities),
        "presets": {"fan": c.fan_presets, "water": c.water_presets, "mode": c.mode_presets},
        "sse_connected": c.sse_connected,
        "data": async_redact_data(data, TO_REDACT),
    }
