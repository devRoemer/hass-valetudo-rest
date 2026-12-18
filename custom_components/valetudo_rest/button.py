"""Buttons: locate, speaker test, consumable resets, dock actions, clean selected room."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CAP_AUTO_EMPTY_DOCK,
    CAP_CONSUMABLES,
    CAP_LOCATE,
    CAP_MOP_DOCK_CLEAN,
    CAP_MOP_DOCK_DRY,
    CAP_SEGMENTATION,
    CAP_SPEAKER_TEST,
    DOMAIN,
)
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity
from .sensor import _consumable_name


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    entities: list[ButtonEntity] = []
    simple = [
        (CAP_LOCATE, "locate", "mdi:map-marker", {"action": "locate"}, None),
        (CAP_SPEAKER_TEST, "speaker_test", "mdi:volume-source", {"action": "play_test_sound"}, EntityCategory.CONFIG),
        (CAP_AUTO_EMPTY_DOCK, "auto_empty", "mdi:delete-restore", {"action": "trigger"}, None),
        (CAP_MOP_DOCK_CLEAN, "mop_dock_clean", "mdi:water-sync", {"action": "start"}, None),
        (CAP_MOP_DOCK_DRY, "mop_dock_dry", "mdi:weather-windy", {"action": "start"}, None),
    ]
    for cap, key, icon, body, category in simple:
        if c.has(cap):
            entities.append(ValetudoActionButton(c, cap, key, icon, body, category))
    if c.has(CAP_CONSUMABLES):
        entities.extend(ValetudoConsumableResetButton(c, cons) for cons in c.data.consumables)
    if c.has(CAP_SEGMENTATION):
        entities.append(ValetudoCleanRoomButton(c))
    async_add_entities(entities)


class ValetudoActionButton(ValetudoEntity, ButtonEntity):
    def __init__(self, coordinator, capability: str, key: str, icon: str, body: dict, category) -> None:
        super().__init__(coordinator, key)
        self._capability = capability
        self._body = body
        self._attr_translation_key = key
        self._attr_icon = icon
        self._attr_entity_category = category

    async def async_press(self) -> None:
        await self._put(self._capability, self._body)


class ValetudoConsumableResetButton(ValetudoEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:restore"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: ValetudoCoordinator, consumable: dict[str, Any]) -> None:
        self._type = consumable.get("type")
        self._sub_type = consumable.get("subType")
        super().__init__(coordinator, f"consumable_reset_{self._type}_{self._sub_type}")
        self._attr_translation_key = "consumable_reset"
        self._attr_translation_placeholders = {"name": _consumable_name(consumable)}

    async def async_press(self) -> None:
        sub = f"{self._type}/{self._sub_type}" if self._sub_type not in (None, "", "none") else str(self._type)
        await self._put(CAP_CONSUMABLES, {"action": "reset"}, sub=sub)


class ValetudoCleanRoomButton(ValetudoEntity, ButtonEntity):
    _attr_translation_key = "clean_selected_room"
    _attr_icon = "mdi:broom"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "clean_selected_room")

    async def async_press(self) -> None:
        ent_reg = er.async_get(self.hass)
        select_id = ent_reg.async_get_entity_id("select", DOMAIN, f"{self.coordinator.system_id}_room_select")
        state = self.hass.states.get(select_id) if select_id else None
        room_id = state.attributes.get("selected_room_id") if state else None
        if not room_id:
            raise ServiceValidationError("No room selected")
        await self._put(CAP_SEGMENTATION, {"action": "start_segment_action", "segment_ids": [str(room_id)]})
