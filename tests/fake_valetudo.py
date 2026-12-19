"""A fake Valetudo robot: HTTP API + SSE, enough of it for the integration's features.

Every PUT is recorded in ``robot.puts`` as (path, body) and applied to the fake state,
so tests can check both the request and the resulting HA state.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
from pathlib import Path
from typing import Any

from aiohttp import web

QUIRK_CARPET = "f8cb91ab-a47a-445f-b300-0aac0d4937c0"
QUIRK_CHARGING_LIMIT = "afa79ff9-2078-4d39-b960-c61c2baa42b1"
QUIRK_UNKNOWN = "00000000-0000-4000-8000-000000000001"
MAPS = json.loads((Path(__file__).parent / "fixtures" / "maps.json").read_text())

CAPABILITIES = [
    "BasicControlCapability",
    "LocateCapability",
    "FanSpeedControlCapability",
    "WaterUsageControlCapability",
    "OperationModeControlCapability",
    "MapSegmentationCapability",
    "ZoneCleaningCapability",
    "GoToLocationCapability",
    "ConsumableMonitoringCapability",
    "CurrentStatisticsCapability",
    "TotalStatisticsCapability",
    "WifiConfigurationCapability",
    "SpeakerVolumeControlCapability",
    "SpeakerTestCapability",
    "DoNotDisturbCapability",
    "CarpetModeControlCapability",
    "KeyLockCapability",
    "AutoEmptyDockManualTriggerCapability",
    "MopDockCleanManualTriggerCapability",
    "MopDockDryManualTriggerCapability",
    # answers with a mode, not {"enabled": bool}: must not become a switch
    "MopTwistControlCapability",
    "MappingPassCapability",
    "MapResetCapability",
    "PendingMapChangeHandlingCapability",
    "QuirksCapability",
    "PersistentMapControlCapability",
    "CarpetSensorModeControlCapability",
    "CleanRouteControlCapability",
    "MopDockMopWashTemperatureControlCapability",
]

# capability -> (field, properties key, supported values, current value)
MODES = {
    "CarpetSensorModeControlCapability": ("mode", "supportedModes", ["off", "avoid", "lift"], "avoid"),
    "CleanRouteControlCapability": ("route", "supportedRoutes", ["normal", "deep"], "normal"),
    "MopDockMopWashTemperatureControlCapability": ("temperature", "supportedTemperatures", ["cold", "warm", "hot"], "warm"),
}

UPDATER_IDLE = {"__class": "ValetudoUpdaterIdleState", "busy": False, "currentVersion": "2026.10.0"}



def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)

class FakeValetudo:
    def __init__(self) -> None:
        self.system_id = "FakeRobot123"
        self.capabilities = list(CAPABILITIES)
        self.robot = {
            "manufacturer": "Dreame",
            "modelName": "D10S Pro",
            "modelDetails": {"supportedAttachments": ["mop", "watertank"], "supportedDockComponents": []},
            "implementation": "DreameD10SProValetudoRobot",
        }
        self.version = "2026.10.0"
        self.attributes: list[dict[str, Any]] = [
            {"__class": "StatusStateAttribute", "value": "docked", "flag": "none", "metaData": {}},
            {"__class": "BatteryStateAttribute", "level": 87, "flag": "charging", "metaData": {}},
            {"__class": "PresetSelectionStateAttribute", "type": "fan_speed", "value": "high", "metaData": {}},
            {"__class": "PresetSelectionStateAttribute", "type": "water_grade", "value": "low", "metaData": {}},
            {"__class": "PresetSelectionStateAttribute", "type": "operation_mode", "value": "vacuum", "metaData": {}},
            {"__class": "AttachmentStateAttribute", "type": "mop", "attached": False, "metaData": {}},
            {"__class": "AttachmentStateAttribute", "type": "watertank", "attached": True, "metaData": {}},
        ]
        self.map = copy.deepcopy(MAPS["in_kitchen"])
        self.consumables = [
            {"__class": "ValetudoConsumable", "type": "brush", "subType": "main", "remaining": {"value": 600, "unit": "minutes"}},
            {"__class": "ValetudoConsumable", "type": "filter", "subType": "none", "remaining": {"value": 80, "unit": "percent"}},
        ]
        self.current_stats = [{"type": "time", "value": 1500}, {"type": "area", "value": 260000}]
        self.total_stats = [{"type": "time", "value": 7200}, {"type": "area", "value": 570000}, {"type": "count", "value": 4}]
        self.wifi = {"state": "connected", "details": {"ssid": "TestNet", "signal": -58, "bssid": "aa:bb", "ips": ["10.0.0.5"], "frequency": "2.4ghz"}}
        # segment "2" has no name in the segmentation capability -> falls back to the map name
        self.segments = [{"id": "1", "name": "Küche"}, {"id": "2"}]
        self.fan_presets = ["low", "medium", "high", "max"]
        self.water_presets = ["low", "medium", "high"]
        self.mode_presets = ["vacuum", "mop", "vacuum_and_mop"]
        self.toggles = {"CarpetModeControlCapability": True, "KeyLockCapability": False, "PersistentMapControlCapability": True}
        self.modes = {cap: value for cap, (_f, _p, _o, value) in MODES.items()}
        self.quirks = [
            {"id": QUIRK_CARPET, "options": ["low", "medium", "high"], "title": "Carpet Mode Sensitivity",
             "description": "Tunes carpet detection.", "value": "medium"},
            # options that are no valid translation keys: mapped to "100", "90", ... and back
            {"id": QUIRK_CHARGING_LIMIT, "options": ["100%", "95%", "90%", "85%", "80%"], "title": "Charging Limit",
             "description": "Stop charging at this level.", "value": "90%"},
            # added by a newer Valetudo: no translation, the robot's English text
            {"id": QUIRK_UNKNOWN, "options": ["Alpha", "Beta"], "title": "Future Quirk",
             "description": "Something new.", "value": "Beta"},
        ]
        self.pending_map_change = False
        # times in UTC like Valetudo stores them; dow 0 = Sunday
        self.timers: dict[str, dict[str, Any]] = {
            "t1": {"id": "t1", "enabled": True, "label": "Morning", "dow": [1, 2, 3, 4, 5], "hour": 6, "minute": 30,
                   "action": {"type": "full_cleanup", "params": {}},
                   "pre_actions": [{"type": "fan_speed_control", "params": {"value": "max"}}]},
            "t2": {"id": "t2", "enabled": False, "dow": [0], "hour": 23, "minute": 15,
                   "action": {"type": "segment_cleanup", "params": {"segment_ids": ["1"], "iterations": 1, "custom_order": False}},
                   "pre_actions": []},
        }
        self.mop_twist = {"mode": "low"}
        self.volume = 70
        self.dnd = {"__class": "ValetudoDNDConfiguration", "enabled": True, "start": {"hour": 22, "minute": 0}, "end": {"hour": 7, "minute": 30}}
        self.events: list[dict[str, Any]] = [
            {"__class": "DustBinFullValetudoEvent", "id": "e1", "timestamp": "2026-12-18T08:00:00Z", "processed": False},
            {"__class": "ErrorStateValetudoEvent", "id": "e0", "timestamp": "2026-12-17T08:00:00Z", "processed": True},
        ]
        self.updater: dict[str, Any] = dict(UPDATER_IDLE)
        # scripted updater answers: list of states returned by the next GETs (then the last one sticks)
        self.updater_script: list[dict[str, Any]] = []
        self.segmentation_props = {"iterationCount": {"min": 1, "max": 3}, "customOrderSupport": True}
        self.auth: tuple[str, str] | None = None
        self.offline = False
        self.fail_paths: set[str] = set()
        self.puts: list[tuple[str, Any]] = []
        self.gets: list[str] = []
        self._sse_queues: dict[str, list[asyncio.Queue]] = {"attributes": [], "map": []}
        self.sse_connects: dict[str, int] = {"attributes": 0, "map": 0}
        # Valetudo writes ": sse-keep-alive" every 5 s; None = a dead stream that stays silent
        self.keepalive: float | None = 5.0
        self.github_release = {"tag_name": "2026.12.0", "body": "## Changes\n* new things"}

    # ------------------------------------------------------------ helpers
    def set_status(self, value: str, **extra: Any) -> None:
        for a in self.attributes:
            if a["__class"] == "StatusStateAttribute":
                a.update({"value": value, **extra})

    def set_preset(self, type_: str, value: str) -> None:
        for a in self.attributes:
            if a["__class"] == "PresetSelectionStateAttribute" and a["type"] == type_:
                a["value"] = value

    def set_attachment(self, type_: str, attached: bool) -> None:
        for a in self.attributes:
            if a["__class"] == "AttachmentStateAttribute" and a["type"] == type_:
                a["attached"] = attached

    async def push(self, kind: str, payload: Any = None) -> None:
        if payload is None:
            payload = self.attributes if kind == "attributes" else self.current_map()
        event = "StateAttributesUpdated" if kind == "attributes" else "MapUpdated"
        for q in self._sse_queues[kind]:
            await q.put((event, payload))

    def current_map(self) -> Any:
        """The map with its rooms matching `segments`, as on a real robot (Valetudo derives that list from the map)."""
        if not isinstance(self.map, dict):
            return self.map
        m = copy.deepcopy(self.map)
        wanted = {str(seg["id"]): seg.get("name") for seg in self.segments}
        layers = []
        for layer in m.get("layers") or []:
            if layer.get("type") == "segment":
                sid = str((layer.get("metaData") or {}).get("segmentId"))
                if sid not in wanted:
                    continue
                layer["metaData"]["name"] = wanted.pop(sid)
            layers.append(layer)
        for sid, name in wanted.items():  # rooms without pixels in the fixture: a one-pixel layer
            layers.append({"type": "segment", "pixels": [0, 0], "metaData": {"segmentId": sid, "name": name}})
        m["layers"] = layers
        return m

    def sse_clients(self, kind: str) -> int:
        return len(self._sse_queues[kind])

    def puts_to(self, suffix: str) -> list[Any]:
        return [body for path, body in self.puts if path.endswith(suffix)]

    # ------------------------------------------------------------- server
    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_route("GET", "/api/v2/robot/state/attributes/sse", self._sse("attributes"))
        app.router.add_route("GET", "/api/v2/robot/state/map/sse", self._sse("map"))
        app.router.add_route("GET", "/gh/latest", self._github)
        app.router.add_route("*", "/api/v2/{tail:.*}", self._handle)
        return app

    def _check_auth(self, request: web.Request) -> web.Response | None:
        if self.offline:
            raise web.HTTPServiceUnavailable()
        if self.auth is None:
            return None
        header = request.headers.get("Authorization", "")
        expected = "Basic " + base64.b64encode(f"{self.auth[0]}:{self.auth[1]}".encode()).decode()
        if header != expected:
            return web.Response(status=401, text="Unauthorized")
        return None

    async def _github(self, request: web.Request) -> web.Response:
        return web.json_response(self.github_release)

    def _sse(self, kind: str):
        async def handler(request: web.Request) -> web.StreamResponse:
            if (denied := self._check_auth(request)) is not None:
                return denied
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            queue: asyncio.Queue = asyncio.Queue()
            self._sse_queues[kind].append(queue)
            self.sse_connects[kind] += 1
            try:
                await resp.write(b": connected\n\n")
                while True:
                    try:
                        event, payload = await asyncio.wait_for(queue.get(), self.keepalive)
                    except TimeoutError:
                        await resp.write(b": sse-keep-alive\n")
                        continue
                    if event is None:
                        break
                    await resp.write(f"event: {event}\ndata: {json.dumps(payload)}\n\n".encode())
            finally:
                self._sse_queues[kind].remove(queue)
            return resp

        return handler

    async def drop_sse(self) -> None:
        for queues in self._sse_queues.values():
            for q in list(queues):
                await q.put((None, None))

    async def _handle(self, request: web.Request) -> web.Response:
        if (denied := self._check_auth(request)) is not None:
            return denied
        path = request.match_info["tail"]
        if path in self.fail_paths:
            return web.Response(status=500, text="boom")
        if request.method == "GET":
            self.gets.append(path)
            value = self._get(path)
            if value is _MISSING:
                return web.Response(status=404, text="not found")
            return web.json_response(value)
        if request.method == "PUT":
            body = await request.json() if request.can_read_body else None
            self.puts.append((path, body))
            error = self._put(path, body)
            if error:
                return web.Response(status=400, text=error)
            return web.Response(status=200, text="")
        return web.Response(status=405)

    def _get(self, path: str) -> Any:
        cap = "robot/capabilities/"
        simple = {
            "robot": self.robot,
            "robot/capabilities": self.capabilities,
            "robot/properties": {"firmwareVersion": "1413"},
            "valetudo": {"systemId": self.system_id, "embedded": True},
            "valetudo/version": {"release": self.version, "commit": "abc"},
            "robot/state/attributes": self.attributes,
            "robot/state/map": self.current_map(),
            "events": self.events,
            cap + "ConsumableMonitoringCapability": self.consumables,
            cap + "CurrentStatisticsCapability": self.current_stats,
            cap + "TotalStatisticsCapability": self.total_stats,
            cap + "WifiConfigurationCapability": self.wifi,
            cap + "MapSegmentationCapability": self.segments,
            cap + "MapSegmentationCapability/properties": self.segmentation_props,
            cap + "FanSpeedControlCapability/presets": self.fan_presets,
            cap + "WaterUsageControlCapability/presets": self.water_presets,
            cap + "OperationModeControlCapability/presets": self.mode_presets,
            cap + "SpeakerVolumeControlCapability": {"volume": self.volume},
            cap + "DoNotDisturbCapability": self.dnd,
            cap + "MopTwistControlCapability": self.mop_twist,
        }
        if path == "updater/state":
            if self.updater_script:
                self.updater = self.updater_script.pop(0)
            return self.updater
        if path in simple:
            return simple[path]
        if path.startswith(cap) and path[len(cap):].removesuffix("/properties") in MODES:
            name = path[len(cap):]
            field, props_key, options, _ = MODES[name.removesuffix("/properties")]
            return {props_key: options} if name.endswith("/properties") else {field: self.modes[name]}
        if path == cap + "QuirksCapability":
            return self.quirks
        if path == cap + "PendingMapChangeHandlingCapability":
            return {"pending": self.pending_map_change}
        if path == "timers":
            return self.timers
        if path.startswith(cap) and path[len(cap):] in self.toggles:
            return {"enabled": self.toggles[path[len(cap):]]}
        return _MISSING

    def _put(self, path: str, body: Any) -> str | None:
        cap = "robot/capabilities/"
        name = path[len(cap):] if path.startswith(cap) else path
        body = body or {}
        if name == "BasicControlCapability":
            self.set_status({"start": "cleaning", "stop": "idle", "pause": "paused", "home": "returning"}[body["action"]])
        elif name == "FanSpeedControlCapability/preset":
            self.set_preset("fan_speed", body["name"])
        elif name == "WaterUsageControlCapability/preset":
            self.set_preset("water_grade", body["name"])
        elif name == "OperationModeControlCapability/preset":
            self.set_preset("operation_mode", body["name"])
        elif name in self.toggles:
            self.toggles[name] = body["action"] == "enable"
        elif name == "SpeakerVolumeControlCapability":
            self.volume = body["value"]
        elif name == "DoNotDisturbCapability":
            if set(body) != {"enabled", "start", "end"}:
                return "DND needs enabled, start and end"
            self.dnd = {**self.dnd, **body}
        elif name == "MapSegmentationCapability":
            if not body.get("segment_ids"):
                return "segment_ids missing"
            self.set_status("cleaning", flag="segment")
        elif name.startswith("ConsumableMonitoringCapability/"):
            pass
        elif name in MODES:
            field, _p, options, _ = MODES[name]
            if set(body) != {field} or body[field] not in options:
                return f"invalid {field}"
            self.modes[name] = body[field]
        elif name == "QuirksCapability":
            quirk = next((q for q in self.quirks if q["id"] == body.get("id")), None)
            if quirk is None or body.get("value") not in quirk["options"]:
                return "invalid quirk"
            quirk["value"] = body["value"]
        elif name == "GoToLocationCapability":
            # ValetudoGoToLocation: both coordinates must be JSON numbers
            point = body.get("coordinates") or {}
            if body.get("action") != "goto" or not all(_is_number(point.get(k)) for k in ("x", "y")):
                return "Invalid coordinates"
            self.set_status("moving")
        elif name == "ZoneCleaningCapability":
            # ValetudoZone: every corner pA..pD needs numeric x and y
            zones = body.get("zones")
            if body.get("action") != "clean" or not zones or not all(
                all(_is_number(((z.get("points") or {}).get(p) or {}).get(k)) for p in ("pA", "pB", "pC", "pD") for k in ("x", "y"))
                for z in zones
            ):
                return "Invalid zone"
            self.set_status("cleaning", flag="zone")
        elif name == "PendingMapChangeHandlingCapability":
            if body.get("action") not in ("accept", "reject"):
                return "Invalid action"
            self.pending_map_change = False
        elif path.startswith("timers/"):
            timer_id = path.split("/")[1]
            if timer_id not in self.timers:
                return "timer not found"
            if not (isinstance(body.get("dow"), list) and isinstance(body.get("hour"), int)
                    and isinstance(body.get("minute"), int) and isinstance((body.get("action") or {}).get("type"), str)):
                return "invalid timer"
            self.timers[timer_id] = {**body, "id": timer_id, "enabled": body.get("enabled") is True}
        elif path.startswith("events/") and path.endswith("/interact"):
            event = next((e for e in self.events if e["id"] == path.split("/")[1]), None)
            if event is None or not body.get("interaction"):
                return "event not found"
            event["processed"] = True
        elif path == "updater":
            return self._updater_action(body.get("action"))
        elif name not in self.capabilities and not name.split("/")[0] in self.capabilities:
            return f"unknown capability {name}"
        return None

    def _updater_action(self, action: str) -> str | None:
        cls = self.updater.get("__class")
        if action == "check" and cls in ("ValetudoUpdaterIdleState", "ValetudoUpdaterErrorState", "ValetudoUpdaterNoUpdateRequiredState"):
            if not self.updater_script:
                # the real updater stays "idle" for a moment before the check result appears
                self.updater_script = [
                    dict(UPDATER_IDLE),
                    {"__class": "ValetudoUpdaterApprovalPendingState", "busy": False, "version": "2026.12.0"},
                ]
            return None
        if action == "download" and cls == "ValetudoUpdaterApprovalPendingState":
            self.updater_script = [
                {"__class": "ValetudoUpdaterDownloadingState", "busy": True, "metaData": {"progress": 50}},
                {"__class": "ValetudoUpdaterApplyPendingState", "busy": False, "version": "2026.12.0"},
            ]
            return None
        if action == "apply" and cls == "ValetudoUpdaterApplyPendingState":
            return None
        return f"action {action} not allowed in {cls}"


_MISSING = object()
