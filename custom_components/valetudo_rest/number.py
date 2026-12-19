"""Speaker volume."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CAP_SPEAKER_VOLUME
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity


# one command at a time: the robot handles them in order
PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    if c.has(CAP_SPEAKER_VOLUME):
        async_add_entities([ValetudoVolume(c)])


class ValetudoVolume(ValetudoEntity, NumberEntity):
    _attr_translation_key = "speaker_volume"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "speaker_volume")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.volume

    async def async_set_native_value(self, value: float) -> None:
        await self._put(CAP_SPEAKER_VOLUME, {"action": "set_volume", "value": int(value)}, refresh=False)
        self.coordinator.data.volume = int(value)
        self.async_write_ha_state()
