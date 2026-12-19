"""Config flow: user, zeroconf, reauth, reconfigure, options."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN


@pytest.fixture
def no_setup():
    with patch("custom_components.valetudo_rest.async_setup_entry", return_value=True) as m:
        yield m


async def test_user_flow(hass: HomeAssistant, host, no_setup) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Dreame D10S Pro"
    assert result["result"].unique_id == "FakeRobot123"
    assert result["data"][CONF_HOST] == host


async def test_user_flow_errors_then_success(hass: HomeAssistant, host, robot, no_setup) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1:9"})
    assert result["errors"] == {"base": "cannot_connect"}

    robot.auth = ("u", "p")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_USERNAME: "u", CONF_PASSWORD: "p"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_USERNAME] == "u"


async def test_user_flow_not_valetudo(hass: HomeAssistant, host, robot, no_setup) -> None:
    robot.system_id = None  # /valetudo without systemId -> not a Valetudo
    with patch.object(robot, "_get", side_effect=lambda p: {} if p == "valetudo" else robot.robot):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_already_configured_updates_host(hass: HomeAssistant, host, no_setup) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="FakeRobot123", data={CONF_HOST: "old-host"})
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == host


def _zeroconf(host: str, props: dict) -> ZeroconfServiceInfo:
    ip, _, port = host.partition(":")
    return ZeroconfServiceInfo(
        ip_address=ip_address(ip),
        ip_addresses=[ip_address(ip)],
        port=int(port),
        hostname="valetudo-robot.local.",
        type="_valetudo._tcp.local.",
        name="Valetudo FakeRobot123._valetudo._tcp.local.",
        properties=props,
    )


async def test_zeroconf_flow(hass: HomeAssistant, host, no_setup) -> None:
    info = _zeroconf(host, {"id": "FakeRobot123", "manufacturer": "Dreame", "model": "D10S Pro", "name": "Saugi"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    # host is pre-filled with the discovered address
    schema_host = next(k for k in result["data_schema"].schema if k == CONF_HOST)
    assert schema_host.default() == "127.0.0.1"
    # zeroconf gives the IP; the fake listens on a random port, so the user field carries it
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Saugi"


async def test_zeroconf_already_configured(hass: HomeAssistant, host, no_setup) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="FakeRobot123", data={CONF_HOST: "10.9.9.9"})
    entry.add_to_hass(hass)
    info = _zeroconf(host, {"id": "FakeRobot123"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.ABORT
    assert entry.data[CONF_HOST] == "127.0.0.1"  # IP changed -> updated


async def test_zeroconf_without_id_known_host(hass: HomeAssistant, host, no_setup) -> None:
    """An older Valetudo announces no ID: a robot already set up at that address is not offered again."""
    MockConfigEntry(domain=DOMAIN, unique_id="FakeRobot123", data={CONF_HOST: "127.0.0.1"}).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf(host, {})
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(hass: HomeAssistant, host, robot, no_setup) -> None:
    robot.auth = ("u", "new")
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="FakeRobot123", data={CONF_HOST: host, CONF_USERNAME: "u", CONF_PASSWORD: "old"}
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_USERNAME: "u", CONF_PASSWORD: "bad"})
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_USERNAME: "u", CONF_PASSWORD: "new"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"


async def test_reconfigure_keeps_password(hass: HomeAssistant, host, robot, no_setup) -> None:
    robot.auth = ("u", "pw")
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="FakeRobot123", data={CONF_HOST: "old", CONF_USERNAME: "u", CONF_PASSWORD: "pw"}
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    # the stored password is not shown in the form
    pw_key = next(k for k in result["data_schema"].schema if k == CONF_PASSWORD)
    assert pw_key.default() == ""
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_USERNAME: "u", CONF_PASSWORD: ""}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_HOST: host, CONF_USERNAME: "u", CONF_PASSWORD: "pw"}


async def test_reconfigure_other_robot(hass: HomeAssistant, host, no_setup) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="SomeOtherRobot", data={CONF_HOST: "old"})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_robot"
    assert entry.data[CONF_HOST] == "old"


async def test_options_flow_reloads(hass: HomeAssistant, setup_entry) -> None:
    assert setup_entry.options == {"use_sse": False}
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    with patch.object(hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload) as reload:
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"use_sse": True})
        await hass.async_block_till_done(wait_background_tasks=False)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_entry.options == {"use_sse": True}
    assert reload.call_count == 1
