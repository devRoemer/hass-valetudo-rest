"""Valetudo features beyond the MQTT integration's: mode selects, quirks, timers, DND times,
pending map changes, map buttons, robot events and HA's native room cleaning (vacuum.clean_area)."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.components.vacuum import VacuumEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.valetudo_rest.const import DOMAIN

from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import eid, refresh, robot_device, settle
from .fake_valetudo import QUIRK_CARPET, QUIRK_CHARGING_LIMIT, QUIRK_UNKNOWN

CAP = "robot/capabilities/"


# ------------------------------------------------------------------ mode selects
@pytest.mark.parametrize(
    ("key", "cap", "field", "options", "current", "new"),
    [
        ("carpet_sensor_mode", "CarpetSensorModeControlCapability", "mode", ["off", "avoid", "lift"], "avoid", "lift"),
        ("clean_route", "CleanRouteControlCapability", "route", ["normal", "deep"], "normal", "deep"),
        ("mop_wash_temperature", "MopDockMopWashTemperatureControlCapability", "temperature", ["cold", "warm", "hot"], "warm", "hot"),
    ],
)
async def test_mode_select(hass: HomeAssistant, setup_entry, robot, key, cap, field, options, current, new) -> None:
    entity_id = eid(hass, "select", key)
    state = hass.states.get(entity_id)
    assert state.attributes["options"] == options  # from the robot's /properties
    assert state.state == current
    await hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": new}, blocking=True)
    assert robot.puts_to(cap) == [{field: new}]
    assert robot.modes[cap] == new
    assert hass.states.get(entity_id).state == new
    # value changed in the Valetudo UI -> picked up by the slow poll
    robot.modes[cap] = current
    await refresh(hass, setup_entry)
    assert hass.states.get(entity_id).state == current


async def test_mode_select_absent_without_capability(hass: HomeAssistant, setup_entry) -> None:
    registry = er.async_get(hass)
    for key in ("auto_empty_interval", "auto_empty_duration", "mop_drying_time"):
        assert registry.async_get_entity_id("select", DOMAIN, f"FakeRobot123_{key}") is None


async def test_mode_select_robot_rejects(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "select", "clean_route")
    robot.fail_paths.add(CAP + "CleanRouteControlCapability")
    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": "deep"}, blocking=True)
    assert hass.states.get(entity_id).state == "normal"


async def test_mode_value_unknown_to_robot_options(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.modes["CleanRouteControlCapability"] = "quick"
    await refresh(hass, setup_entry)
    assert hass.states.get(eid(hass, "select", "clean_route")).state == "unknown"


# ------------------------------------------------------------------ quirks
async def test_quirk_select(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "select", f"quirk_{QUIRK_CARPET}")
    state = hass.states.get(entity_id)
    assert state.name == "Robo Carpet mode sensitivity"  # translated name (en)
    assert state.state == "medium"
    assert state.attributes["options"] == ["low", "medium", "high"]
    assert state.attributes["description"] == "Tunes carpet detection."
    await hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": "high"}, blocking=True)
    assert robot.puts_to("QuirksCapability") == [{"id": QUIRK_CARPET, "value": "high"}]
    assert hass.states.get(entity_id).state == "high"
    # quirk gone after a Valetudo update -> unavailable, not a stale value
    robot.quirks = [q for q in robot.quirks if q["id"] != QUIRK_CARPET]
    await refresh(hass, setup_entry)
    assert hass.states.get(entity_id).state == "unavailable"


async def test_quirk_options_map_to_translation_keys(hass: HomeAssistant, setup_entry, robot) -> None:
    """ "100%" is no valid translation key: HA shows key "100", the robot gets "100%" back."""
    entity_id = eid(hass, "select", f"quirk_{QUIRK_CHARGING_LIMIT}")
    state = hass.states.get(entity_id)
    assert state.attributes["options"] == ["100", "95", "90", "85", "80"]
    assert state.state == "90"
    await hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": "80"}, blocking=True)
    assert robot.puts_to("QuirksCapability")[-1] == {"id": QUIRK_CHARGING_LIMIT, "value": "80%"}
    assert hass.states.get(entity_id).state == "80"


async def test_unknown_quirk_keeps_robot_text(hass: HomeAssistant, setup_entry, robot) -> None:
    state = hass.states.get(eid(hass, "select", f"quirk_{QUIRK_UNKNOWN}"))
    assert state.name == "Robo Future Quirk"
    assert state.attributes["options"] == ["Alpha", "Beta"]
    assert state.state == "Beta"


# ------------------------------------------------------------------ switches
async def test_persistent_map_switch(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "switch", "persistent_map")
    assert hass.states.get(entity_id).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    assert robot.puts_to("PersistentMapControlCapability") == [{"action": "disable"}]
    assert robot.toggles["PersistentMapControlCapability"] is False


async def test_timer_switches(hass: HomeAssistant, kolkata, setup_entry, robot) -> None:
    morning = hass.states.get(eid(hass, "switch", "timer_t1"))
    assert morning.name == "Robo Timer Morning"
    assert morning.state == "on"
    # 06:30 UTC -> 12:00 local, same day
    assert morning.attributes["time"] == "12:00"
    assert morning.attributes["weekdays"] == ["mon", "tue", "wed", "thu", "fri"]
    assert morning.attributes["action"] == "full_cleanup"
    assert morning.attributes["pre_actions"] == {"fan_speed_control": "max"}

    night = hass.states.get(eid(hass, "switch", "timer_t2"))
    # no label -> local time; Sunday 23:15 UTC is Monday 04:45 local
    assert night.name == "Robo Timer 04:45"
    assert night.attributes["weekdays"] == ["mon"]
    assert night.attributes["segment_ids"] == ["1"]
    assert night.state == "off"

    await hass.services.async_call("switch", "turn_on", {"entity_id": night.entity_id}, blocking=True)
    # the whole timer is sent back, unchanged apart from "enabled"
    (path, body), = [(p, b) for p, b in robot.puts if p.startswith("timers/")]
    assert path == "timers/t2"
    assert body == {k: v for k, v in robot.timers["t2"].items() if k != "id"}
    assert body["enabled"] is True and body["hour"] == 23 and body["action"]["params"]["segment_ids"] == ["1"]
    assert hass.states.get(night.entity_id).state == "on"


async def test_timer_added_and_deleted_in_valetudo(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.timers["t3"] = {"id": "t3", "enabled": True, "label": "Evening", "dow": [6], "hour": 18, "minute": 0,
                          "action": {"type": "full_cleanup", "params": {}}, "pre_actions": []}
    del robot.timers["t1"]
    await refresh(hass, setup_entry)
    assert hass.states.get(eid(hass, "switch", "timer_t3")).state == "on"
    assert hass.states.get(eid(hass, "switch", "timer_t1")).state == "unavailable"
    # no duplicate entities on later refreshes
    await refresh(hass, setup_entry)
    timers = [e for e in er.async_entries_for_config_entry(er.async_get(hass), setup_entry.entry_id)
              if e.unique_id.startswith("FakeRobot123_timer_")]
    assert len(timers) == 3


async def test_timer_switch_robot_error(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "switch", "timer_t1")
    robot.fail_paths.add("timers/t1")
    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    assert hass.states.get(entity_id).state == "on"


# ------------------------------------------------------------------ DND times
async def test_dnd_time_entities(hass: HomeAssistant, kolkata, setup_entry, robot) -> None:
    start, end = eid(hass, "time", "do_not_disturb_start"), eid(hass, "time", "do_not_disturb_end")
    assert hass.states.get(start).state == "03:30:00"
    assert hass.states.get(end).state == "13:00:00"
    await hass.services.async_call("time", "set_value", {"entity_id": start, "time": "23:00:00"}, blocking=True)
    # 23:00 local = 17:30 UTC; DND stays enabled and the end time is kept
    assert robot.puts_to("DoNotDisturbCapability") == [
        {"enabled": True, "start": {"hour": 17, "minute": 30}, "end": {"hour": 7, "minute": 30}}
    ]
    assert hass.states.get(start).state == "23:00:00"
    assert hass.states.get(eid(hass, "switch", "do_not_disturb")).attributes["start"] == "23:00"


# ------------------------------------------------------------------ map handling
async def test_pending_map_change(hass: HomeAssistant, setup_entry, robot) -> None:
    sensor = eid(hass, "binary_sensor", "pending_map_change")
    assert hass.states.get(sensor).state == "off"
    robot.pending_map_change = True
    await refresh(hass, setup_entry, full=False)  # polled every 30 s, not only every 5 min
    assert hass.states.get(sensor).state == "on"
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "accept_map_change")}, blocking=True)
    assert robot.puts_to("PendingMapChangeHandlingCapability") == [{"action": "accept"}]
    assert hass.states.get(sensor).state == "off"
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "reject_map_change")}, blocking=True)
    assert robot.puts_to("PendingMapChangeHandlingCapability")[-1] == {"action": "reject"}


async def test_mapping_pass_and_map_reset_buttons(hass: HomeAssistant, setup_entry, robot) -> None:
    registry = er.async_get(hass)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "mapping_pass")}, blocking=True)
    assert robot.puts_to("MappingPassCapability") == [{"action": "start_mapping"}]
    # map reset deletes the map: registered, but disabled until the user enables it
    reset = registry.async_get(eid(hass, "button", "map_reset"))
    assert reset.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(reset.entity_id) is None


# ------------------------------------------------------------------ events
async def test_event_entity_fires_new_events_only(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "event", "event")
    state = hass.states.get(entity_id)
    # events from before HA started are not replayed
    assert state.state == "unknown"
    assert "dust_bin_full" in state.attributes["event_types"]

    robot.events.insert(0, {"__class": "ConsumableDepletedValetudoEvent", "id": "e2", "timestamp": "2026-12-18T09:00:00Z",
                            "processed": False, "type": "brush", "subType": "main"})
    robot.events.insert(0, {"__class": "SomethingNewValetudoEvent", "id": "e3", "timestamp": "2026-12-18T09:05:00Z",
                            "processed": True})
    await refresh(hass, setup_entry, full=False)
    state = hass.states.get(entity_id)
    assert state.attributes["event_type"] == "consumable_depleted"
    assert state.attributes["event_id"] == "e2"
    assert state.attributes["sub_type"] == "main" and state.attributes["type"] == "brush"
    fired_at = state.state

    # same events again -> nothing fires
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(entity_id).state == fired_at


async def test_event_order_oldest_first(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "event", "event")
    robot.events[:0] = [
        {"__class": "ErrorStateValetudoEvent", "id": "new2", "timestamp": "2026-12-18T10:00:00Z", "processed": False, "message": "stuck"},
        {"__class": "MopAttachmentReminderValetudoEvent", "id": "new1", "timestamp": "2026-12-18T09:00:00Z", "processed": False},
    ]
    await refresh(hass, setup_entry, full=False)
    state = hass.states.get(entity_id)
    assert state.attributes["event_type"] == "error"
    assert state.attributes["message"] == "stuck"


async def test_interact_event_service(hass: HomeAssistant, setup_entry, robot) -> None:
    device = robot_device(hass, setup_entry)
    await hass.services.async_call(DOMAIN, "interact_event", {"device_id": device.id, "event_id": "e1"}, blocking=True)
    assert robot.puts == [("events/e1/interact", {"interaction": "ok"})]
    assert robot.events[0]["processed"] is True
    assert hass.states.get(eid(hass, "sensor", "last_event")).attributes["unprocessed"] == 0
    with pytest.raises(ServiceValidationError, match="Unknown Valetudo event"):
        await hass.services.async_call(DOMAIN, "interact_event", {"device_id": device.id, "event_id": "nope"}, blocking=True)
    robot.fail_paths.add("events/e0/interact")
    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await hass.services.async_call(
            DOMAIN, "interact_event", {"device_id": device.id, "event_id": "e0", "interaction": "yes"}, blocking=True
        )


# ------------------------------------------------------------------ vacuum.clean_area
async def _map_areas(hass: HomeAssistant, entity_id: str, mapping: dict[str, list[str]], seen: list[dict]) -> None:
    er.async_get(hass).async_update_entity_options(
        entity_id, "vacuum", {"area_mapping": mapping, "last_seen_segments": seen}
    )
    await hass.async_block_till_done()


async def _segments(hass: HomeAssistant, entity_id: str) -> list[dict]:
    """What HA's area mapping dialog gets (vacuum/get_segments calls this)."""
    entity = hass.data["entity_components"]["vacuum"].get_entity(entity_id)
    return [{"id": s.id, "name": s.name, "group": s.group} for s in await entity.async_get_segments()]


