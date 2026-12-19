"""binary_sensor, select, switch, number and button platforms."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import mock_restore_cache

from .conftest import eid, refresh

ICONS = json.loads((Path(__file__).parent.parent / "custom_components/valetudo_rest/icons.json").read_text())

CAP = "robot/capabilities/"


# ------------------------------------------------------------------ binary_sensor
async def test_attachments(hass: HomeAssistant, setup_entry, robot) -> None:
    mop = eid(hass, "binary_sensor", "attachment_mop")
    tank = eid(hass, "binary_sensor", "attachment_watertank")
    assert hass.states.get(mop).state == "off"
    assert hass.states.get(tank).state == "on"
    robot.set_attachment("mop", True)
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(mop).state == "on"


async def test_problem(hass: HomeAssistant, setup_entry, robot) -> None:
    problem = eid(hass, "binary_sensor", "problem")
    assert hass.states.get(problem).state == "off"
    robot.set_status("error")
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(problem).state == "on"


# ------------------------------------------------------------------ preset selects
@pytest.mark.parametrize(
    ("key", "path", "option", "icon"),
    [
        ("fan_speed", "FanSpeedControlCapability/preset", "low", "valetudo:fan-low"),
        ("water_grade", "WaterUsageControlCapability/preset", "high", "valetudo:water-high"),
        ("operation_mode", "OperationModeControlCapability/preset", "vacuum_and_mop", "valetudo:mode-vacuum-and-mop"),
    ],
)
async def test_preset_select(hass: HomeAssistant, setup_entry, robot, key, path, option, icon) -> None:
    entity_id = eid(hass, "select", key)
    await hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True)
    await hass.async_block_till_done()
    assert robot.puts_to(path) == [{"name": option}]
    state = hass.states.get(entity_id)
    assert state.state == option
    # Valetudo's preset icon (icons.json takes only mdi icons)
    assert state.attributes["icon"] == icon


async def test_preset_select_unknown_value_from_robot(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.set_preset("fan_speed", "custom")
    await refresh(hass, setup_entry, full=False)
    state = hass.states.get(eid(hass, "select", "fan_speed"))
    assert state.state == "unknown"
    # no Valetudo icon for it: the frontend shows the mdi default from icons.json
    assert "icon" not in state.attributes
    assert ICONS["entity"]["select"]["fan_speed"]["default"] == "mdi:fan"


# ------------------------------------------------------------------ room select + button
async def test_room_select_and_clean_button(hass: HomeAssistant, setup_entry, robot) -> None:
    select = eid(hass, "select", "room_select")
    state = hass.states.get(select)
    # segment 2 has no name -> generic label
    assert state.attributes["options"] == ["Küche", "Segment 2"]
    assert state.state == "Küche"
    await hass.services.async_call("select", "select_option", {"entity_id": select, "option": "Segment 2"}, blocking=True)
    assert hass.states.get(select).attributes["selected_room_id"] == "2"
    assert robot.puts == []  # selecting does not start cleaning

    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "clean_selected_room")}, blocking=True)
    assert robot.puts_to("MapSegmentationCapability") == [{"action": "start_segment_action", "segment_ids": ["2"], "iterations": 1}]


async def test_room_select_duplicate_names(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.segments = [{"id": "1", "name": "Bad"}, {"id": "2", "name": "Bad"}, {"id": "10", "name": "Flur"}]
    await refresh(hass, setup_entry)
    state = hass.states.get(eid(hass, "select", "room_select"))
    # numeric ordering, unique labels
    assert state.attributes["options"] == ["Bad (1)", "Bad (2)", "Flur"]


async def test_room_select_selected_room_disappears(hass: HomeAssistant, setup_entry, robot) -> None:
    select = eid(hass, "select", "room_select")
    await hass.services.async_call("select", "select_option", {"entity_id": select, "option": "Segment 2"}, blocking=True)
    robot.segments = [{"id": "1", "name": "Küche"}]
    await refresh(hass, setup_entry)
    assert hass.states.get(select).state == "Küche"


async def test_room_select_unavailable_without_rooms(hass: HomeAssistant, setup_entry, robot) -> None:
    """A map without rooms (not segmented yet, or reset): unavailable instead of an empty dropdown showing 'unknown'."""
    select, button = eid(hass, "select", "room_select"), eid(hass, "button", "clean_selected_room")
    robot.segments = []
    await refresh(hass, setup_entry)
    assert hass.states.get(select).state == "unavailable"
    assert hass.states.get(button).state == "unavailable"
    robot.segments = [{"id": "3", "name": "Flur"}]
    await refresh(hass, setup_entry)
    assert hass.states.get(select).state == "Flur"
    assert hass.states.get(button).state != "unavailable"


async def test_room_select_restores_selection(hass: HomeAssistant, host, robot) -> None:
    from homeassistant.const import CONF_HOST
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.valetudo_rest.const import DOMAIN

    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options={"use_sse": False}, title="Robo")
    entry.add_to_hass(hass)
    # pre-register the entity id so the restore cache matches
    er.async_get(hass).async_get_or_create(
        "select", DOMAIN, "FakeRobot123_room_select", config_entry=entry, suggested_object_id="robo_room"
    )
    mock_restore_cache(hass, [State("select.robo_room", "Segment 2", {"selected_room_id": "2"})])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("select.robo_room").state == "Segment 2"
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ switches
async def test_toggle_switches(hass: HomeAssistant, setup_entry, robot) -> None:
    carpet = eid(hass, "switch", "carpet_mode")
    lock = eid(hass, "switch", "key_lock")
    assert hass.states.get(carpet).state == "on"
    assert hass.states.get(lock).state == "off"
    await hass.services.async_call("switch", "turn_off", {"entity_id": carpet}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {"entity_id": lock}, blocking=True)
    assert robot.puts_to("CarpetModeControlCapability") == [{"action": "disable"}]
    assert robot.puts_to("KeyLockCapability") == [{"action": "enable"}]
    assert hass.states.get(carpet).state == "off"
    assert hass.states.get(lock).state == "on"
    # the robot really changed: survives a full refresh
    await refresh(hass, setup_entry)
    assert hass.states.get(carpet).state == "off"


async def test_mode_capability_is_no_switch(hass: HomeAssistant, setup_entry) -> None:
    assert er.async_get(hass).async_get_entity_id("switch", "valetudo_rest", "FakeRobot123_mop_twist") is None


async def test_dnd_switch(hass: HomeAssistant, kolkata, setup_entry, robot) -> None:
    dnd = eid(hass, "switch", "do_not_disturb")
    state = hass.states.get(dnd)
    assert state.state == "on"
    # Valetudo stores UTC (22:00-07:30); shown in HA's time zone (UTC+5:30)
    assert state.attributes["start"] == "03:30"
    assert state.attributes["end"] == "13:00"
    await hass.services.async_call("switch", "turn_off", {"entity_id": dnd}, blocking=True)
    assert robot.puts_to("DoNotDisturbCapability") == [
        {"enabled": False, "start": {"hour": 22, "minute": 0}, "end": {"hour": 7, "minute": 30}}
    ]
    assert hass.states.get(dnd).state == "off"


async def test_switch_error_keeps_state(hass: HomeAssistant, setup_entry, robot) -> None:
    carpet = eid(hass, "switch", "carpet_mode")
    robot.fail_paths.add(CAP + "CarpetModeControlCapability")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_off", {"entity_id": carpet}, blocking=True)
    assert hass.states.get(carpet).state == "on"


# ------------------------------------------------------------------ number
async def test_volume(hass: HomeAssistant, setup_entry, robot) -> None:
    volume = eid(hass, "number", "speaker_volume")
    assert hass.states.get(volume).state == "70"
    await hass.services.async_call("number", "set_value", {"entity_id": volume, "value": 35}, blocking=True)
    assert robot.puts_to("SpeakerVolumeControlCapability") == [{"action": "set_volume", "value": 35}]
    assert hass.states.get(volume).state == "35"


# ------------------------------------------------------------------ buttons
@pytest.mark.parametrize(
    ("key", "path", "body"),
    [
        ("locate", "LocateCapability", {"action": "locate"}),
        ("speaker_test", "SpeakerTestCapability", {"action": "play_test_sound"}),
        ("auto_empty", "AutoEmptyDockManualTriggerCapability", {"action": "trigger"}),
        ("mop_dock_clean", "MopDockCleanManualTriggerCapability", {"action": "start"}),
        ("mop_dock_dry", "MopDockDryManualTriggerCapability", {"action": "start"}),
    ],
)
async def test_action_buttons(hass: HomeAssistant, setup_entry, robot, key, path, body) -> None:
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", key)}, blocking=True)
    assert robot.puts_to(path) == [body]


@pytest.mark.parametrize(
    ("key", "path"),
    [
        ("consumable_reset_brush_main", "ConsumableMonitoringCapability/brush/main"),
        # subType "none" -> /{type} only
        ("consumable_reset_filter_none", "ConsumableMonitoringCapability/filter"),
    ],
)
async def test_consumable_reset(hass: HomeAssistant, setup_entry, robot, key, path) -> None:
    registry = er.async_get(hass)
    entity_id = eid(hass, "button", key)
    assert registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
    assert robot.puts == [(CAP + path, {"action": "reset"})]
