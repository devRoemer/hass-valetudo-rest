"""Binary sensors: attachments (mop, water tank, dustbin) and error state."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CAP_PENDING_MAP_CHANGE
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity, async_add_when_available

# icons of these in icons.json; an attachment added by a newer Valetudo gets a generic one
KNOWN_ATTACHMENTS = frozenset({"mop", "watertank", "dustbin"})


# read-only: the coordinator fetches the data
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: ValetudoCoordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [ValetudoErrorBinarySensor(coordinator)]
    if coordinator.has(CAP_PENDING_MAP_CHANGE):
        entities.append(ValetudoPendingMapChange(coordinator))
    async_add_entities(entities)

    def attachments():
        found = set(coordinator.supported_attachments)
        found |= {a.get("type") for a in coordinator.data.attributes_of("AttachmentStateAttribute")}
        for a in sorted(x for x in found if x):
            yield a, lambda a=a: ValetudoAttachment(coordinator, a)

    async_add_when_available(entry, coordinator, async_add_entities, attachments)


class ValetudoAttachment(ValetudoEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PLUG

    def __init__(self, coordinator: ValetudoCoordinator, attachment: str) -> None:
        super().__init__(coordinator, f"attachment_{attachment}")
        self._attachment = attachment
        self._attr_translation_key = f"attachment_{attachment}"
        if attachment not in KNOWN_ATTACHMENTS:
            self._attr_icon = "mdi:puzzle"

    @property
    def is_on(self) -> bool | None:
        attr = self.coordinator.data.attribute("AttachmentStateAttribute", self._attachment)
        return attr.get("attached") if attr else None


class ValetudoErrorBinarySensor(ValetudoEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "problem"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "problem")

    @property
    def is_on(self) -> bool | None:
        status = self.coordinator.data.status_value
        return None if status is None else status == "error"


class ValetudoPendingMapChange(ValetudoEntity, BinarySensorEntity):
    """The robot made a new map (e.g. after relocalisation failed): accept or reject it with the buttons."""

    _attr_translation_key = "pending_map_change"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "pending_map_change")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.pending_map_change
