"""Vacuum entity: state mapping, commands, send_command."""

from __future__ import annotations

import pytest
from homeassistant.components.vacuum import VacuumEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import eid, refresh

CAP = "robot/capabilities/"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("docked", "docked"),
        ("idle", "idle"),
        ("cleaning", "cleaning"),
        ("moving", "cleaning"),
        ("manual_control", "cleaning"),
        ("returning", "returning"),
        ("paused", "paused"),
        ("error", "error"),
    ],
)
async def test_state_mapping(hass: HomeAssistant, setup_entry, robot, status, expected) -> None:
    robot.set_status(status)
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).state == expected


async def test_attributes_and_features(hass: HomeAssistant, setup_entry, robot) -> None:
    state = hass.states.get(eid(hass, "vacuum", "vacuum"))
    assert state.attributes["fan_speed"] == "high"
    assert state.attributes["fan_speed_list"] == ["low", "medium", "high", "max"]
    assert state.attributes["status_flag"] == "none"
    features = state.attributes["supported_features"]
    for f in (
        VacuumEntityFeature.START,
        VacuumEntityFeature.STOP,
        VacuumEntityFeature.PAUSE,
        VacuumEntityFeature.RETURN_HOME,
        VacuumEntityFeature.LOCATE,
        VacuumEntityFeature.FAN_SPEED,
        VacuumEntityFeature.SEND_COMMAND,
    ):
        assert features & f


async def test_error_attribute(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.set_status("error", error={"severity": {"kind": "permanent"}, "subsystem": "motors", "message": "Wheel stuck"})
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).attributes["error"] == "Wheel stuck"


