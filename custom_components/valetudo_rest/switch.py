"""Switches for enable/disable capabilities (carpet mode, key lock, obstacle avoidance, DnD ...)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CAP_DND, TOGGLE_CAPABILITIES
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    entities: list[SwitchEntity] = [
        ValetudoToggleSwitch(c, cap, key, icon) for cap, (key, icon) in TOGGLE_CAPABILITIES.items()
        if c.has(cap) and cap in c.data.toggles  # verified {"enabled": bool} answer
    ]
    if c.has(CAP_DND) and c.data.dnd is not None:
        entities.append(ValetudoDndSwitch(c))
    async_add_entities(entities)


class ValetudoToggleSwitch(ValetudoEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ValetudoCoordinator, capability: str, key: str, icon: str) -> None:
        super().__init__(coordinator, key)
        self._capability = capability
        self._attr_translation_key = key
        self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.toggles.get(self._capability)

    async def _set(self, on: bool) -> None:
        await self._put(self._capability, {"action": "enable" if on else "disable"}, refresh=False)
        self.coordinator.data.toggles[self._capability] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class ValetudoDndSwitch(ValetudoEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "do_not_disturb"
    _attr_icon = "mdi:minus-circle-outline"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "do_not_disturb")

    @property
    def is_on(self) -> bool | None:
        dnd = self.coordinator.data.dnd
        return dnd.get("enabled") if dnd else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        dnd = self.coordinator.data.dnd or {}
        fmt = lambda t: f"{t.get('hour', 0):02d}:{t.get('minute', 0):02d}" if t else None  # noqa: E731
        return {"start": fmt(dnd.get("start")), "end": fmt(dnd.get("end"))}

    async def _set(self, on: bool) -> None:
        dnd = dict(self.coordinator.data.dnd or {})
        body = {"enabled": on, "start": dnd.get("start"), "end": dnd.get("end")}
        await self._put(CAP_DND, body, refresh=False)
        self.coordinator.data.dnd = {**dnd, "enabled": on}
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
