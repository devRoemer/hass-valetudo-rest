"""Map camera: rendered PNG with the raw ValetudoMap embedded (compatible with the MQTT map camera)."""

from __future__ import annotations

from homeassistant.components.camera import Camera
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity
from .map_render import render_map_png


# read-only: the coordinator fetches the data
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ValetudoMapCamera(entry.runtime_data)])


class ValetudoMapCamera(ValetudoEntity, Camera):
    _attr_translation_key = "map"
    _attr_frame_interval = 2
    _unrecorded_attributes = frozenset({"nonce"})

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        ValetudoEntity.__init__(self, coordinator, "map")
        Camera.__init__(self)
        self.content_type = "image/png"
        self._image: bytes | None = None
        self._image_nonce: str | None = None
        self._written_nonce: str | None = None
        self._written_available: bool | None = None

    def _nonce(self) -> str | None:
        m = self.coordinator.data.map
        return (m.get("metaData") or {}).get("nonce") if m else None

    @callback
    def _handle_coordinator_update(self) -> None:
        # Only write state (= new access token / picture refresh) when the map changed
        nonce = self._nonce()
        available = self.available
        if nonce != self._written_nonce or available != self._written_available:
            self._written_nonce = nonce
            self._written_available = available
            self.async_write_ha_state()

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        nonce = self._nonce()
        if self._image is None or nonce != self._image_nonce:
            map_data = self.coordinator.data.map
            self._image = await self.hass.async_add_executor_job(render_map_png, map_data)
            self._image_nonce = nonce
        return self._image

    @property
    def extra_state_attributes(self) -> dict:
        m = self.coordinator.data.map or {}
        return {"nonce": self._nonce(), "pixel_size": m.get("pixelSize")}
