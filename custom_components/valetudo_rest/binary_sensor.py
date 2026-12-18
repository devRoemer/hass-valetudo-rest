"""Binary sensors: attachments (mop, water tank, dustbin) and error state."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity

ATTACHMENT_ICONS = {"mop": "mdi:water", "watertank": "mdi:cup-water", "dustbin": "mdi:delete"}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: ValetudoCoordinator = entry.runtime_data
    attachments = set(coordinator.supported_attachments)
    attachments |= {a.get("type") for a in coordinator.data.attributes_of("AttachmentStateAttribute")}
    entities: list[BinarySensorEntity] = [ValetudoAttachment(coordinator, a) for a in sorted(attachments) if a]
    entities.append(ValetudoErrorBinarySensor(coordinator))
    async_add_entities(entities)


class ValetudoAttachment(ValetudoEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PLUG

    def __init__(self, coordinator: ValetudoCoordinator, attachment: str) -> None:
        super().__init__(coordinator, f"attachment_{attachment}")
        self._attachment = attachment
        self._attr_translation_key = f"attachment_{attachment}"
        self._attr_icon = ATTACHMENT_ICONS.get(attachment, "mdi:puzzle")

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
