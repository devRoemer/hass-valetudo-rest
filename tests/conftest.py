"""Shared fixtures: a fake robot served on localhost and a helper to set up the integration."""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN

from .fake_valetudo import FakeValetudo


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def fake_http(hass: HomeAssistant):
    """No real web server/frontend: camera views, the icon static path and the extra JS URL only register."""
    hass.http = MagicMock()
    hass.http.async_register_static_paths = AsyncMock()
    hass.config.components.update({"http", "frontend"})
    with patch("custom_components.valetudo_rest.custom_icons.add_extra_js_url") as add_js:
        hass.data["_test_add_extra_js_url"] = add_js
        yield


@pytest.fixture
async def kolkata(hass: HomeAssistant) -> None:
    """HA time zone UTC+5:30 without DST: makes UTC<->local conversions deterministic and visible."""
    await hass.config.async_set_time_zone("Asia/Kolkata")


@pytest.fixture
def robot() -> FakeValetudo:
    return FakeValetudo()


@pytest.fixture
async def robot_server(robot: FakeValetudo, aiohttp_server, socket_enabled) -> AsyncIterator:
    server = await aiohttp_server(robot.app())
    # the integration fetches the latest Valetudo release from GitHub: point it at the fake
    with (
        patch("custom_components.valetudo_rest.update.VALETUDO_LATEST_RELEASE_API", str(server.make_url("/gh/latest"))),
        patch("custom_components.valetudo_rest.update.POLL", 0.01),
        patch("custom_components.valetudo_rest.coordinator.FALLBACK_STATE_INTERVAL", __import__("datetime").timedelta(seconds=0.05)),
    ):
        yield server
    await robot.drop_sse()


@pytest.fixture
def host(robot_server) -> str:
    return f"127.0.0.1:{robot_server.port}"


@pytest.fixture
def entry_options() -> dict:
    """Default: no SSE, so tests are deterministic. SSE tests override this."""
    return {"use_sse": False}


@pytest.fixture
async def setup_entry(hass: HomeAssistant, host: str, entry_options: dict) -> AsyncIterator[MockConfigEntry]:
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: host}, options=entry_options, title="Robo", unique_id="FakeRobot123"
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    yield entry
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


def robot_device(hass: HomeAssistant, entry: MockConfigEntry):
    from homeassistant.helpers import device_registry as dr

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    return devices[0]


def eid(hass: HomeAssistant, platform: str, key: str) -> str:
    """entity_id by unique-id key (independent of translated names)."""
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"FakeRobot123_{key}")
    assert entity_id, f"{platform} {key} not registered"
    return entity_id


async def refresh(hass: HomeAssistant, entry: MockConfigEntry, full: bool = True) -> None:
    coordinator = entry.runtime_data
    if full:
        coordinator._full_refresh = True
    await coordinator.async_refresh()
    await settle(hass, entry)


async def settle(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Wait for pending work incl. the segment estimation, but not for the endless SSE loops."""
    await hass.async_block_till_done()
    coordinator = getattr(entry, "runtime_data", None)
    while coordinator is not None and coordinator._segment_task is not None and not coordinator._segment_task.done():
        await coordinator._segment_task
    await hass.async_block_till_done()
