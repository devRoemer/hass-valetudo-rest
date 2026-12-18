"""Live push (SSE) end to end, and the firmware update entity."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN

from .conftest import eid, refresh, settle
from .fake_valetudo import MAPS


async def _wait(predicate, timeout: float = 3) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


# ------------------------------------------------------------------ SSE
@pytest.fixture
def entry_options() -> dict:
    return {"use_sse": True}


async def test_sse_pushes_attributes(hass: HomeAssistant, setup_entry, robot) -> None:
    await _wait(lambda: robot.sse_clients("attributes") == 1 and robot.sse_clients("map") == 1)
    vacuum = eid(hass, "vacuum", "vacuum")
    gets_before = len(robot.gets)
    robot.set_status("cleaning")
    robot.set_attachment("mop", True)
    await robot.push("attributes")
    await _wait(lambda: hass.states.get(vacuum).state == "cleaning")
    assert hass.states.get(eid(hass, "binary_sensor", "attachment_mop")).state == "on"
    assert len(robot.gets) == gets_before  # came via push, not via a poll
    assert setup_entry.runtime_data.sse_connected["attributes"] is True


async def test_sse_pushes_map(hass: HomeAssistant, setup_entry, robot) -> None:
    await _wait(lambda: robot.sse_clients("map") == 1)
    cam = eid(hass, "camera", "map")
    segment = eid(hass, "sensor", "estimated_segment")
    assert hass.states.get(segment).state == "Küche"
    await robot.push("map", MAPS["in_bath"])
    await _wait(lambda: hass.states.get(cam).attributes.get("nonce") == "n2")
    await settle(hass, setup_entry)
    # map segment 2 is unnamed in the capability -> name from the map layer
    assert hass.states.get(segment).state == "Bad"
    # with map SSE up, the poll no longer fetches the map
    robot.gets.clear()
    await refresh(hass, setup_entry, full=False)
    assert "robot/state/map" not in robot.gets


async def test_sse_ignores_garbage(hass: HomeAssistant, setup_entry, robot) -> None:
    await _wait(lambda: robot.sse_clients("map") == 1)
    await robot.push("map", {"not": "a map"})
    await asyncio.sleep(0.1)
    assert setup_entry.runtime_data.data.map["metaData"]["nonce"] == "n1"


async def test_map_not_polled_while_stream_open_without_changes(hass: HomeAssistant, setup_entry, robot) -> None:
    """Docked robot: the map stream is open but sends nothing. The poll must not fetch the map anyway."""
    await _wait(lambda: robot.sse_clients("map") == 1)
    await _wait(lambda: setup_entry.runtime_data.sse_connected["map"])
    robot.gets.clear()
    await refresh(hass, setup_entry, full=False)
    assert "robot/state/map" not in robot.gets
    # stream lost -> polling takes over again
    robot.offline = True
    await robot.drop_sse()
    await _wait(lambda: not setup_entry.runtime_data.sse_connected["map"])
    robot.offline = False
    robot.gets.clear()
    await refresh(hass, setup_entry, full=False)
    assert "robot/state/map" in robot.gets


async def test_sse_reconnects_and_polls_meanwhile(hass: HomeAssistant, setup_entry, robot) -> None:
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    vacuum = eid(hass, "vacuum", "vacuum")
    robot.offline = True
    await robot.drop_sse()  # connection lost; reconnects fail while offline
    await asyncio.sleep(0.2)
    robot.set_status("returning")  # changes while the stream is down
    robot.offline = False
    # on reconnect the current state is fetched once, no push and no 30 s poll needed
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    await _wait(lambda: hass.states.get(vacuum).state == "returning")
    robot.set_status("docked")
    await robot.push("attributes")
    await _wait(lambda: hass.states.get(vacuum).state == "docked")


async def test_sse_fallback_poll_while_stream_refused(hass: HomeAssistant, setup_entry, robot) -> None:
    """Robot answers the API but refuses the SSE endpoint: state still arrives via the fallback poll."""
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    vacuum = eid(hass, "vacuum", "vacuum")
    original = robot._check_auth

    def refuse_sse(request):
        if request.path.endswith("/sse"):
            from aiohttp import web

            return web.Response(status=500)
        return original(request)

    robot._check_auth = refuse_sse
    await robot.drop_sse()
    robot.set_status("paused")
    await _wait(lambda: hass.states.get(vacuum).state == "paused")
    assert setup_entry.runtime_data.sse_connected["attributes"] is False
    robot._check_auth = original


async def test_sse_stops_on_unload(hass: HomeAssistant, setup_entry, robot) -> None:
    await _wait(lambda: robot.sse_clients("attributes") == 1)
    await hass.config_entries.async_unload(setup_entry.entry_id)
    await _wait(lambda: robot.sse_clients("attributes") == 0 and robot.sse_clients("map") == 0)




# ------------------------------------------------------------------ dead streams, outages (2026-12-18)
async def test_keepalive_keeps_a_quiet_stream_open(hass: HomeAssistant, host, robot) -> None:
    """A docked robot sends no data for hours, only keep-alives: the stream must stay up."""
    robot.keepalive = 0.05
    with patch("custom_components.valetudo_rest.coordinator.SSE_READ_TIMEOUT", 0.3):
        entry = await _setup_with_sse(hass, host)
        await _wait(lambda: robot.sse_connects["map"] == 1 and entry.runtime_data.sse_connected["map"])
        await asyncio.sleep(1)
        assert robot.sse_connects["map"] == 1
        assert entry.runtime_data.sse_connected["map"] is True
        await hass.config_entries.async_unload(entry.entry_id)


async def test_silent_dead_stream_is_replaced_and_map_resynced(hass: HomeAssistant, host, robot) -> None:
    """Robot left Wi-Fi without closing the connection: no keep-alives -> reconnect and fetch the map."""
    robot.keepalive = None
    with patch("custom_components.valetudo_rest.coordinator.SSE_READ_TIMEOUT", 0.3):
        entry = await _setup_with_sse(hass, host)
        await _wait(lambda: robot.sse_connects["map"] >= 1)
        connects = robot.sse_connects["map"]
        # a map change the dead stream never delivers
        robot.map = json.loads(json.dumps(MAPS["in_bath"]))
        await _wait(lambda: robot.sse_connects["map"] > connects)
        await _wait(lambda: hass.states.get(eid(hass, "sensor", "estimated_segment")).state == "Segment 2")
        await hass.config_entries.async_unload(entry.entry_id)


async def test_outage_recovery_reads_everything_and_wakes_streams(hass: HomeAssistant, host, robot) -> None:
    entry = await _setup_with_sse(hass, host)
    coordinator = entry.runtime_data
    await _wait(lambda: robot.sse_connects["attributes"] == 1)
    # robot gone: poll fails, entities unavailable
    robot.fail_paths.add("robot/state/attributes")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).state == "unavailable"
    # while away a setting changed on the robot
    robot.toggles["KeyLockCapability"] = not robot.toggles["KeyLockCapability"]
    expected = "on" if robot.toggles["KeyLockCapability"] else "off"
    robot.fail_paths.clear()
    coordinator._poll_count = 1  # not a slow-poll round by itself
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).state == "docked"
    assert hass.states.get(eid(hass, "switch", "key_lock")).state == expected
    await hass.config_entries.async_unload(entry.entry_id)


async def _setup_with_sse(hass: HomeAssistant, host: str) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options={"use_sse": True}, title="Robo",
                            unique_id="FakeRobot123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    return entry