async def test_clean_area(hass: HomeAssistant, setup_entry, robot) -> None:
    vacuum = eid(hass, "vacuum", "vacuum")
    assert hass.states.get(vacuum).attributes["supported_features"] & VacuumEntityFeature.CLEAN_AREA
    seen = await _segments(hass, vacuum)
    # segment 2 has no name in the robot's segment list -> generic label
    assert seen == [{"id": "1", "name": "Küche", "group": None}, {"id": "2", "name": "Segment 2", "group": None}]

    await _map_areas(hass, vacuum, {"kitchen": ["1"], "bathroom": ["2"]}, seen)
    await hass.services.async_call(
        "vacuum", "clean_area", {"entity_id": vacuum, "cleaning_area_id": ["bathroom", "kitchen"]}, blocking=True
    )
    assert robot.puts_to("MapSegmentationCapability") == [
        {"action": "start_segment_action", "segment_ids": ["2", "1"], "iterations": 1, "customOrder": True}
    ]
    assert not ir.async_get(hass).issues


async def test_clean_area_stale_segment(hass: HomeAssistant, setup_entry, robot) -> None:
    vacuum = eid(hass, "vacuum", "vacuum")
    await _map_areas(hass, vacuum, {"office": ["9"]}, [{"id": "9", "name": "Office", "group": None}])
    with pytest.raises(ServiceValidationError, match="Unknown Valetudo segments"):
        await hass.services.async_call("vacuum", "clean_area", {"entity_id": vacuum, "cleaning_area_id": ["office"]}, blocking=True)
    assert robot.puts_to("MapSegmentationCapability") == []


