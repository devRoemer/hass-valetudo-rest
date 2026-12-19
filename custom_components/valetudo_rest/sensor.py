"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfArea,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import EVENT_TYPE_OTHER, EVENT_TYPES, CAP_CONSUMABLES, CAP_CURRENT_STATS, CAP_SEGMENTATION, CAP_TOTAL_STATS, CAP_WIFI
from .coordinator import ValetudoCoordinator, ValetudoData
from .entity import ValetudoEntity, async_add_when_available
from .errors import ERROR_OPTIONS, error_key
from .event import event_type

STATUS_OPTIONS = ["error", "docked", "idle", "returning", "cleaning", "paused", "manual_control", "moving"]
# Valetudo's StatusStateAttribute.FLAG and DockStatusStateAttribute.VALUE
STATUS_FLAG_OPTIONS = ["none", "zone", "segment", "spot", "target", "resumable", "mapping"]
DOCK_STATUS_OPTIONS = ["error", "idle", "pause", "emptying", "cleaning", "drying"]
LAST_EVENT_OPTIONS = [*EVENT_TYPES.values(), EVENT_TYPE_OTHER, "none"]
# consumables Valetudo's robots report (type_subType): translated names; others keep a generated English name
KNOWN_CONSUMABLES = {
    "bin_dock", "brush_dock", "brush_main", "brush_secondary", "brush_side_left", "brush_side_right",
    "cleaning_sensor", "cleaning_wheel", "detergent_dock", "filter_dock", "filter_main", "filter_secondary",
    "mop_all", "mop_main",
    # no sub-type (Valetudo's default)
    "bin_none", "brush_none", "cleaning_none", "detergent_none", "filter_none", "mop_none",
}


def _one_of(options: list[str]) -> Callable[[Any], Any]:
    """ENUM sensors: a value unknown to this version (newer Valetudo) must not break the state write."""
    return lambda value: value if value in options else None


def _battery(d: ValetudoData) -> Any:
    attr = d.attribute("BatteryStateAttribute")
    return attr.get("level") if attr else None


def _status(d: ValetudoData) -> Any:
    # ENUM sensor: a status unknown to this version (newer Valetudo) must not break the state write
    value = d.status_value
    return value if value in STATUS_OPTIONS else None


def _status_flag(d: ValetudoData) -> Any:
    return _one_of(STATUS_FLAG_OPTIONS)((d.status or {}).get("flag"))


def _error_message(d: ValetudoData) -> str | None:
    status = d.status or {}
    if status.get("value") != "error":
        return None
    return ((status.get("error") or {}).get("message") or (status.get("metaData") or {}).get("error_description"))


def _error(d: ValetudoData) -> Any:
    if (d.status or {}).get("value") != "error":
        return "none"
    return error_key(_error_message(d))


def _error_attrs(d: ValetudoData) -> dict[str, Any]:
    """Valetudo's ValetudoRobotError, flattened so HA can translate the values."""
    error = ((d.status or {}).get("error") if (d.status or {}).get("value") == "error" else None) or {}
    severity = error.get("severity") or {}
    return {
        "message": _error_message(d),
        "vendor_error_code": error.get("vendorErrorCode"),
        "severity_kind": severity.get("kind"),
        "severity_level": severity.get("level"),
        "subsystem": error.get("subsystem"),
    }


def _dock_status(d: ValetudoData) -> Any:
    attr = d.attribute("DockStatusStateAttribute")
    return _one_of(DOCK_STATUS_OPTIONS)(attr.get("value")) if attr else None


def _last_event(d: ValetudoData) -> Any:
    return event_type(str(d.events[0].get("__class", ""))) if d.events else "none"


def _area_m2(value: Any) -> Any:
    return round(value / 10000, 2) if isinstance(value, (int, float)) else None


def _wifi_detail(key: str) -> Callable[[ValetudoData], Any]:
    return lambda d: ((d.wifi if isinstance(d.wifi, dict) else {}).get("details") or {}).get(key)


@dataclass(frozen=True, kw_only=True)
class ValetudoSensorDescription(SensorEntityDescription):
    value_fn: Callable[[ValetudoData], Any]
    exists_fn: Callable[[ValetudoCoordinator], bool] = lambda c: True
    attrs_fn: Callable[[ValetudoData], dict[str, Any]] | None = None


