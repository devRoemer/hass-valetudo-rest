"""Base entity."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ValetudoError
from .const import DOMAIN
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
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="valetudo_error", translation_placeholders={"error": str(err)}) from err
        if refresh:
            await self.coordinator.async_request_full_refresh()


@callback
def async_add_when_available(
    entry: ConfigEntry,
    coordinator: ValetudoCoordinator,
    async_add_entities: AddEntitiesCallback,
    candidates: Callable[[], Iterable[tuple[str, Callable[[], Entity]]]],
) -> None:
    """Add entities whose data the robot has reported, now and whenever more of it appears.

    Consumables, quirks, toggles, timers, dock components and attachments are only known from the
    robot's answers. A request that fails at start-up (or a timer created later) must not leave the
    entity missing until the next restart. `candidates` yields (key, factory) for what exists now.
    """
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new: list[Entity] = []
        for key, factory in candidates():
            if key not in known:
                known.add(key)
                new.append(factory())
        if new:
            async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))