async def test_segments_changed_creates_repair_issue(hass: HomeAssistant, setup_entry, robot) -> None:
    vacuum = eid(hass, "vacuum", "vacuum")
    await _map_areas(hass, vacuum, {"kitchen": ["1"]}, await _segments(hass, vacuum))
    await refresh(hass, setup_entry)
    assert not ir.async_get(hass).issues
    # room split in Valetudo
    robot.segments.append({"id": "3", "name": "Flur"})
    await refresh(hass, setup_entry)
    issues = ir.async_get(hass).issues
    assert [key[1] for key in issues if key[0] == "vacuum"] == [
        f"segments_changed_{er.async_get(hass).async_get(vacuum).id}"
    ]


async def test_no_clean_area_without_segmentation(hass: HomeAssistant, host, robot) -> None:
    from .test_edge_cases import _setup

    robot.capabilities.remove("MapSegmentationCapability")
    entry = await _setup(hass, host)
    features = hass.states.get(eid(hass, "vacuum", "vacuum")).attributes["supported_features"]
    assert not features & VacuumEntityFeature.CLEAN_AREA
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ only what the robot has
async def test_dock_components(hass: HomeAssistant, host, robot) -> None:
    from .test_edge_cases import _setup

    robot.robot["modelDetails"]["supportedDockComponents"] = ["water_tank_clean", "dustbag"]
    robot.attributes.append({"__class": "DockComponentStateAttribute", "type": "water_tank_clean", "value": "empty", "metaData": {}})
    entry = await _setup(hass, host)
    assert hass.states.get(eid(hass, "sensor", "dock_water_tank_clean")).state == "empty"
    # supported, but not reported yet
    assert hass.states.get(eid(hass, "sensor", "dock_dustbag")).state == "unknown"
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "FakeRobot123_dock_detergent") is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_minimal_robot_gets_only_core_entities(hass: HomeAssistant, host, robot) -> None:
    """A robot with only basic control must not get switches, selects, buttons, ... that cannot work."""
    from .test_edge_cases import _setup

    robot.capabilities = ["BasicControlCapability"]
    robot.timers = {}
    robot.robot["modelDetails"] = {}
    robot.attributes = [a for a in robot.attributes if a["__class"] in ("StatusStateAttribute", "BatteryStateAttribute")]
    entry = await _setup(hass, host)
    keys = sorted(e.unique_id.removeprefix("FakeRobot123_")
                  for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id))
    assert keys == ["battery", "error", "event", "firmware", "last_event", "map", "problem", "status", "status_flag", "vacuum"]
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ review fixes (2026-12-18)
async def test_reraised_event_with_fixed_id_fires_again(hass: HomeAssistant, setup_entry, robot) -> None:
    """Valetudo reuses IDs like mop_attachment_reminder and replaces the event when it is raised again."""
    entity_id = eid(hass, "event", "event")
    reminder = {"__class": "MopAttachmentReminderValetudoEvent", "id": "mop_attachment_reminder",
                "timestamp": "2026-12-18T09:00:00Z", "processed": False}
    robot.events.insert(0, dict(reminder))
    await refresh(hass, setup_entry, full=False)
    first = hass.states.get(entity_id)
    assert first.attributes["event_type"] == "mop_attachment_reminder"

    robot.events[0] = {**reminder, "timestamp": "2026-12-19T09:00:00Z"}
    await refresh(hass, setup_entry, full=False)
    second = hass.states.get(entity_id)
    assert second.state != first.state
    assert second.attributes["timestamp"] == "2026-12-19T09:00:00Z"


