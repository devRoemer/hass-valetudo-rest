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


# read-only: the coordinator fetches the data
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ValetudoEventEntity(entry.runtime_data)])


def event_type(valetudo_class: str) -> str:
    return EVENT_TYPES.get(valetudo_class.removesuffix("ValetudoEvent"), EVENT_TYPE_OTHER)


class ValetudoEventEntity(ValetudoEntity, EventEntity):
    """Fires once per new, unprocessed Valetudo event. Answer it with valetudo_rest.interact_event."""

    _attr_translation_key = "valetudo_event"
    _attr_event_types = [*EVENT_TYPES.values(), EVENT_TYPE_OTHER]

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "event")
        # events that already existed before HA started are not fired again
        self._seen: set[tuple[str, str]] = {self._key(e) for e in coordinator.data.events}

    @staticmethod
    def _key(event: dict[str, Any]) -> tuple[str, str]:
        # Valetudo reuses fixed IDs (mop_attachment_reminder, consumable_depleted_<type>_<sub>, pending_map_change)
        # and replaces the old event when it is raised again: the timestamp tells the occurrences apart
        return str(event.get("id")), str(event.get("timestamp"))

    @callback
    def _handle_coordinator_update(self) -> None:
        # coordinator keeps events newest first: fire oldest first
        for event in reversed(self.coordinator.data.events):
            key = self._key(event)
            if key in self._seen:
                continue
            self._seen.add(key)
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
