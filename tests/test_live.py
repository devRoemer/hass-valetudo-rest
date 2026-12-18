"""Smoke test against a real robot. Run with VALETUDO_HOST=<ip> pytest tests -p no:cacheprovider.

Read-only: only GET requests are sent to the robot (no actions are triggered).
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN
from custom_components.valetudo_rest.map_utils import extract_map_from_image

HOST = os.environ.get("VALETUDO_HOST")
pytestmark = [
    pytest.mark.skipif(not HOST, reason="VALETUDO_HOST not set"),
    pytest.mark.enable_socket,
]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations, hass):
    from unittest.mock import MagicMock

    hass.http = MagicMock()  # camera registers views; no real web server in tests
    with patch("custom_components.valetudo_rest.update.ValetudoUpdate._async_fetch_github"):
        yield


@pytest.fixture
def socket_enabled_for_robot(socket_enabled):
    import pytest_socket

    # pytest-homeassistant-custom-component restricts sockets to 127.0.0.1 in runtest_setup
    pytest_socket.socket_allow_hosts([HOST, "127.0.0.1"], allow_unix_socket=True)
    yield


async def test_setup_and_entities(hass: HomeAssistant, socket_enabled_for_robot) -> None:
    hass.config.components.update({"http", "frontend"})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST}, options={"use_sse": False}, title="Staubsauger")
    entry.add_to_hass(hass)
    with patch("custom_components.valetudo_rest.async_setup_icons"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    print("\n")
    for e in sorted(entities, key=lambda e: e.entity_id):
        state = hass.states.get(e.entity_id)
        print(f"{e.entity_id:60} {state.state if state else '(disabled)':25} {dict(state.attributes) if state and e.domain not in ('camera',) else ''}"[:220])

    est = [e for e in entities if e.unique_id.endswith("_estimated_segment")][0]
    assert hass.states.get(est.entity_id).state not in ("unknown", "unavailable")

    vac = [e for e in entities if e.domain == "vacuum"][0]
    assert hass.states.get(vac.entity_id).state in ("docked", "idle", "cleaning", "returning", "paused", "error")

    # camera: rendered PNG with embedded map
    from homeassistant.components import camera

    cam = [e for e in entities if e.domain == "camera"][0]
    image = await camera.async_get_image(hass, cam.entity_id)
    out = os.environ.get("VALETUDO_MAP_OUT")
    if out:
        with open(out, "wb") as fh:
            fh.write(image.content)
    embedded = extract_map_from_image(image.content)
    assert embedded and embedded["__class"] == "ValetudoMap"

    # service: extract_map_data (via our camera and via device)
    resp = await hass.services.async_call(
        DOMAIN, "extract_map_data", {"entity_id": cam.entity_id}, blocking=True, return_response=True
    )
    assert any(l.get("pixels") for l in resp["layers"])
    resp = await hass.services.async_call(
        DOMAIN, "extract_map_data", {"device_id": vac.device_id}, blocking=True, return_response=True
    )
    assert resp["__class"] == "ValetudoMap"

    # diagnostics
    from custom_components.valetudo_rest.diagnostics import async_get_config_entry_diagnostics

    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["system_id"]

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_sse_connects(hass: HomeAssistant, socket_enabled_for_robot) -> None:
    hass.config.components.update({"http", "frontend"})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST}, title="Staubsauger")
    entry.add_to_hass(hass)
    with patch("custom_components.valetudo_rest.async_setup_icons"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        import asyncio

        for _ in range(30):
            await asyncio.sleep(0.1)
    # The robot only sends on change, so "connected" is set on the first message.
    # We only verify that the loops are running and did not fall back with an error.
    tasks = [t for t in entry._background_tasks if not t.done()]
    assert len(tasks) >= 2
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_config_flow(hass: HomeAssistant, socket_enabled_for_robot) -> None:
    hass.config.components.update({"http", "frontend"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    with patch("custom_components.valetudo_rest.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST})
    assert result["type"] == "create_entry", result
    print(result["title"], result["result"].unique_id)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1:9"})
    assert result["errors"] == {"base": "cannot_connect"}
