"""Firmware update entity (FaserF fork feature) via Valetudo's updater."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .conftest import eid, refresh


async def _wait(predicate, timeout: float = 3) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


# ------------------------------------------------------------------ update entity
async def test_update_versions_and_notes(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "update", "firmware")
    await _wait(lambda: hass.states.get(entity_id).attributes.get("latest_version") == "2026.12.0")
    state = hass.states.get(entity_id)
    assert state.state == "on"
    assert state.attributes["installed_version"] == "2026.10.0"
    assert state.attributes["release_summary"].startswith("## Changes")

    entity = hass.data["entity_components"]["update"].get_entity(entity_id)
    assert "new things" in await entity.async_release_notes()


async def test_update_latest_from_updater_state(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "update", "firmware")
    robot.github_release = {}
    robot.updater = {"__class": "ValetudoUpdaterApprovalPendingState", "busy": False, "version": "2027.1.0"}
    await refresh(hass, setup_entry)
    assert hass.states.get(entity_id).attributes["latest_version"] == "2027.1.0"


async def test_update_install_full_flow(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "update", "firmware")
    await hass.services.async_call("update", "install", {"entity_id": entity_id}, blocking=True)
    # check -> (still idle once) -> approval pending -> download -> downloading -> apply pending -> apply
    assert [b["action"] for b in robot.puts_to("updater")] == ["check", "download", "apply"]
    state = hass.states.get(entity_id)
    assert state.attributes["in_progress"] is False


async def test_update_install_no_update(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater_script = [
        {"__class": "ValetudoUpdaterIdleState", "busy": False},  # read by install
        {"__class": "ValetudoUpdaterIdleState", "busy": False},  # not done yet
        {"__class": "ValetudoUpdaterNoUpdateRequiredState", "busy": False},
    ]
    with pytest.raises(HomeAssistantError, match="no update available"):
        await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)
    assert [b["action"] for b in robot.puts_to("updater")] == ["check"]


async def test_update_install_disabled(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater = {"__class": "ValetudoUpdaterDisabledState", "busy": False}
    with pytest.raises(HomeAssistantError, match="disabled"):
        await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)
    assert robot.puts == []


async def test_update_install_error_during_download(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater = {"__class": "ValetudoUpdaterApprovalPendingState", "busy": False, "version": "2026.12.0"}

    def fail(action):
        robot.updater_script = [{"__class": "ValetudoUpdaterErrorState", "busy": False, "type": "not_docked", "message": "Robot not docked"}]
        return None

    robot._updater_action = fail
    with pytest.raises(HomeAssistantError, match="Robot not docked"):
        await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)
    assert hass.states.get(eid(hass, "update", "firmware")).attributes["in_progress"] is False


async def test_update_install_resumes_running_download(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.updater = {"__class": "ValetudoUpdaterDownloadingState", "busy": True, "metaData": {"progress": 10}}
    robot.updater_script = [
        dict(robot.updater),
        {"__class": "ValetudoUpdaterApplyPendingState", "busy": False, "version": "2026.12.0"},
    ]
    await hass.services.async_call("update", "install", {"entity_id": eid(hass, "update", "firmware")}, blocking=True)
    assert [b["action"] for b in robot.puts_to("updater")] == ["apply"]


async def test_update_github_unreachable(hass: HomeAssistant, setup_entry, robot, robot_server) -> None:
    from unittest.mock import patch

    entity_id = eid(hass, "update", "firmware")
    entity = hass.data["entity_components"]["update"].get_entity(entity_id)
    entity._gh_release = None
    with patch("custom_components.valetudo_rest.update.VALETUDO_LATEST_RELEASE_API", "http://127.0.0.1:9/gh"):
        await entity._async_fetch_github(force=True)
    # no GitHub info: shows "up to date" instead of failing
    assert entity.latest_version == entity.installed_version
