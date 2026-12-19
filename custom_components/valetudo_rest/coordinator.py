"""Data coordinator: polling for slow-changing data, SSE push for state attributes and map."""

from __future__ import annotations

import asyncio
import copy
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo, format_mac
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ValetudoAuthError, ValetudoClient, ValetudoError
from .const import (
    CAP_CONSUMABLES,
    CAP_CURRENT_STATS,
    CAP_DND,
    CAP_FAN_SPEED,
    CAP_OPERATION_MODE,
    CAP_PENDING_MAP_CHANGE,
    CAP_QUIRKS,
    CAP_SEGMENTATION,
    CAP_SPEAKER_VOLUME,
    CAP_TOTAL_STATS,
    CAP_WATER_USAGE,
    CAP_WIFI,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    FALLBACK_STATE_INTERVAL,
    MANUFACTURER,
    MODE_CAPABILITIES,
    SLOW_POLL_EVERY,
    SSE_READ_TIMEOUT,
    TOGGLE_CAPABILITIES,
)
from .map_utils import approximate_segment, unpack_pixels

_LOGGER = logging.getLogger(__name__)
_MAC_RE = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")


@dataclass
class ValetudoData:
    attributes: list[dict[str, Any]] = field(default_factory=list)
    map: dict[str, Any] | None = None
    consumables: list[dict[str, Any]] = field(default_factory=list)
    current_stats: dict[str, Any] = field(default_factory=dict)
    total_stats: dict[str, Any] = field(default_factory=dict)
    wifi: dict[str, Any] | None = None
    segments: dict[str, str] = field(default_factory=dict)
    toggles: dict[str, bool] = field(default_factory=dict)
    volume: int | None = None
    dnd: dict[str, Any] | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    updater: dict[str, Any] | None = None
    estimated_segment: dict[str, Any] | None = None
    modes: dict[str, str] = field(default_factory=dict)
    quirks: list[dict[str, Any]] = field(default_factory=list)
    pending_map_change: bool | None = None
    timers: dict[str, dict[str, Any]] = field(default_factory=dict)

    def attribute(self, cls: str, type_: str | None = None) -> dict[str, Any] | None:
        for attr in self.attributes:
            if attr.get("__class") == cls and (type_ is None or attr.get("type") == type_):
                return attr
        return None

    def attributes_of(self, cls: str) -> list[dict[str, Any]]:
        return [a for a in self.attributes if a.get("__class") == cls]

    @property
    def status(self) -> dict[str, Any] | None:
        return self.attribute("StatusStateAttribute")

    @property
    def status_value(self) -> str | None:
        status = self.status
        return status.get("value") if status else None


