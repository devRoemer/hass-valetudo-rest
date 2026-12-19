"""Vacuum entity."""

from __future__ import annotations

from typing import Any

from homeassistant.components.vacuum import Segment, StateVacuumEntity, VacuumActivity, VacuumEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CAP_BASIC_CONTROL,
    CAP_FAN_SPEED,
    CAP_GO_TO,
    CAP_LOCATE,
    CAP_SEGMENTATION,
    CAP_ZONE_CLEANING,
    DOMAIN,
    STATUS_TO_ACTIVITY,
)
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity


# one command at a time: the robot handles them in order
PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ValetudoVacuum(entry.runtime_data)])


def _point(point: Any) -> dict[str, int | float]:
    """Map coordinates in cm. Valetudo rejects anything but JSON numbers, so "3275" (a template, a quoted value)
    becomes 3275; something that is no number is reported here instead of as Valetudo's HTTP 500."""
    def number(value: Any) -> int | float:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError
        return int(number) if number.is_integer() else number

    try:
        return {**point, "x": number(point["x"]), "y": number(point["y"])}
    except (TypeError, KeyError, ValueError):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="invalid_coordinates", translation_placeholders={"point": str(point)}
        ) from None


class ValetudoVacuum(ValetudoEntity, StateVacuumEntity):
    _attr_name = None  # use the device name
    _attr_translation_key = "vacuum"  # translated fan_speed, status and status_flag attributes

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
        if coordinator.has(CAP_SEGMENTATION):
            # HA's own room cleaning: map HA areas to Valetudo segments, then vacuum.clean_area
            features |= VacuumEntityFeature.CLEAN_AREA
        if coordinator.has(CAP_FAN_SPEED) and coordinator.fan_presets:
            features |= VacuumEntityFeature.FAN_SPEED
            self._attr_fan_speed_list = coordinator.fan_presets
        self._attr_supported_features = features
        self._reported_segments: dict[str, str] | None = None

    def _segments(self) -> dict[str, str]:
        return {sid: self.coordinator.segment_label(sid) for sid in self.coordinator.data.segments}

    async def async_get_segments(self) -> list[Segment]:
        return [Segment(id=sid, name=name) for sid, name in self._segments().items()]

    async def async_clean_segments(self, segment_ids: list[str], **kwargs: Any) -> None:
        unknown = [s for s in segment_ids if s not in self.coordinator.data.segments]
        if unknown:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_area_segments", translation_placeholders={"segments": ", ".join(unknown)})
        # keep the order of the areas as given
        await self.coordinator.async_clean_segments(list(segment_ids), 1, custom_order=True)

    @callback
    def _handle_coordinator_update(self) -> None:
        self._check_segments_changed()
        super()._handle_coordinator_update()

    def _check_segments_changed(self) -> None:
        """Rooms renamed/split/merged in Valetudo after the user mapped them to HA areas -> repair issue."""
        if not self.supported_features & VacuumEntityFeature.CLEAN_AREA or self.registry_entry is None:
            return
        current = self._segments()
        if not current or current == self._reported_segments:
            return
        last_seen = self.last_seen_segments
        if last_seen is not None and {s.id: s.name for s in last_seen} != current:
            self._reported_segments = current
            self.async_create_segments_issue()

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
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_fan_speed", translation_placeholders={"fan_speed": fan_speed, "valid": ", ".join(self.fan_speed_list or [])})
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
        if not isinstance(params, dict):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="params_not_mapping", translation_placeholders={"command": command})
        if command == "segment_cleanup":
            if not params.get("segment_ids"):
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="segment_ids_required")
            body = {"action": "start_segment_action", **params}
            body["segment_ids"] = [str(s) for s in body["segment_ids"]]
            await self._put(CAP_SEGMENTATION, body)
        elif command == "zoned_cleanup":
            zones = [
                {**zone, "points": {name: _point(point) for name, point in (zone.get("points") or {}).items()}}
                if isinstance(zone, dict) else zone
                for zone in params.get("zones") or []
            ]
            await self._put(CAP_ZONE_CLEANING, {"action": "clean", **params, "zones": zones})
        elif command == "go_to":
            # {coordinates: {x, y}} as in Valetudo, or {x, y} directly
            point = params.get("coordinates", {k: v for k, v in params.items() if k in ("x", "y")})
            await self._put(CAP_GO_TO, {"action": "goto", "coordinates": _point(point)})
        elif command.endswith("Capability"):
            if command not in self.coordinator.capabilities:
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="capability_not_supported", translation_placeholders={"capability": command})
            await self._put(command, params)
        else:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_command", translation_placeholders={"command": command})