SENSORS: tuple[ValetudoSensorDescription, ...] = (
    ValetudoSensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_battery,
        attrs_fn=lambda d: {"flag": (d.attribute("BatteryStateAttribute") or {}).get("flag")},
        exists_fn=lambda c: bool(c.data and c.data.attribute("BatteryStateAttribute")),
    ),
    ValetudoSensorDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUS_OPTIONS,
        value_fn=_status,
    ),
    ValetudoSensorDescription(
        key="status_flag",
        translation_key="status_flag",
        device_class=SensorDeviceClass.ENUM,
        options=STATUS_FLAG_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_status_flag,
    ),
    ValetudoSensorDescription(
        key="error",
        translation_key="error",
        device_class=SensorDeviceClass.ENUM,
        options=ERROR_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_error,
        attrs_fn=_error_attrs,
    ),
    ValetudoSensorDescription(
        key="dock_status",
        translation_key="dock_status",
        device_class=SensorDeviceClass.ENUM,
        options=DOCK_STATUS_OPTIONS,
        value_fn=_dock_status,
        exists_fn=lambda c: bool(c.data and c.data.attribute("DockStatusStateAttribute")),
    ),
    ValetudoSensorDescription(
        key="current_clean_time",
        translation_key="current_clean_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.current_stats.get("time"),
        exists_fn=lambda c: c.has(CAP_CURRENT_STATS),
    ),
    ValetudoSensorDescription(
        key="current_clean_area",
        translation_key="current_clean_area",
        device_class=SensorDeviceClass.AREA,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _area_m2(d.current_stats.get("area")),
        exists_fn=lambda c: c.has(CAP_CURRENT_STATS),
    ),
    ValetudoSensorDescription(
        key="total_clean_time",
        translation_key="total_clean_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: d.total_stats.get("time"),
        exists_fn=lambda c: c.has(CAP_TOTAL_STATS),
    ),
    ValetudoSensorDescription(
        key="total_clean_area",
        translation_key="total_clean_area",
        device_class=SensorDeviceClass.AREA,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: _area_m2(d.total_stats.get("area")),
        exists_fn=lambda c: c.has(CAP_TOTAL_STATS),
    ),
    ValetudoSensorDescription(
        key="total_clean_count",
        translation_key="total_clean_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: d.total_stats.get("count"),
        exists_fn=lambda c: c.has(CAP_TOTAL_STATS),
    ),
    ValetudoSensorDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_wifi_detail("signal"),
        attrs_fn=lambda d: {
            k: v for k, v in ((d.wifi or {}).get("details") or {}).items() if k in ("bssid", "frequency", "upspeed")
        },
        exists_fn=lambda c: c.has(CAP_WIFI),
    ),
    ValetudoSensorDescription(
        key="wifi_ssid",
        translation_key="wifi_ssid",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_wifi_detail("ssid"),
        exists_fn=lambda c: c.has(CAP_WIFI),
    ),
    ValetudoSensorDescription(
        key="ip_address",
        translation_key="ip_address",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: next(iter(_wifi_detail("ips")(d) or []), None),
        exists_fn=lambda c: c.has(CAP_WIFI),
    ),
    ValetudoSensorDescription(
        key="map_segments",
        translation_key="map_segments",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: len(d.segments),
        attrs_fn=lambda d: {"segments": dict(d.segments)},
        exists_fn=lambda c: c.has(CAP_SEGMENTATION),
    ),
    # From Hypfer/hass-valetudo "augmentations": segment the robot is in, approximated from the map
    ValetudoSensorDescription(
        key="estimated_segment",
        translation_key="estimated_segment",
        value_fn=lambda d: (
            (d.segments.get(str(d.estimated_segment.get("id"))) or d.estimated_segment.get("name")
             or f"Segment {d.estimated_segment.get('id')}")
            if d.estimated_segment
            else None
        ),
        attrs_fn=lambda d: {"segment_id": (d.estimated_segment or {}).get("id")},
        exists_fn=lambda c: c.has(CAP_SEGMENTATION),
    ),
    ValetudoSensorDescription(
        key="last_event",
        translation_key="last_event",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        options=LAST_EVENT_OPTIONS,
        value_fn=_last_event,
        attrs_fn=lambda d: {
            "unprocessed": sum(1 for e in d.events if not e.get("processed")),
            "events": d.events[:10],
        },
    ),
)


