"""Valetudo events (dustbin full, mop reminder, consumable depleted, errors, ...) as an HA event entity."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import EVENT_TYPE_OTHER, EVENT_TYPES
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ValetudoEventEntity(entry.runtime_data)])


def event_type(valetudo_class: str) -> str:
    return EVENT_TYPES.get(valetudo_class.removesuffix("ValetudoEvent"), EVENT_TYPE_OTHER)


class ValetudoEventEntity(ValetudoEntity, EventEntity):
    """Fires once per new, unprocessed Valetudo event. Answer it with valetudo_rest.interact_event."""

    _attr_translation_key = "valetudo_event"
    _attr_icon = "mdi:bell-ring"
    _attr_event_types = [*EVENT_TYPES.values(), EVENT_TYPE_OTHER]

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "event")
        # events that already existed before HA started are not fired again
        self._seen: set[str] = {str(e.get("id")) for e in coordinator.data.events}

    @callback
    def _handle_coordinator_update(self) -> None:
        # coordinator keeps events newest first: fire oldest first
        for event in reversed(self.coordinator.data.events):
            event_id = str(event.get("id"))
            if event_id in self._seen:
                continue
            self._seen.add(event_id)
            if event.get("processed"):
                continue
            self._trigger_event(event_type(str(event.get("__class", ""))), self._event_data(event))
        super()._handle_coordinator_update()

    @staticmethod
    def _event_data(event: dict[str, Any]) -> dict[str, Any]:
        data = {"event_id": event.get("id"), "timestamp": event.get("timestamp")}
        for key, value in event.items():
            if key not in ("__class", "id", "timestamp", "processed", "metaData"):
                # e.g. type/subType (consumable), message (error), newVersion (updated)
                data[re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()] = value
        return data
