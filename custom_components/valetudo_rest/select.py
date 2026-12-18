"""Selects: fan speed, water usage, operation mode, room selection (FaserF fork feature)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CAP_FAN_SPEED,
    CAP_OPERATION_MODE,
    CAP_SEGMENTATION,
    CAP_WATER_USAGE,
    FAN_ICONS,
    MODE_ICONS,
    WATER_ICONS,
)
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    if c.has(CAP_FAN_SPEED) and c.fan_presets:
        entities.append(ValetudoPresetSelect(c, CAP_FAN_SPEED, "fan_speed", c.fan_presets, FAN_ICONS, "mdi:fan"))
    if c.has(CAP_WATER_USAGE) and c.water_presets:
        entities.append(
            ValetudoPresetSelect(c, CAP_WATER_USAGE, "water_grade", c.water_presets, WATER_ICONS, "mdi:water")
        )
    if c.has(CAP_OPERATION_MODE) and c.mode_presets:
        entities.append(
            ValetudoPresetSelect(c, CAP_OPERATION_MODE, "operation_mode", c.mode_presets, MODE_ICONS, "mdi:robot-vacuum")
        )
    if c.has(CAP_SEGMENTATION):
        entities.append(ValetudoRoomSelect(c))
    async_add_entities(entities)


class ValetudoPresetSelect(ValetudoEntity, SelectEntity):
    def __init__(
        self,
        coordinator: ValetudoCoordinator,
        capability: str,
        attr_type: str,
        presets: list[str],
        icons: dict[str, str],
        default_icon: str,
    ) -> None:
        super().__init__(coordinator, attr_type)
        self._capability = capability
        self._attr_type = attr_type
        self._attr_options = presets
        self._attr_translation_key = attr_type
        self._icons = icons
        self._default_icon = default_icon

    @property
    def current_option(self) -> str | None:
        attr = self.coordinator.data.attribute("PresetSelectionStateAttribute", self._attr_type)
        value = attr.get("value") if attr else None
        return value if value in self.options else None

    @property
    def icon(self) -> str:
        return self._icons.get(self.current_option or "", self._default_icon)

    async def async_select_option(self, option: str) -> None:
        await self._put(self._capability, {"name": option}, sub="preset")


class ValetudoRoomSelect(ValetudoEntity, SelectEntity, RestoreEntity):
    """Pick a room. Unlike the fork, selecting does not start cleaning by itself:
    press the 'Clean selected room' button or call valetudo_rest.clean_room.
    The selection lives on the coordinator so the button works without reading entity states."""

    _attr_translation_key = "room"
    _attr_icon = "mdi:floor-plan"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "room_select")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.attributes.get("selected_room_id"):
            self.coordinator.selected_room_id = str(last.attributes["selected_room_id"])

    def _rooms(self) -> dict[str, str]:
        """label -> id; duplicate names get their ID appended so every option is unique."""
        ids = sorted(self.coordinator.data.segments, key=_sort_key)
        labels = [self.coordinator.segment_label(i) for i in ids]
        return {
            (f"{label} ({sid})" if labels.count(label) > 1 else label): sid for label, sid in zip(labels, ids)
        }

    def _selected(self) -> tuple[str, str] | None:
        rooms = self._rooms()
        if not rooms:
            return None
        for label, sid in rooms.items():
            if sid == self.coordinator.selected_room_id:
                return label, sid
        label, sid = next(iter(rooms.items()))
        self.coordinator.selected_room_id = sid
        return label, sid

    @property
    def options(self) -> list[str]:
        return list(self._rooms())

    @property
    def current_option(self) -> str | None:
        sel = self._selected()
        return sel[0] if sel else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sel = self._selected()
        return {"room_ids": self._rooms(), "selected_room_id": sel[1] if sel else None}

    async def async_select_option(self, option: str) -> None:
        self.coordinator.selected_room_id = self._rooms()[option]
        self.async_write_ha_state()


def _sort_key(segment_id: str) -> tuple[int, str]:
    return (int(segment_id), "") if segment_id.isdigit() else (1 << 30, segment_id)
