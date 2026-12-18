"""Error and edge paths: partial static data, odd robot answers, SSE stream ends, updater timeouts."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN

from .conftest import eid, refresh, robot_device, settle

CAP = "robot/capabilities/"


async def _setup(hass, host, options=None) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options=options or {"use_sse": False}, title="Robo")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    return entry


async def _wait(predicate, timeout: float = 5) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


# ------------------------------------------------------------------ static data
async def test_optional_static_endpoints_may_fail(hass: HomeAssistant, host, robot) -> None:
    robot.fail_paths |= {
        "robot/properties",
        CAP + "FanSpeedControlCapability/presets",
        CAP + "MapSegmentationCapability/properties",
    }
    entry = await _setup(hass, host)
    assert robot_device(hass, entry).hw_version is None
    registry = er.async_get(hass)
    # no presets -> no fan select and no fan speed on the vacuum, the rest works
    assert registry.async_get_entity_id("select", DOMAIN, "FakeRobot123_fan_speed") is None
    assert "fan_speed_list" not in hass.states.get(eid(hass, "vacuum", "vacuum")).attributes
    assert entry.runtime_data.segmentation_props == {}
    await hass.config_entries.async_unload(entry.entry_id)


async def test_robot_without_optional_capabilities(hass: HomeAssistant, host, robot) -> None:
    robot.capabilities = ["BasicControlCapability"]
    entry = await _setup(hass, host)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    domains = sorted({e.domain for e in entities})
    # switch: the fake robot's two Valetudo timers (timers are not a capability, every Valetudo has them)
    assert domains == ["binary_sensor", "camera", "event", "sensor", "switch", "update", "vacuum"]
    device = robot_device(hass, entry)
    with pytest.raises(ServiceValidationError, match="does not support"):
        await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id, "room_id": "1"}, blocking=True)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unparseable_mac_is_ignored(hass: HomeAssistant, host) -> None:
    hass.states.async_set("device_tracker.robot", "home", {"ip": "127.0.0.1", "mac": "not-a-mac"})
    entry = await _setup(hass, host)
    assert not robot_device(hass, entry).connections
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ odd values
async def test_unknown_status_value(hass: HomeAssistant, setup_entry, robot) -> None:
    """A status a future Valetudo adds must not break the enum sensor."""
    robot.set_status("teleporting")
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).state == "idle"
    assert hass.states.get(eid(hass, "sensor", "status")).state == "unknown"


async def test_no_status_attribute(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.attributes = [a for a in robot.attributes if a["__class"] != "StatusStateAttribute"]
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).state == "unknown"
    assert hass.states.get(eid(hass, "binary_sensor", "problem")).state == "unknown"


async def test_consumable_disappears(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.consumables = []
    await refresh(hass, setup_entry)
    assert hass.states.get(eid(hass, "sensor", "consumable_brush_main")).state == "unknown"


async def test_dnd_turn_on(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.dnd["enabled"] = False
    await refresh(hass, setup_entry)
    dnd = eid(hass, "switch", "do_not_disturb")
    assert hass.states.get(dnd).state == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": dnd}, blocking=True)
    assert robot.puts_to("DoNotDisturbCapability")[0]["enabled"] is True
    assert hass.states.get(dnd).state == "on"


async def test_segment_estimation_failure_is_harmless(hass: HomeAssistant, setup_entry, robot) -> None:
    from .fake_valetudo import MAPS

    with patch("custom_components.valetudo_rest.coordinator.approximate_segment", side_effect=RuntimeError):
        robot.map = MAPS["in_bath"]
        await refresh(hass, setup_entry, full=False)
    # previous estimate stays, entity still works
    assert hass.states.get(eid(hass, "sensor", "estimated_segment")).state == "Küche"


# ------------------------------------------------------------------ services error paths
async def test_service_robot_error(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.fail_paths.add(CAP + "MapSegmentationCapability")
    device = robot_device(hass, setup_entry)
    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id, "room_id": "1"}, blocking=True)


async def test_extract_map_camera_failure(hass: HomeAssistant, setup_entry) -> None:
    with (
        patch("custom_components.valetudo_rest.services.camera.async_get_image", side_effect=HomeAssistantError("gone")),
        pytest.raises(ServiceValidationError, match="Failed to fetch"),
    ):
        await hass.services.async_call(DOMAIN, "extract_map_data", {"entity_id": "camera.x"}, blocking=True, return_response=True)


async def test_extract_map_not_yet_available(hass: HomeAssistant, setup_entry) -> None:
    setup_entry.runtime_data.data.map = None
    device = robot_device(hass, setup_entry)
    with pytest.raises(ServiceValidationError, match="No map"):
        await hass.services.async_call(DOMAIN, "extract_map_data", {"device_id": device.id}, blocking=True, return_response=True)


# ------------------------------------------------------------------ SSE stream lifecycle
async def test_sse_stream_closed_by_robot_reconnects(hass: HomeAssistant, host, robot) -> None:
    entry = await _setup(hass, host, {"use_sse": True})
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    await robot.drop_sse()  # robot ends the stream cleanly (e.g. restart of Valetudo)
    await _wait(lambda: robot.sse_clients("attributes") == 0)
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    robot.set_status("cleaning")
    await robot.push("attributes")
    await _wait(lambda: hass.states.get(eid(hass, "vacuum", "vacuum")).state == "cleaning")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_sse_non_json_payload_ignored(hass: HomeAssistant, host, robot) -> None:
    entry = await _setup(hass, host, {"use_sse": True})
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    queue = robot._sse_queues["attributes"][0]
    # the fake JSON-encodes payloads; a str becomes a JSON string -> valid JSON but not a list
    await queue.put(("StateAttributesUpdated", "not-json-attributes"))
    robot.set_status("paused")
    await robot.push("attributes")
    await _wait(lambda: hass.states.get(eid(hass, "vacuum", "vacuum")).state == "paused")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_sse_unexpected_error_keeps_loop_alive(hass: HomeAssistant, host, robot) -> None:
    entry = await _setup(hass, host, {"use_sse": True})
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    coordinator = entry.runtime_data
    original = coordinator._apply_push
    calls = {"n": 0}

    def flaky(kind, payload):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("bug")
        return original(kind, payload)

    with patch.object(coordinator, "_apply_push", side_effect=flaky):
        await robot.push("attributes")
        robot.set_status("returning")
        await _wait(lambda: hass.states.get(eid(hass, "vacuum", "vacuum")).state == "returning")
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ updater edge paths
async def test_update_waits_while_busy(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater_script = [
        {"__class": "ValetudoUpdaterIdleState", "busy": True},
        {"__class": "ValetudoUpdaterIdleState", "busy": True},
        {"__class": "ValetudoUpdaterApplyPendingState", "busy": False, "version": "2026.12.0"},
    ]
    robot.updater = {"__class": "ValetudoUpdaterApplyPendingState", "busy": False}
    await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)
    assert [b["action"] for b in robot.puts_to("updater")] == ["apply"]


async def test_update_timeout(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater = {"__class": "ValetudoUpdaterDownloadingState", "busy": True}
    with (
        patch("custom_components.valetudo_rest.update.TIMEOUT_DOWNLOAD", 0.05),
        pytest.raises(HomeAssistantError, match="timed out"),
    ):
        await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)


async def test_update_unexpected_state(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater = {"__class": "ValetudoUpdaterSomethingNewState", "busy": False}
    with pytest.raises(HomeAssistantError, match="Unexpected updater state"):
        await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)


async def test_update_robot_unreachable_during_install(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.fail_paths.add("updater/state")
    with pytest.raises(HomeAssistantError, match="update failed"):
        await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)
    assert hass.states.get(eid(hass, "update", "firmware")).attributes["in_progress"] is False


async def test_update_github_http_error_and_ttl(hass: HomeAssistant, setup_entry, robot, robot_server) -> None:
    entity_id = eid(hass, "update", "firmware")
    entity = hass.data["entity_components"]["update"].get_entity(entity_id)
    with patch(
        "custom_components.valetudo_rest.update.VALETUDO_LATEST_RELEASE_API", str(robot_server.make_url("/missing"))
    ):
        entity._gh_release = None
        await entity._async_fetch_github(force=True)
    assert entity._gh_release is None
    # after the TTL a coordinator update triggers a new fetch
    entity._gh_fetched = -10**9
    await refresh(hass, setup_entry, full=False)
    await hass.async_block_till_done()
    assert entity._gh_release["tag_name"] == "2026.12.0"
