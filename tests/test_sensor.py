"""Sensor values and attributes."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.valetudo_rest.coordinator import ValetudoData
from custom_components.valetudo_rest.sensor import _area_m2, _consumable_name, _error

from .conftest import eid, refresh


def s(hass, key):
    return hass.states.get(eid(hass, "sensor", key))


async def test_values(hass: HomeAssistant, setup_entry, robot) -> None:
    assert s(hass, "battery").state == "87"
    assert s(hass, "battery").attributes["flag"] == "charging"
    assert s(hass, "status").state == "docked"
    assert s(hass, "status_flag").state == "none"
    assert s(hass, "error").state == "none"
    # 1500 s shown in minutes, 260000 cm² -> 26 m²
    assert float(s(hass, "current_clean_time").state) == 25
    assert float(s(hass, "current_clean_area").state) == 26
    assert float(s(hass, "total_clean_time").state) == 2  # 7200 s -> 2 h
    assert float(s(hass, "total_clean_area").state) == 57
    assert s(hass, "total_clean_count").state == "4"
    assert s(hass, "wifi_signal").state == "-58"
    assert s(hass, "wifi_signal").attributes["frequency"] == "2.4ghz"
    assert s(hass, "wifi_ssid").state == "TestNet"
    assert s(hass, "map_segments").state == "2"
    # segment 2 has no name in the capability -> "" (label falls back elsewhere)
    assert s(hass, "map_segments").attributes["segments"] == {"1": "Küche", "2": ""}


async def test_ip_sensor_disabled_by_default(hass: HomeAssistant, setup_entry) -> None:
    from homeassistant.helpers import entity_registry as er

    entry = er.async_get(hass).async_get(eid(hass, "sensor", "ip_address"))
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_consumables(hass: HomeAssistant, setup_entry, robot) -> None:
    brush = s(hass, "consumable_brush_main")
    assert float(brush.state) == 10  # 600 min -> 10 h
    assert brush.attributes["unit_of_measurement"] == "h"
    assert brush.attributes["friendly_name"] == "Robo Main brush"
    filt = s(hass, "consumable_filter_none")
    assert filt.state == "80"
    assert filt.attributes["unit_of_measurement"] == "%"
    assert filt.attributes["friendly_name"] == "Robo Filter"


async def test_estimated_segment(hass: HomeAssistant, setup_entry, robot) -> None:
    state = s(hass, "estimated_segment")
    assert state.state == "Küche"
    assert state.attributes["segment_id"] == "1"


async def test_last_event(hass: HomeAssistant, setup_entry, robot) -> None:
    state = s(hass, "last_event")
    assert state.state == "dust_bin_full"
    assert state.attributes["unprocessed"] == 1
    assert [e["id"] for e in state.attributes["events"]] == ["e1", "e0"]  # newest first
    robot.events = {}  # the API may also answer with an object keyed by id
    await refresh(hass, setup_entry, full=False)
    assert s(hass, "last_event").state == "none"


async def test_error_sensor_on_error(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.set_status("error", error={
        "severity": {"kind": "permanent", "level": "error"},
        "subsystem": "attachments",
        "message": "Dustbin missing",
        "vendorErrorCode": "15",
    })
    await refresh(hass, setup_entry, full=False)
    state = s(hass, "error")
    assert state.state == "dustbin_missing"
    assert state.attributes["options"][:3] == ["2_in_1_dust_bin_water_tank_not_installed", "3_3v_rail_abnormal", "accelerometer_sensor_error"]
    assert {k: state.attributes[k] for k in ("message", "vendor_error_code", "severity_kind", "severity_level", "subsystem")} == {
        "message": "Dustbin missing",
        "vendor_error_code": "15",
        "severity_kind": "permanent",
        "severity_level": "error",
        "subsystem": "attachments",
    }
    assert s(hass, "status").state == "error"
    # a message of a newer Valetudo: "unknown", the English text stays in the attribute
    robot.set_status("error", error={"message": "Laser shark detected", "vendorErrorCode": "99"})
    await refresh(hass, setup_entry, full=False)
    assert s(hass, "error").state == "unknown"
    assert s(hass, "error").attributes["message"] == "Laser shark detected"
    # back to normal: no stale attributes
    robot.set_status("docked", error=None)
    await refresh(hass, setup_entry, full=False)
    assert s(hass, "error").state == "none"
    assert s(hass, "error").attributes["message"] is None


async def test_dock_status_only_when_reported(hass: HomeAssistant, host, robot) -> None:
    from homeassistant.const import CONF_HOST
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.valetudo_rest.const import DOMAIN

    robot.attributes.append({"__class": "DockStatusStateAttribute", "value": "drying", "metaData": {}})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options={"use_sse": False}, title="Robo")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "FakeRobot123_dock_status")
    assert hass.states.get(entity_id).state == "drying"
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ helpers
@pytest.mark.parametrize(
    ("consumable", "name"),
    [
        ({"type": "brush", "subType": "main"}, "Main brush"),
        ({"type": "brush", "subType": "side_right"}, "Side right brush"),
        ({"type": "filter", "subType": "none"}, "Filter"),
        ({"type": "filter"}, "Filter"),
        ({"type": "cleaning", "subType": "sensor"}, "Sensor cleaning"),
        ({"type": "mop_pad", "subType": ""}, "Mop pad"),
    ],
)
def test_consumable_name(consumable, name) -> None:
    assert _consumable_name(consumable) == name


def test_error_helper() -> None:
    def data(status):
        return ValetudoData(attributes=[{"__class": "StatusStateAttribute", **status}])

    assert _error(data({"value": "docked"})) == "none"
    assert _error(data({"value": "error", "error": {"message": "Main brush jammed"}})) == "main_brush_jammed"
    assert _error(data({"value": "error", "error": {"message": " Low battery "}})) == "low_battery"
    assert _error(data({"value": "error", "error": {"message": "Internal error 42"}})) == "internal_error"
    assert _error(data({"value": "error", "error": {"message": "Unknown error 1337"}})) == "unknown"
    assert _error(data({"value": "error", "error": {"message": "No error"}})) == "none"
    assert _error(data({"value": "error", "error": {"message": "x"}})) == "unknown"
    # older Valetudo: description in metaData
    assert _error(data({"value": "error", "metaData": {"error_description": "Dustbin full"}})) == "dustbin_full"
    assert _error(data({"value": "error"})) == "unknown"


def test_area_helper() -> None:
    assert _area_m2(260000) == 26
    assert _area_m2(None) is None
    assert _area_m2("x") is None
