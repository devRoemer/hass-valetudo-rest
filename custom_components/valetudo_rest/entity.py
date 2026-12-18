"""Base entity."""

from __future__ import annotations

from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ValetudoError
from .coordinator import ValetudoCoordinator


class ValetudoEntity(CoordinatorEntity[ValetudoCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: ValetudoCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.system_id}_{key}"
        self._attr_device_info = coordinator.device_info

    async def _put(self, capability: str, body: Any = None, sub: str = "", refresh: bool = True) -> None:
        try:
            await self.coordinator.client.capability_put(capability, body, sub)
        except ValetudoError as err:
            raise HomeAssistantError(f"Valetudo: {err}") from err
        if refresh:
            await self.coordinator.async_request_full_refresh()