class ValetudoCoordinator(DataUpdateCoordinator[ValetudoData]):
    """One coordinator per robot."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: ValetudoClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.base_url}",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.client = client
        self.robot: dict[str, Any] = {}
        self.capabilities: set[str] = set()
        self.system_id: str = ""
        self.version: str | None = None
        self.firmware: str | None = None
        self.fan_presets: list[str] = []
        self.water_presets: list[str] = []
        self.mode_presets: list[str] = []
        self.segmentation_props: dict[str, Any] = {}
        # capability -> supported values of the mode selects
        self.mode_options: dict[str, list[str]] = {}
        self.mac: str | None = None
        self.sse_connected: dict[str, bool] = {"attributes": False, "map": False}
        self._last_map_nonce: str | None = None
        self._segment_task: asyncio.Task | None = None
        self._pending_estimate: dict[str, Any] | None = None
        self._poll_count = 0
        self._full_refresh = True
        self._reload_scheduled = False
        # set when a poll succeeds after a failure: the SSE loops stop waiting out their backoff
        self._robot_back = asyncio.Event()
        self.selected_room_id: str | None = None

    # ------------------------------------------------------------------ setup
    async def async_load_static(self) -> None:
        """Fetch static robot information (called once before first refresh)."""
        try:
            self.robot = await self.client.get("robot")
            self.capabilities = set(await self.client.get("robot/capabilities"))
            valetudo = await self.client.get("valetudo")
            version = await self.client.get("valetudo/version")
            try:
                props = await self.client.get("robot/properties")
                self.firmware = (props or {}).get("firmwareVersion")
            except ValetudoError:
                self.firmware = None
        except ValetudoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ValetudoError as err:
            raise ConfigEntryNotReady(str(err)) from err

        self.system_id = valetudo.get("systemId") or self.config_entry.unique_id or "valetudo"
        self.version = (version or {}).get("release")

        async def presets(cap: str) -> list[str]:
            if cap not in self.capabilities:
                return []
            try:
                return list(await self.client.capability_get(cap, "presets"))
            except ValetudoError:
                return []

        self.fan_presets = await presets(CAP_FAN_SPEED)
        self.water_presets = await presets(CAP_WATER_USAGE)
        self.mode_presets = await presets(CAP_OPERATION_MODE)
        if CAP_SEGMENTATION in self.capabilities:
            try:
                self.segmentation_props = await self.client.capability_get(CAP_SEGMENTATION, "properties")
            except ValetudoError:
                self.segmentation_props = {}

        for cap, (_key, _field, props_key) in MODE_CAPABILITIES.items():
            if cap not in self.capabilities:
                continue
            try:
                props = await self.client.capability_get(cap, "properties")
                self.mode_options[cap] = [str(v) for v in (props or {}).get(props_key) or []]
            except ValetudoError:
                self.mode_options[cap] = []

        self.mac = self._find_mac()

    def _find_mac(self) -> str | None:
        """Like the FaserF fork: borrow the MAC from a router device_tracker that knows the robot's IP."""
        host = self.client.base_url.split("://", 1)[-1].split(":")[0].split("/")[0]
        for state in self.hass.states.async_all("device_tracker"):
            attrs = state.attributes
            if host in (attrs.get("ip"), attrs.get("ip_address"), attrs.get("host_name")) and attrs.get("mac"):
                mac = format_mac(str(attrs["mac"]))
                # format_mac returns unparseable input unchanged
                return mac if _MAC_RE.fullmatch(mac) else None
        return None

    @property
    def model(self) -> str:
        return f"{self.robot.get('manufacturer', '')} {self.robot.get('modelName', '')}".strip()

    @property
    def device_info(self) -> DeviceInfo:
        info = DeviceInfo(
            identifiers={(DOMAIN, self.system_id)},
            manufacturer=MANUFACTURER,
            model=self.model or None,
            name=self.config_entry.title,
            sw_version=self.version,
            hw_version=self.firmware,
            configuration_url=self.client.base_url,
        )
        if self.mac:
            info["connections"] = {(CONNECTION_NETWORK_MAC, self.mac)}
        return info

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    @property
    def supported_dock_components(self) -> list[str]:
        return list((self.robot.get("modelDetails") or {}).get("supportedDockComponents") or [])

    @property
    def supported_attachments(self) -> list[str]:
        return list((self.robot.get("modelDetails") or {}).get("supportedAttachments") or [])

    # ---------------------------------------------------------------- polling
    async def async_request_full_refresh(self) -> None:
        """Refresh including the slow-changing data (after a write)."""
        self._full_refresh = True
        await self.async_request_refresh()

    async def _async_update_data(self) -> ValetudoData:
        # Mutate one long-lived object: SSE pushes and the segment estimation write into the same
        # object, so a poll running concurrently can never overwrite them with a stale snapshot.
        data = self.data if self.data is not None else ValetudoData()
        client = self.client

        try:
            # Always poll attributes too: cheap, and it heals missed SSE messages.
            attributes = await client.get("robot/state/attributes")
        except ValetudoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ValetudoError as err:
            raise UpdateFailed(f"Valetudo not reachable: {err}") from err
        if isinstance(attributes, list):
            data.attributes = attributes

        # after an outage (robot away, rebooted, updated) read everything at once, not within 5 minutes
        recovered = not self.last_update_success
        full = self._full_refresh or recovered or self._poll_count % SLOW_POLL_EVERY == 0
        if recovered:
            self._robot_back.set()
        self._full_refresh = False
        self._poll_count += 1

        jobs: dict[str, Any] = {}
        if not self.sse_connected["map"] or data.map is None:
            jobs["map"] = client.get("robot/state/map", timeout=30)
        if self.has(CAP_CURRENT_STATS):
            jobs["current_stats"] = client.capability_get(CAP_CURRENT_STATS)
        jobs["events"] = client.get("events")
        if self.has(CAP_PENDING_MAP_CHANGE):
            jobs["pending_map_change"] = client.capability_get(CAP_PENDING_MAP_CHANGE)
        if full:
            if self.has(CAP_CONSUMABLES):
                jobs["consumables"] = client.capability_get(CAP_CONSUMABLES)
            if self.has(CAP_TOTAL_STATS):
                jobs["total_stats"] = client.capability_get(CAP_TOTAL_STATS)
            if self.has(CAP_WIFI):
                jobs["wifi"] = client.capability_get(CAP_WIFI)
            if self.has(CAP_SEGMENTATION):
                jobs["segments"] = client.capability_get(CAP_SEGMENTATION)
            if self.has(CAP_SPEAKER_VOLUME):
                jobs["volume"] = client.capability_get(CAP_SPEAKER_VOLUME)
            if self.has(CAP_DND):
                jobs["dnd"] = client.capability_get(CAP_DND)
            for cap in TOGGLE_CAPABILITIES:
                if self.has(cap):
                    jobs[f"toggle:{cap}"] = client.capability_get(cap)
            for cap in MODE_CAPABILITIES:
                if self.mode_options.get(cap):
                    jobs[f"mode:{cap}"] = client.capability_get(cap)
            if self.has(CAP_QUIRKS):
                jobs["quirks"] = client.capability_get(CAP_QUIRKS)
            jobs["timers"] = client.get("timers")
            jobs["updater"] = client.get("updater/state")
            jobs["version"] = client.get("valetudo/version")

        results = await asyncio.gather(*jobs.values(), return_exceptions=True)
        for key, result in zip(jobs.keys(), results):
            if isinstance(result, Exception):
                _LOGGER.debug("Polling %s failed: %s", key, result)
                continue
            if key == "map":
                self._set_map(data, result)
            elif key == "consumables" and isinstance(result, list):
                data.consumables = result
            elif key in ("current_stats", "total_stats") and isinstance(result, list):
                setattr(data, key, {p.get("type"): p.get("value") for p in result})
            elif key == "wifi":
                data.wifi = result
            elif key == "segments" and isinstance(result, list):
                # Valetudo derives this list from the map; the map (pushed) wins when it has rooms,
                # so the two sources can never flip the room list back and forth
                if not self._segments_from_map(data.map or {}):
                    data.segments = {str(s["id"]): s.get("name") or "" for s in result if "id" in s}
            elif key == "volume" and isinstance(result, dict):
                data.volume = result.get("volume")
            elif key == "dnd" and isinstance(result, dict):
                data.dnd = result
            elif key.startswith("toggle:"):
                # Only real on/off capabilities answer {"enabled": bool}
                if isinstance(result, dict) and isinstance(result.get("enabled"), bool):
                    data.toggles[key[7:]] = result["enabled"]
            elif key.startswith("mode:") and isinstance(result, dict):
                value = result.get(MODE_CAPABILITIES[key[5:]][1])
                if value is not None:
                    data.modes[key[5:]] = str(value)
            elif key == "quirks" and isinstance(result, list):
                data.quirks = [q for q in result if isinstance(q, dict) and q.get("id")]
            elif key == "pending_map_change" and isinstance(result, dict):
                data.pending_map_change = bool(result.get("pending"))
            elif key == "timers" and isinstance(result, dict):
                data.timers = {str(k): v for k, v in result.items() if isinstance(v, dict)}
            elif key == "events":
                events = list(result.values()) if isinstance(result, dict) else (result or [])
                data.events = sorted(events, key=lambda e: e.get("timestamp", ""), reverse=True)
            elif key == "updater" and isinstance(result, dict):
                data.updater = result
            elif key == "version" and isinstance(result, dict):
                self._check_version(result.get("release"))

        return data

    def _check_version(self, release: str | None) -> None:
        """Valetudo was updated (from HA, its UI or by hand): capabilities may have changed, so set up again.

        The new version is read from the same endpoint as at start-up, so a reload can never repeat.
        """
        if not release or not self.version or release == self.version or self._reload_scheduled:
            return
        _LOGGER.info("Valetudo was updated from %s to %s: reloading the integration", self.version, release)
        self._reload_scheduled = True
        self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    @staticmethod
    def _segments_from_map(map_data: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for layer in map_data.get("layers") or []:
            if layer.get("type") == "segment":
                meta = layer.get("metaData") or {}
                if meta.get("segmentId") is not None:
                    out[str(meta["segmentId"])] = meta.get("name") or ""
        return out

    def segment_label(self, segment_id: str) -> str:
        name = (self.data.segments.get(segment_id) if self.data else None) or ""
        return name or f"Segment {segment_id}"

    async def async_clean_segments(self, ids: list[str], iterations: int = 1, custom_order: bool = False) -> None:
        """Start a segment cleanup (services, room button, HA's vacuum.clean_area)."""
        props = self.segmentation_props or {}
        max_it = (props.get("iterationCount") or {}).get("max") or iterations
        body: dict[str, Any] = {
            "action": "start_segment_action",
            "segment_ids": ids,
            "iterations": max(1, min(iterations, max_it)),
        }
        if custom_order and props.get("customOrderSupport"):
            body["customOrder"] = True
        try:
            await self.client.capability_put(CAP_SEGMENTATION, body)
        except ValetudoError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="valetudo_error", translation_placeholders={"error": str(err)}) from err
        await self.async_request_refresh()

    # -------------------------------------------------------------------- map
    def _set_map(self, data: ValetudoData, map_data: Any) -> bool:
        if not isinstance(map_data, dict) or map_data.get("__class") != "ValetudoMap":
            return False
        data.map = map_data
        # Rooms come with every map: renamed, split or merged rooms and a new map show up at once
        # (the segments endpoint is only polled every few minutes)
        if segments := self._segments_from_map(map_data):
            data.segments = segments
        nonce = (map_data.get("metaData") or {}).get("nonce")
        if nonce and nonce == self._last_map_nonce:
            return True
        self._last_map_nonce = nonce
        # Remember only the newest map; the worker picks it up when the current run is done
        self._pending_estimate = map_data
        if self._segment_task is None or self._segment_task.done():
            self._segment_task = self.config_entry.async_create_background_task(
                self.hass, self._async_estimate_segment(), "valetudo_rest_estimate_segment"
            )
        return True

    async def _async_estimate_segment(self) -> None:
        def _work(map_data: dict[str, Any]) -> dict[str, Any] | None:
            # unpack_pixels mutates the layers; keep the original compact map for the camera
            return approximate_segment(unpack_pixels(copy.deepcopy(map_data)))

        while self._pending_estimate is not None:
            map_data, self._pending_estimate = self._pending_estimate, None
            try:
                result = await self.hass.async_add_executor_job(_work, map_data)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Segment estimation failed", exc_info=True)
                continue
            data = self.data
            if data is None:
                # first refresh still running: retry once data exists
                self._pending_estimate = self._pending_estimate or map_data
                await asyncio.sleep(1)
                continue
            if result != data.estimated_segment:
                data.estimated_segment = result
                self.async_update_listeners()

    # -------------------------------------------------------------------- SSE
    @callback
    def async_start_sse(self) -> None:
        self.config_entry.async_create_background_task(
            self.hass, self._sse_loop("attributes", "robot/state/attributes/sse", "robot/state/attributes"),
            "valetudo_rest_sse_attributes",
        )
        self.config_entry.async_create_background_task(
            self.hass, self._sse_loop("map", "robot/state/map/sse", "robot/state/map"),
            "valetudo_rest_sse_map",
        )

    def _apply_push(self, kind: str, payload: Any) -> bool:
        if self.data is None:
            return False
        if kind == "attributes" and isinstance(payload, list):
            self.data.attributes = payload
        elif not (kind == "map" and self._set_map(self.data, payload)):
            return False
        # Not async_set_updated_data(): that would reset the poll timer on every map push.
        self.async_update_listeners()
        return True

    async def _sse_loop(self, kind: str, sse_path: str, poll_path: str) -> None:
        backoff = FALLBACK_STATE_INTERVAL.total_seconds()

        async def resync() -> None:
            # The robot accepted the stream. Valetudo only sends changes, so a docked robot may send
            # no map for hours: count the stream as up now, or the poll keeps fetching the map.
            nonlocal backoff
            if not self.sse_connected[kind]:
                _LOGGER.debug("SSE %s connected", kind)
            self.sse_connected[kind] = True
            backoff = FALLBACK_STATE_INTERVAL.total_seconds()
            # whatever changed while the stream was down
            try:
                self._apply_push(kind, await self.client.get(poll_path, timeout=30))
            except ValetudoError as err:
                _LOGGER.debug("SSE %s resync failed: %s", kind, err)

        while True:
            try:
                async for _event, payload in self.client.sse(
                    sse_path, on_connect=resync, read_timeout=SSE_READ_TIMEOUT
                ):
                    self._apply_push(kind, payload)
                # The robot closed the stream (Valetudo restart, client limit) -> reconnect at once
                self.sse_connected[kind] = False
                await asyncio.sleep(1)
                continue
            except asyncio.CancelledError:
                raise
            except ValetudoError as err:
                _LOGGER.debug("SSE %s failed: %s", kind, err)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected SSE error (%s)", kind)
            self.sse_connected[kind] = False

            # Fallback: poll this endpoint while SSE is down
            try:
                self._apply_push(kind, await self.client.get(poll_path, timeout=30))
            except ValetudoError:
                pass
            # wait out the backoff, or less if a poll finds the robot again
            self._robot_back.clear()
            try:
                await asyncio.wait_for(self._robot_back.wait(), backoff)
                backoff = FALLBACK_STATE_INTERVAL.total_seconds()
            except TimeoutError:
                backoff = min(backoff * 2, 60)
