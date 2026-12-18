"""Setup, device, unload, retry, reauth and availability."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN

from .conftest import eid, refresh, robot_device


async def test_setup_creates_device_and_entities(hass: HomeAssistant, setup_entry, robot) -> None:
    assert setup_entry.state is ConfigEntryState.LOADED
    device = robot_device(hass, setup_entry)
    assert (DOMAIN, "FakeRobot123") in device.identifiers
    assert device.manufacturer == "Valetudo"
    assert device.model == "Dreame D10S Pro"
    assert device.sw_version == "2026.10.0"
    assert device.hw_version == "1413"
    assert device.configuration_url.startswith("http://127.0.0.1:")

    entities = er.async_entries_for_config_entry(er.async_get(hass), setup_entry.entry_id)
    by_domain: dict[str, int] = {}
    for e in entities:
        by_domain[e.domain] = by_domain.get(e.domain, 0) + 1
    assert by_domain == {
        "vacuum": 1,
        "camera": 1,
        "update": 1,
        "number": 1,
        # fan, water, mode, room, carpet sensor mode, clean route, mop wash temperature, 1 quirk
        "select": 10,
        # carpet, key lock, persistent map, dnd, 2 timers (MopTwist answers with a mode -> no switch)
        "switch": 6,
        # mop, watertank, problem, pending map change
        "binary_sensor": 4,
        # locate, speaker test, auto empty, mop clean, mop dry, clean room, 2 consumable resets,
        # mapping pass, accept/reject map change, map reset
        "button": 12,
        # DND start/end
        "time": 2,
        "event": 1,
        # 15 standard (no dock status) + 2 consumables
        "sensor": 17,
    }, by_domain


async def test_unload(hass: HomeAssistant, setup_entry) -> None:
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert setup_entry.state is ConfigEntryState.NOT_LOADED


async def test_offline_at_startup_retries(hass: HomeAssistant, host, robot) -> None:
    robot.offline = True
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options={"use_sse": False})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unreachable_host_retries(hass: HomeAssistant, socket_enabled) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "127.0.0.1:9"}, options={"use_sse": False})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_wrong_credentials_start_reauth(hass: HomeAssistant, host, robot) -> None:
    robot.auth = ("user", "secret")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: host, CONF_USERNAME: "user", CONF_PASSWORD: "wrong"},
        options={"use_sse": False},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_basic_auth_works(hass: HomeAssistant, host, robot) -> None:
    robot.auth = ("user", "secret")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: host, CONF_USERNAME: "user", CONF_PASSWORD: "secret"},
        options={"use_sse": False},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)


async def test_robot_goes_offline_and_back(hass: HomeAssistant, setup_entry, robot) -> None:
    vacuum = eid(hass, "vacuum", "vacuum")
    camera = eid(hass, "camera", "map")
    robot.offline = True
    await refresh(hass, setup_entry)
    assert hass.states.get(vacuum).state == STATE_UNAVAILABLE
    assert hass.states.get(camera).state == STATE_UNAVAILABLE
    robot.offline = False
    await refresh(hass, setup_entry)
    assert hass.states.get(vacuum).state == "docked"
    assert hass.states.get(camera).state != STATE_UNAVAILABLE


async def test_auth_lost_while_running_starts_reauth(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.auth = ("user", "secret")
    await refresh(hass, setup_entry)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_slow_data_polled_every_tenth_refresh(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.gets.clear()
    for _ in range(9):
        await refresh(hass, setup_entry, full=False)
    # setup did refresh #0 (full); refreshes #1..#9 are fast only
    assert "robot/capabilities/ConsumableMonitoringCapability" not in robot.gets
    assert robot.gets.count("robot/state/attributes") == 9
    await refresh(hass, setup_entry, full=False)
    assert "robot/capabilities/ConsumableMonitoringCapability" in robot.gets


async def test_partial_endpoint_failure_keeps_old_values(hass: HomeAssistant, setup_entry, robot) -> None:
    wifi = eid(hass, "sensor", "wifi_signal")
    robot.fail_paths.add("robot/capabilities/WifiConfigurationCapability")
    robot.wifi["details"]["signal"] = -80
    await refresh(hass, setup_entry)
    assert hass.states.get(wifi).state == "-58"
    assert hass.states.get(eid(hass, "vacuum", "vacuum")).state == "docked"


async def test_valetudo_update_reloads_the_integration(hass: HomeAssistant, setup_entry, robot) -> None:
    """A new Valetudo may bring new capabilities: the entry is set up again, once."""
    old_coordinator = setup_entry.runtime_data
    robot.version = "2026.12.0"
    robot.capabilities = [c for c in robot.capabilities if c != "MappingPassCapability"]
    await refresh(hass, setup_entry)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is not old_coordinator
    assert robot_device(hass, setup_entry).sw_version == "2026.12.0"
    # capabilities are read again
    assert "MappingPassCapability" not in setup_entry.runtime_data.capabilities
    # same version on the next polls: no further reload
    coordinator = setup_entry.runtime_data
    await refresh(hass, setup_entry)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data is coordinator


async def test_mac_from_router_device_tracker(hass: HomeAssistant, host) -> None:
    hass.states.async_set("device_tracker.robot", "home", {"ip": "127.0.0.1", "mac": "AA:BB:CC:DD:EE:FF"})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options={"use_sse": False}, title="Robo")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    device = robot_device(hass, entry)
    assert (dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff") in device.connections
    await hass.config_entries.async_unload(entry.entry_id)