def _consumable_name(c: dict[str, Any]) -> str:
    type_ = str(c.get("type", "")).replace("_", " ")
    sub = str(c.get("subType", "") or "").replace("_", " ")
    return (type_ if sub in ("", "none") else f"{sub} {type_}").capitalize()


# read-only: the coordinator fetches the data
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: ValetudoCoordinator = entry.runtime_data
    c = coordinator

    def candidates():
        # battery appears with its state attribute; consumables and dock components with the robot's answers
        for desc in SENSORS:
            if desc.exists_fn(c):
                yield desc.key, lambda desc=desc: ValetudoSensor(c, desc)
        if c.has(CAP_CONSUMABLES):
            for cons in c.data.consumables:
                yield f"consumable_{cons.get('type')}_{cons.get('subType')}", lambda cons=cons: ValetudoConsumableSensor(c, cons)
        # dock water tanks, dust bag, detergent: only those the robot's dock has
        components = set(c.supported_dock_components)
        components |= {a.get("type") for a in c.data.attributes_of("DockComponentStateAttribute")}
        for comp in sorted(x for x in components if x):
            yield f"dock_{comp}", lambda comp=comp: ValetudoDockComponentSensor(c, comp)

    async_add_when_available(entry, c, async_add_entities, candidates)


class ValetudoSensor(ValetudoEntity, SensorEntity):
    entity_description: ValetudoSensorDescription
    _unrecorded_attributes = frozenset({"events", "segments"})

    def __init__(self, coordinator: ValetudoCoordinator, description: ValetudoSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator.data) if fn else None


class ValetudoConsumableSensor(ValetudoEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ValetudoCoordinator, consumable: dict[str, Any]) -> None:
        self._type = consumable.get("type")
        self._sub_type = consumable.get("subType")
        super().__init__(coordinator, f"consumable_{self._type}_{self._sub_type}")
        if (key := f"{self._type}_{self._sub_type}") in KNOWN_CONSUMABLES:
            self._attr_translation_key = f"consumable_{key}"
        else:
            # added by a newer Valetudo: no translation key, so no icon from icons.json
            self._attr_name = _consumable_name(consumable)
            self._attr_icon = "mdi:progress-wrench"
        unit = (consumable.get("remaining") or {}).get("unit")
        if unit == "minutes":
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
            self._attr_suggested_unit_of_measurement = UnitOfTime.HOURS
        elif unit == "percent":
            self._attr_native_unit_of_measurement = PERCENTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT

    def _current(self) -> dict[str, Any] | None:
        for c in self.coordinator.data.consumables:
            if c.get("type") == self._type and c.get("subType") == self._sub_type:
                return c
        return None

    @property
    def native_value(self) -> Any:
        c = self._current()
        return (c.get("remaining") or {}).get("value") if c else None


DOCK_COMPONENT_STATES = ["ok", "missing", "empty", "full", "unknown"]
# icons of these in icons.json; a component added by a newer Valetudo gets a generic one
KNOWN_DOCK_COMPONENTS = frozenset({"water_tank_clean", "water_tank_dirty", "dustbag", "detergent"})


class ValetudoDockComponentSensor(ValetudoEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = DOCK_COMPONENT_STATES

    def __init__(self, coordinator: ValetudoCoordinator, component: str) -> None:
        super().__init__(coordinator, f"dock_{component}")
        self._component = component
        self._attr_translation_key = f"dock_{component}"
        if component not in KNOWN_DOCK_COMPONENTS:
            self._attr_icon = "mdi:home-import-outline"

    @property
    def native_value(self) -> str | None:
        attr = self.coordinator.data.attribute("DockComponentStateAttribute", self._component)
        value = attr.get("value") if attr else None
        return value if value in DOCK_COMPONENT_STATES else None
