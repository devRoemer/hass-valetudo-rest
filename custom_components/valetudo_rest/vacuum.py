"""Vacuum entity."""

from __future__ import annotations

from typing import Any

from homeassistant.components.vacuum import StateVacuumEntity, VacuumActivity, VacuumEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CAP_BASIC_CONTROL,
    CAP_FAN_SPEED,
    CAP_GO_TO,
    CAP_LOCATE,
    CAP_SEGMENTATION,
    CAP_ZONE_CLEANING,
    STATUS_TO_ACTIVITY,
)
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ValetudoVacuum(entry.runtime_data)])


class ValetudoVacuum(ValetudoEntity, StateVacuumEntity):
    _attr_name = None  # use the device name
    _attr_translation_key = "vacuum"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "vacuum")
        features = VacuumEntityFeature.STATE | VacuumEntityFeature.SEND_COMMAND
        if coordinator.has(CAP_BASIC_CONTROL):
            features |= (
                VacuumEntityFeature.START
                | VacuumEntityFeature.STOP
                | VacuumEntityFeature.PAUSE
                | VacuumEntityFeature.RETURN_HOME
            )
        if coordinator.has(CAP_LOCATE):
            features |= VacuumEntityFeature.LOCATE
        if coordinator.has(CAP_FAN_SPEED) and coordinator.fan_presets:
            features |= VacuumEntityFeature.FAN_SPEED
            self._attr_fan_speed_list = coordinator.fan_presets
        self._attr_supported_features = features

    @property
    def activity(self) -> VacuumActivity | None:
        status = self.coordinator.data.status_value
        if status is None:
            return None
        return VacuumActivity(STATUS_TO_ACTIVITY.get(status, "idle"))

    @property
    def fan_speed(self) -> str | None:
        attr = self.coordinator.data.attribute("PresetSelectionStateAttribute", "fan_speed")
        return attr.get("value") if attr else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.coordinator.data.status or {}
        attrs: dict[str, Any] = {"status": status.get("value"), "status_flag": status.get("flag")}
        error = status.get("error") or {}
        if error:
            attrs["error"] = error.get("message")
        return attrs

    async def async_start(self) -> None:
        await self._put(CAP_BASIC_CONTROL, {"action": "start"})

    async def async_stop(self, **kwargs: Any) -> None:
        await self._put(CAP_BASIC_CONTROL, {"action": "stop"})

    async def async_pause(self) -> None:
        await self._put(CAP_BASIC_CONTROL, {"action": "pause"})

    async def async_return_to_base(self, **kwargs: Any) -> None:
        await self._put(CAP_BASIC_CONTROL, {"action": "home"})

    async def async_locate(self, **kwargs: Any) -> None:
        await self._put(CAP_LOCATE, {"action": "locate"}, refresh=False)

    async def async_set_fan_speed(self, fan_speed: str, **kwargs: Any) -> None:
        if fan_speed not in (self.fan_speed_list or []):
            raise ServiceValidationError(f"Unknown fan speed '{fan_speed}', valid: {self.fan_speed_list}")
        await self._put(CAP_FAN_SPEED, {"name": fan_speed}, sub="preset")

    async def async_send_command(
        self, command: str, params: dict[str, Any] | list[Any] | None = None, **kwargs: Any
    ) -> None:
        """Commands compatible with the Valetudo MQTT ones plus a raw capability passthrough.

        segment_cleanup  {segment_ids: [...], iterations: 1, customOrder: false}
        zoned_cleanup    {zones: [...], iterations: 1}
        go_to            {coordinates: {x, y}}
        <AnyCapability>  params are PUT as JSON body to /api/v2/robot/capabilities/<AnyCapability>
        """
        params = params or {}
        if command == "segment_cleanup":
            if not isinstance(params, dict) or not params.get("segment_ids"):
                raise ServiceValidationError("segment_cleanup needs params.segment_ids")
            body = {"action": "start_segment_action", **params}
            body["segment_ids"] = [str(s) for s in body["segment_ids"]]
            await self._put(CAP_SEGMENTATION, body)
        elif command == "zoned_cleanup":
            await self._put(CAP_ZONE_CLEANING, {"action": "clean", **params})
        elif command == "go_to":
            await self._put(CAP_GO_TO, {"action": "goto", **params})
        elif command.endswith("Capability"):
            if command not in self.coordinator.capabilities:
                raise ServiceValidationError(f"Robot does not support {command}")
            await self._put(command, params)
        else:
            raise HomeAssistantError(
                f"Unknown command '{command}'. Use segment_cleanup, zoned_cleanup, go_to or a capability name."
            )
