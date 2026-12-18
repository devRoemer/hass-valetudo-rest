"""Do-not-disturb start and end as time entities (Valetudo stores UTC, HA shows local time)."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CAP_DND
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity, async_add_when_available
from .timeutil import local_to_utc, utc_to_local


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    def candidates():
        if c.has(CAP_DND) and c.data.dnd is not None:
            yield "start", lambda: ValetudoDndTime(c, "start")
            yield "end", lambda: ValetudoDndTime(c, "end")

    async_add_when_available(entry, c, async_add_entities, candidates)


class ValetudoDndTime(ValetudoEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ValetudoCoordinator, which: str) -> None:
        super().__init__(coordinator, f"do_not_disturb_{which}")
        self._which = which
        self._attr_translation_key = f"do_not_disturb_{which}"
        self._attr_icon = "mdi:bell-sleep" if which == "start" else "mdi:bell-ring-outline"

    @property
    def native_value(self) -> time | None:
        t = (self.coordinator.data.dnd or {}).get(self._which)
        if not t:
            return None
        return utc_to_local(int(t.get("hour", 0)), int(t.get("minute", 0)))[0]

    async def async_set_value(self, value: time) -> None:
        dnd = dict(self.coordinator.data.dnd or {})
        # Valetudo's PUT needs all three fields
        body = {"enabled": bool(dnd.get("enabled")), "start": dnd.get("start"), "end": dnd.get("end")}
        body[self._which] = local_to_utc(value)
        await self._put(CAP_DND, body, refresh=False)
        self.coordinator.data.dnd = {**dnd, **body}
        self.coordinator.async_update_listeners()
