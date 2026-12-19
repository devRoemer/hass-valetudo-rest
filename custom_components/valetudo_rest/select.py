"""Selects: fan speed, water usage, operation mode, room selection (FaserF fork feature)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CAP_FAN_SPEED,
    CAP_OPERATION_MODE,
    CAP_QUIRKS,
    CAP_SEGMENTATION,
    CAP_WATER_USAGE,
    FAN_ICONS,
    MODE_CAPABILITIES,
    MODE_ICONS,
    WATER_ICONS,
)
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity, async_add_when_available
from .quirks import QUIRK_KEYS, option_key


# one command at a time: the robot handles them in order
PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    if c.has(CAP_FAN_SPEED) and c.fan_presets:
        entities.append(ValetudoPresetSelect(c, CAP_FAN_SPEED, "fan_speed", c.fan_presets, FAN_ICONS))
    if c.has(CAP_WATER_USAGE) and c.water_presets:
        entities.append(
            ValetudoPresetSelect(c, CAP_WATER_USAGE, "water_grade", c.water_presets, WATER_ICONS)
        )
    if c.has(CAP_OPERATION_MODE) and c.mode_presets:
        entities.append(
            ValetudoPresetSelect(c, CAP_OPERATION_MODE, "operation_mode", c.mode_presets, MODE_ICONS)
        )
    if c.has(CAP_SEGMENTATION):
        entities.append(ValetudoRoomSelect(c))
    for cap, (key, field, _props) in MODE_CAPABILITIES.items():
        if c.mode_options.get(cap):
            entities.append(ValetudoModeSelect(c, cap, key, field, c.mode_options[cap]))
    async_add_entities(entities)

    def quirks():
        if c.has(CAP_QUIRKS):
            for q in c.data.quirks:
                if q.get("options"):
                    yield str(q["id"]), lambda q=q: ValetudoQuirkSelect(c, q)

    async_add_when_available(entry, c, async_add_entities, quirks)


class ValetudoPresetSelect(ValetudoEntity, SelectEntity):
    def __init__(
        self,
        coordinator: ValetudoCoordinator,
        capability: str,
        attr_type: str,
        presets: list[str],
        icons: dict[str, str],
    ) -> None:
        super().__init__(coordinator, attr_type)
        self._capability = capability
        self._attr_type = attr_type
        self._attr_options = presets
        self._attr_translation_key = attr_type
        self._icons = icons

    @property
    def current_option(self) -> str | None:
        attr = self.coordinator.data.attribute("PresetSelectionStateAttribute", self._attr_type)
        value = attr.get("value") if attr else None
        return value if value in self.options else None

    @property
    def icon(self) -> str | None:
        # Valetudo's own preset icon; None = the mdi default from icons.json
        return self._icons.get(self.current_option or "")

    async def async_select_option(self, option: str) -> None:
        await self._put(self._capability, {"name": option}, sub="preset")


class ValetudoModeSelect(ValetudoEntity, SelectEntity):
    """Carpet sensor mode, clean route, dock settings: GET/PUT {<field>: value}."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: ValetudoCoordinator, capability: str, key: str, field: str, options: list[str]
    ) -> None:
        super().__init__(coordinator, key)
        self._capability = capability
        self._field = field
        self._attr_options = options
        self._attr_translation_key = key

    @property
    def current_option(self) -> str | None:
        value = self.coordinator.data.modes.get(self._capability)
        return value if value in self.options else None

    async def async_select_option(self, option: str) -> None:
        await self._put(self._capability, {self._field: option}, refresh=False)
        self.coordinator.data.modes[self._capability] = option
        self.async_write_ha_state()


class ValetudoQuirkSelect(ValetudoEntity, SelectEntity):
    """Valetudo quirks: robot-specific tunables (e.g. carpet sensitivity). Name and options come from the robot."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ValetudoCoordinator, quirk: dict[str, Any]) -> None:
        self._quirk_id = str(quirk["id"])
        super().__init__(coordinator, f"quirk_{self._quirk_id}")
        raw = [str(o) for o in quirk.get("options") or []]
        if key := QUIRK_KEYS.get(self._quirk_id):
            # known quirk: translated name and options; options become translation keys ("100%" -> "100")
            self._attr_translation_key = f"quirk_{key}"
            self._to_robot = {option_key(o): o for o in raw}
        else:
            # added by a newer Valetudo: the robot's English title and options
            # added by a newer Valetudo: the robot's English title and options; no translation key, so no icon from icons.json
            self._attr_name = quirk.get("title") or self._quirk_id
            self._attr_icon = "mdi:tune-variant"
            self._to_robot = {o: o for o in raw}
        self._from_robot = {v: k for k, v in self._to_robot.items()}
        self._attr_options = list(self._to_robot)

    def _quirk(self) -> dict[str, Any] | None:
        return next((q for q in self.coordinator.data.quirks if str(q.get("id")) == self._quirk_id), None)

    @property
    def available(self) -> bool:
        return super().available and self._quirk() is not None

    @property
    def current_option(self) -> str | None:
        return self._from_robot.get(str((self._quirk() or {}).get("value")))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"description": (self._quirk() or {}).get("description")}

    async def async_select_option(self, option: str) -> None:
        value = self._to_robot[option]
        await self._put(CAP_QUIRKS, {"id": self._quirk_id, "value": value}, refresh=False)
        if (quirk := self._quirk()) is not None:
            quirk["value"] = value
        self.async_write_ha_state()


class ValetudoRoomSelect(ValetudoEntity, SelectEntity, RestoreEntity):
    """Pick a room. Unlike the fork, selecting does not start cleaning by itself:
    press the 'Clean selected room' button or call valetudo_rest.clean_room.
    The selection lives on the coordinator so the button works without reading entity states."""

    _attr_translation_key = "room"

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
    def available(self) -> bool:
        # a map without rooms (not segmented yet, or reset): unavailable, not an empty dropdown showing "unknown"
        return super().available and bool(self.coordinator.data.segments)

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
