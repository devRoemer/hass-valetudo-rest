"""Data coordinator: polling for slow-changing data, SSE push for state attributes and map."""

from __future__ import annotations

import asyncio
import copy
import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo, format_mac
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ValetudoAuthError, ValetudoClient, ValetudoError
from .const import (
    CAP_CONSUMABLES,
    CAP_CURRENT_STATS,
    CAP_DND,
    CAP_FAN_SPEED,
    CAP_OPERATION_MODE,
    CAP_SEGMENTATION,
    CAP_SPEAKER_VOLUME,
    CAP_TOTAL_STATS,
    CAP_WATER_USAGE,
    CAP_WIFI,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    FALLBACK_STATE_INTERVAL,
    MANUFACTURER,
    TOGGLE_CAPABILITIES,
)
from .map_utils import approximate_segment, unpack_pixels

_LOGGER = logging.getLogger(__name__)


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
        self.mac: str | None = None
        self.sse_connected: dict[str, bool] = {"attributes": False, "map": False}
        self._last_map_nonce: str | None = None
        self._segment_task: asyncio.Task | None = None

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

        self.mac = self._find_mac()

    def _find_mac(self) -> str | None:
        """Like the FaserF fork: borrow the MAC from a router device_tracker that knows the robot's IP."""
        host = self.client.base_url.split("://", 1)[-1].split(":")[0].split("/")[0]
        for state in self.hass.states.async_all("device_tracker"):
            attrs = state.attributes
            if host in (attrs.get("ip"), attrs.get("ip_address"), attrs.get("host_name")) and attrs.get("mac"):
                try:
                    return format_mac(attrs["mac"])
                except Exception:  # noqa: BLE001
                    return None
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
    def supported_attachments(self) -> list[str]:
        return list((self.robot.get("modelDetails") or {}).get("supportedAttachments") or [])

    # ---------------------------------------------------------------- polling
    async def _async_update_data(self) -> ValetudoData:
        data = copy.copy(self.data) if self.data else ValetudoData()
        client = self.client

        try:
            # Always poll attributes too: cheap, and it heals missed SSE messages.
            data.attributes = await client.get("robot/state/attributes")
        except ValetudoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ValetudoError as err:
            raise UpdateFailed(f"Valetudo not reachable: {err}") from err

        jobs: dict[str, Any] = {}
        if not self.sse_connected["map"] or data.map is None:
            jobs["map"] = client.get("robot/state/map", timeout=30)
        if self.has(CAP_CONSUMABLES):
            jobs["consumables"] = client.capability_get(CAP_CONSUMABLES)
        if self.has(CAP_CURRENT_STATS):
            jobs["current_stats"] = client.capability_get(CAP_CURRENT_STATS)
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
        jobs["events"] = client.get("events")
        jobs["updater"] = client.get("updater/state")

        results = await asyncio.gather(*jobs.values(), return_exceptions=True)
        for key, result in zip(jobs.keys(), results):
            if isinstance(result, Exception):
                _LOGGER.debug("Polling %s failed: %s", key, result)
                continue
            if key == "map":
                self._set_map(data, result)
            elif key == "consumables":
                data.consumables = result or []
            elif key in ("current_stats", "total_stats"):
                setattr(data, key, {p.get("type"): p.get("value") for p in result or []})
            elif key == "wifi":
                data.wifi = result
            elif key == "segments":
                data.segments = {str(s["id"]): s.get("name") or "" for s in result or [] if "id" in s}
            elif key == "volume":
                data.volume = (result or {}).get("volume")
            elif key == "dnd":
                data.dnd = result
            elif key.startswith("toggle:"):
                data.toggles[key[7:]] = bool((result or {}).get("enabled"))
            elif key == "events":
                events = result.values() if isinstance(result, dict) else (result or [])
                data.events = sorted(events, key=lambda e: e.get("timestamp", ""), reverse=True)
            elif key == "updater":
                data.updater = result

        if not data.segments and data.map:
            data.segments = self._segments_from_map(data.map)
        return data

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

    # -------------------------------------------------------------------- map
    def _set_map(self, data: ValetudoData, map_data: dict[str, Any] | None) -> None:
        if not isinstance(map_data, dict) or map_data.get("__class") != "ValetudoMap":
            return
        data.map = map_data
        nonce = (map_data.get("metaData") or {}).get("nonce")
        if nonce and nonce == self._last_map_nonce:
            return
        self._last_map_nonce = nonce
        if self._segment_task is None or self._segment_task.done():
            self._segment_task = self.config_entry.async_create_background_task(
                self.hass, self._async_estimate_segment(map_data), "valetudo_rest_estimate_segment"
            )

    async def _async_estimate_segment(self, map_data: dict[str, Any]) -> None:
        def _work() -> dict[str, Any] | None:
            # unpack_pixels mutates the layers; keep the original compact map for the camera
            return approximate_segment(unpack_pixels(copy.deepcopy(map_data)))

        try:
            result = await self.hass.async_add_executor_job(_work)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Segment estimation failed", exc_info=True)
            return
        if self.data is not None and result != self.data.estimated_segment:
            self.data.estimated_segment = result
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

    def _apply_push(self, kind: str, payload: Any) -> None:
        if self.data is None:
            return
        if kind == "attributes" and isinstance(payload, list):
            self.data.attributes = payload
        elif kind == "map":
            self._set_map(self.data, payload)
        else:
            return
        # Not async_set_updated_data(): that would reset the poll timer on every map push.
        self.async_update_listeners()

    async def _sse_loop(self, kind: str, sse_path: str, poll_path: str) -> None:
        backoff = FALLBACK_STATE_INTERVAL.total_seconds()
        while True:
            try:
                async for _event, payload in self.client.sse(sse_path):
                    if not self.sse_connected[kind]:
                        _LOGGER.debug("SSE %s connected", kind)
                    self.sse_connected[kind] = True
                    backoff = FALLBACK_STATE_INTERVAL.total_seconds()
                    self._apply_push(kind, payload)
                # Stream ended normally (sock_read timeout or robot closed it) -> reconnect at once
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
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)