@pytest.mark.parametrize(
    ("service", "action", "state"),
    [("start", "start", "cleaning"), ("stop", "stop", "idle"), ("pause", "pause", "paused"), ("return_to_base", "home", "returning")],
)
async def test_basic_control(hass: HomeAssistant, setup_entry, robot, service, action, state) -> None:
    entity_id = eid(hass, "vacuum", "vacuum")
    await hass.services.async_call("vacuum", service, {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()
    assert robot.puts_to("BasicControlCapability") == [{"action": action}]
    # the integration refreshes after a command
    assert hass.states.get(entity_id).state == state


async def test_locate(hass: HomeAssistant, setup_entry, robot) -> None:
    await hass.services.async_call("vacuum", "locate", {"entity_id": eid(hass, "vacuum", "vacuum")}, blocking=True)
    assert robot.puts_to("LocateCapability") == [{"action": "locate"}]


async def test_set_fan_speed(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "vacuum", "vacuum")
    await hass.services.async_call("vacuum", "set_fan_speed", {"entity_id": entity_id, "fan_speed": "max"}, blocking=True)
    await hass.async_block_till_done()
    assert robot.puts_to("FanSpeedControlCapability/preset") == [{"name": "max"}]
    assert hass.states.get(entity_id).attributes["fan_speed"] == "max"


async def test_set_unknown_fan_speed(hass: HomeAssistant, setup_entry, robot) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "vacuum", "set_fan_speed", {"entity_id": eid(hass, "vacuum", "vacuum"), "fan_speed": "warp"}, blocking=True
        )
    assert robot.puts == []


async def test_robot_rejects_command(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.fail_paths.add(CAP + "BasicControlCapability")
    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await hass.services.async_call("vacuum", "start", {"entity_id": eid(hass, "vacuum", "vacuum")}, blocking=True)


async def _send(hass, command, params=None):
    data = {"entity_id": eid(hass, "vacuum", "vacuum"), "command": command}
    if params is not None:
        data["params"] = params
    await hass.services.async_call("vacuum", "send_command", data, blocking=True)


async def test_send_segment_cleanup(hass: HomeAssistant, setup_entry, robot) -> None:
    await _send(hass, "segment_cleanup", {"segment_ids": [1, "2"], "iterations": 2, "customOrder": True})
    assert robot.puts_to("MapSegmentationCapability") == [
        {"action": "start_segment_action", "segment_ids": ["1", "2"], "iterations": 2, "customOrder": True}
    ]


async def test_send_segment_cleanup_without_ids(hass: HomeAssistant, setup_entry, robot) -> None:
    with pytest.raises(ServiceValidationError):
        await _send(hass, "segment_cleanup", {"iterations": 2})
    assert robot.puts == []


async def test_send_zoned_cleanup(hass: HomeAssistant, setup_entry, robot) -> None:
    zone = {"points": {"pA": {"x": 0, "y": 0}, "pB": {"x": 10, "y": 0}, "pC": {"x": 10, "y": 10}, "pD": {"x": 0, "y": 10}}}
    await _send(hass, "zoned_cleanup", {"zones": [zone], "iterations": 1})
    assert robot.puts_to("ZoneCleaningCapability") == [{"action": "clean", "zones": [zone], "iterations": 1}]


async def test_send_go_to(hass: HomeAssistant, setup_entry, robot) -> None:
    await _send(hass, "go_to", {"coordinates": {"x": 100, "y": 200}})
    assert robot.puts_to("GoToLocationCapability") == [{"action": "goto", "coordinates": {"x": 100, "y": 200}}]


async def test_send_go_to_converts_coordinates(hass: HomeAssistant, setup_entry, robot) -> None:
    """Valetudo only takes JSON numbers: text from a template or a quoted value is converted, x/y may sit in params."""
    await _send(hass, "go_to", {"coordinates": {"x": "3275", "y": "3637.5"}})
    await _send(hass, "go_to", {"x": 3275.0, "y": 3637})
    assert robot.puts_to("GoToLocationCapability") == [
        {"action": "goto", "coordinates": {"x": 3275, "y": 3637.5}},
        {"action": "goto", "coordinates": {"x": 3275, "y": 3637}},
    ]


@pytest.mark.parametrize(
    "params", [{}, {"coordinates": {"x": 1}}, {"coordinates": {"x": "vorne", "y": 2}}, {"x": True, "y": 2}, {"coordinates": "1,2"}]
)
async def test_send_go_to_invalid(hass: HomeAssistant, setup_entry, robot, params) -> None:
    with pytest.raises(ServiceValidationError, match="Invalid coordinates"):
        await _send(hass, "go_to", params)
    assert robot.puts_to("GoToLocationCapability") == []


async def test_send_zoned_cleanup_converts_points(hass: HomeAssistant, setup_entry, robot) -> None:
    points = {"pA": {"x": "0", "y": 0}, "pB": {"x": 10, "y": "0"}, "pC": {"x": 10.0, "y": 10}, "pD": {"x": 0, "y": 10}}
    await _send(hass, "zoned_cleanup", {"zones": [{"points": points}]})
    sent = robot.puts_to("ZoneCleaningCapability")[0]["zones"][0]["points"]
    assert sent == {"pA": {"x": 0, "y": 0}, "pB": {"x": 10, "y": 0}, "pC": {"x": 10, "y": 10}, "pD": {"x": 0, "y": 10}}
    with pytest.raises(ServiceValidationError, match="Invalid coordinates"):
        await _send(hass, "zoned_cleanup", {"zones": [{"points": {**points, "pD": {"x": 0}}}]})


async def test_send_raw_capability(hass: HomeAssistant, setup_entry, robot) -> None:
    await _send(hass, "MappingPassCapability", {"action": "start_mapping"})
    assert robot.puts_to("MappingPassCapability") == [{"action": "start_mapping"}]


async def test_send_unsupported_capability(hass: HomeAssistant, setup_entry, robot) -> None:
    with pytest.raises(ServiceValidationError):
        await _send(hass, "WarpDriveCapability", {})
    assert robot.puts == []


async def test_send_unknown_command(hass: HomeAssistant, setup_entry, robot) -> None:
    with pytest.raises(HomeAssistantError, match="Unknown command"):
        await _send(hass, "dance")