async def test_rooms_follow_the_map_push_at_once(hass: HomeAssistant, host, robot) -> None:
    """A renamed or new room reaches the room select and the vacuum without waiting for the slow poll."""
    entry = await _setup_sse(hass, host, robot)
    robot.segments = [{"id": "1", "name": "Kochecke"}, {"id": "2", "name": "Bad"}, {"id": "7", "name": "Flur"}]
    robot.map["metaData"]["nonce"] = "renamed"
    await robot.push("map")
    select = eid(hass, "select", "room_select")
    await _until(lambda: hass.states.get(select).attributes["options"] == ["Kochecke", "Bad", "Flur"])
    vacuum = hass.data["entity_components"]["vacuum"].get_entity(eid(hass, "vacuum", "vacuum"))
    assert [s.name for s in await vacuum.async_get_segments()] == ["Kochecke", "Bad", "Flur"]
    # a cleanup of the new room is accepted right away
    await hass.services.async_call(
        DOMAIN, "clean_room", {"device_id": robot_device(hass, entry).id, "room_name": "Flur"}, blocking=True
    )
    assert robot.puts_to("MapSegmentationCapability")[-1]["segment_ids"] == ["7"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_entities_appear_when_startup_request_failed(hass: HomeAssistant, host, robot) -> None:
    """Consumables, quirks, toggles and DND that failed at start-up are added once the robot answers."""
    cap = "robot/capabilities/"
    robot.fail_paths |= {cap + "ConsumableMonitoringCapability", cap + "QuirksCapability",
                         cap + "KeyLockCapability", cap + "DoNotDisturbCapability"}
    entry = MockConfigEntry(domain=DOMAIN, data={"host": host}, options={"use_sse": False}, title="Robo",
                            unique_id="FakeRobot123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    registry = er.async_get(hass)

    def exists(domain: str, key: str) -> bool:
        return registry.async_get_entity_id(domain, DOMAIN, f"FakeRobot123_{key}") is not None

    assert not exists("sensor", "consumable_brush_main")
    assert not exists("switch", "key_lock")
    assert not exists("time", "do_not_disturb_start")

    robot.fail_paths.clear()
    await refresh(hass, entry)
    assert exists("sensor", "consumable_brush_main")
    assert exists("button", "consumable_reset_brush_main")
    assert exists("select", f"quirk_{QUIRK_CARPET}")
    assert exists("switch", "key_lock") and exists("switch", "do_not_disturb")
    assert exists("time", "do_not_disturb_start") and exists("time", "do_not_disturb_end")
    assert hass.states.get(eid(hass, "switch", "key_lock")).state in ("on", "off")

    # nothing is added twice on later updates
    count = len(er.async_entries_for_config_entry(registry, entry.entry_id))
    await refresh(hass, entry)
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == count
    await hass.config_entries.async_unload(entry.entry_id)


async def _setup_sse(hass: HomeAssistant, host: str, robot) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={"host": host}, options={"use_sse": True}, title="Robo",
                            unique_id="FakeRobot123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    await _until(lambda: robot.sse_clients("map") == 1)
    return entry


async def _until(predicate, timeout: float = 5) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


# ------------------------------------------------------------------ review round 2 (2026-12-18)
async def test_timer_name_follows_label_change(hass: HomeAssistant, setup_entry, robot) -> None:
    entity_id = eid(hass, "switch", "timer_t1")
    assert hass.states.get(entity_id).name == "Robo Timer Morning"
    robot.timers["t1"]["label"] = "Weekdays"
    await refresh(hass, setup_entry)
    assert hass.states.get(entity_id).name == "Robo Timer Weekdays"


async def test_send_command_list_params_rejected(hass: HomeAssistant, setup_entry) -> None:
    with pytest.raises(ServiceValidationError, match="mapping"):
        await hass.services.async_call(
            "vacuum", "send_command",
            {"entity_id": eid(hass, "vacuum", "vacuum"), "command": "zoned_cleanup", "params": [1, 2]},
            blocking=True,
        )


async def test_clean_selected_room_uses_robot_limits(hass: HomeAssistant, setup_entry, robot) -> None:
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "clean_selected_room")}, blocking=True)
    body = robot.puts_to("MapSegmentationCapability")[-1]
    assert body["action"] == "start_segment_action" and body["iterations"] == 1


def test_ipv6_host_is_bracketed() -> None:
    from custom_components.valetudo_rest.api import ValetudoClient

    assert ValetudoClient(None, "fd00::12").base_url == "http://[fd00::12]"
    assert ValetudoClient(None, "192.168.1.5:8080").base_url == "http://192.168.1.5:8080"
    assert ValetudoClient(None, "http://[fd00::12]/").base_url == "http://[fd00::12]"
