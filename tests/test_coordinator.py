"""Coordinator regression tests with a fake robot (no network)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.valetudo_rest.const import DOMAIN
from custom_components.valetudo_rest.coordinator import ValetudoCoordinator

MAPS = json.loads((Path(__file__).parent / "fixtures" / "maps.json").read_text())


class FakeClient:
    base_url = "http://fake"

    def __init__(self) -> None:
        self.map = MAPS["in_kitchen"]
        self.gate: asyncio.Event | None = None  # block a poll mid-flight
        self.answers: dict[str, Any] = {
            "robot/state/attributes": [{"__class": "StatusStateAttribute", "value": "cleaning", "flag": "none"}],
            "events": [],
            "updater/state": {"__class": "ValetudoUpdaterIdleState", "busy": False, "currentVersion": "1"},
            "robot/capabilities/CarpetModeControlCapability": {"enabled": True},
            # looks like a toggle by name, but answers with a mode -> must not become a switch
            "robot/capabilities/MopTwistControlCapability": {"mode": "low"},
        }

    async def get(self, path: str, timeout: float = 15) -> Any:
        if path == "robot/state/map":
            return self.map
        if path == "events" and self.gate is not None:
            await self.gate.wait()
        return self.answers.get(path)

    async def capability_get(self, cap: str, sub: str = "") -> Any:
        return await self.get(f"robot/capabilities/{cap}{'/' + sub if sub else ''}")


@pytest.fixture
async def coordinator(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "fake"}, title="Robot")
    entry.add_to_hass(hass)
    client = FakeClient()
    c = ValetudoCoordinator(hass, entry, client)  # type: ignore[arg-type]
    c.capabilities = {"CarpetModeControlCapability", "MopTwistControlCapability"}
    c.system_id = "fake"
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    return c


async def test_toggles_only_for_enabled_answers(coordinator: ValetudoCoordinator) -> None:
    assert coordinator.data.toggles == {"CarpetModeControlCapability": True}


async def test_estimated_segment_after_first_refresh(hass, coordinator: ValetudoCoordinator) -> None:
    assert coordinator.data.estimated_segment == {"id": "1", "name": "Küche"}


async def test_push_during_poll_is_not_reverted(hass, coordinator: ValetudoCoordinator) -> None:
    client: FakeClient = coordinator.client  # type: ignore[assignment]
    coordinator.sse_connected["map"] = True  # poll must not fetch the map itself
    client.gate = asyncio.Event()
    poll = hass.async_create_task(coordinator.async_refresh())
    await asyncio.sleep(0)
    # SSE map push arrives while the poll is waiting on the robot
    coordinator._apply_push("map", MAPS["in_bath"])
    client.gate.set()
    await poll
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.data.map["metaData"]["nonce"] == "n2"
    assert coordinator.data.estimated_segment == {"id": "2", "name": "Bad"}


async def test_latest_map_wins_while_estimating(hass, coordinator: ValetudoCoordinator) -> None:
    import time
    from unittest.mock import patch

    from custom_components.valetudo_rest import coordinator as mod

    real = mod.approximate_segment

    def slow(map_data):
        time.sleep(0.2)
        return real(map_data)

    # two pushes: the second arrives while the (slowed) first estimation is still running
    with patch.object(mod, "approximate_segment", slow):
        coordinator._apply_push("map", MAPS["in_bath"])
        await asyncio.sleep(0.05)
        assert coordinator._segment_task is not None and not coordinator._segment_task.done()
        coordinator._apply_push("map", {**MAPS["in_kitchen"], "metaData": {"version": 2, "nonce": "n3"}})
        await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.data.estimated_segment == {"id": "1", "name": "Küche"}


async def test_unusable_push_is_ignored(coordinator: ValetudoCoordinator) -> None:
    assert coordinator._apply_push("map", {"something": "else"}) is False
    assert coordinator._apply_push("attributes", {"not": "a list"}) is False
