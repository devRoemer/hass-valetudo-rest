"""Map camera, services, diagnostics, icons."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.components import camera
from homeassistant.components.camera import Image
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.valetudo_rest.const import DOMAIN
from custom_components.valetudo_rest.diagnostics import async_get_config_entry_diagnostics
from custom_components.valetudo_rest.map_render import render_map_png
from custom_components.valetudo_rest.map_utils import extract_map_from_image

from .conftest import eid, refresh, robot_device
from .fake_valetudo import MAPS


# ------------------------------------------------------------------ camera
async def test_camera_image_embeds_map(hass: HomeAssistant, setup_entry, robot) -> None:
    cam = eid(hass, "camera", "map")
    image = await camera.async_get_image(hass, cam)
    assert image.content_type == "image/png"
    assert extract_map_from_image(image.content) == robot.current_map()
    assert hass.states.get(cam).attributes["nonce"] == "n1"


async def test_camera_rerenders_on_new_map_only(hass: HomeAssistant, setup_entry, robot) -> None:
    cam = eid(hass, "camera", "map")
    with patch("custom_components.valetudo_rest.camera.render_map_png", wraps=render_map_png) as render:
        await camera.async_get_image(hass, cam)
        await camera.async_get_image(hass, cam)
        assert render.call_count == 1
        robot.map = MAPS["in_bath"]
        await refresh(hass, setup_entry, full=False)
        image = await camera.async_get_image(hass, cam)
        assert render.call_count == 2
    assert extract_map_from_image(image.content)["metaData"]["nonce"] == "n2"
    assert hass.states.get(cam).attributes["nonce"] == "n2"


async def test_camera_state_written_only_on_map_change(hass: HomeAssistant, setup_entry, robot) -> None:
    cam = eid(hass, "camera", "map")
    before = hass.states.get(cam).last_updated
    robot.set_status("cleaning")  # other data changes, map does not
    await refresh(hass, setup_entry, full=False)
    assert hass.states.get(cam).last_updated == before


# ------------------------------------------------------------------ services
async def test_extract_map_by_device(hass: HomeAssistant, setup_entry, robot) -> None:
    device = robot_device(hass, setup_entry)
    resp = await hass.services.async_call(
        DOMAIN, "extract_map_data", {"device_id": device.id}, blocking=True, return_response=True
    )
    seg = next(l for l in resp["layers"] if l["type"] == "segment")
    assert seg["pixels"] and "compressedPixels" not in seg
    # the integration's own map must stay compact (not mutated by unpacking)
    assert "compressedPixels" in next(l for l in setup_entry.runtime_data.data.map["layers"] if l["type"] == "segment")


async def test_extract_map_by_own_camera(hass: HomeAssistant, setup_entry) -> None:
    resp = await hass.services.async_call(
        DOMAIN, "extract_map_data", {"entity_id": eid(hass, "camera", "map")}, blocking=True, return_response=True
    )
    assert resp["__class"] == "ValetudoMap"


async def test_extract_map_from_foreign_camera(hass: HomeAssistant, setup_entry) -> None:
    """e.g. Valetudo's MQTT map camera."""
    png = render_map_png(MAPS["in_bath"])
    with patch("custom_components.valetudo_rest.services.camera.async_get_image", return_value=Image("image/png", png)):
        resp = await hass.services.async_call(
            DOMAIN, "extract_map_data", {"entity_id": "camera.mqtt_map"}, blocking=True, return_response=True
        )
    assert resp["metaData"]["nonce"] == "n2"
    assert next(l for l in resp["layers"] if l["type"] == "segment")["pixels"]


async def test_extract_map_foreign_camera_without_map(hass: HomeAssistant, setup_entry) -> None:
    from custom_components.valetudo_rest.map_render import _empty_png

    with (
        patch("custom_components.valetudo_rest.services.camera.async_get_image", return_value=Image("image/png", _empty_png())),
        pytest.raises(ServiceValidationError, match="No Valetudo map"),
    ):
        await hass.services.async_call(
            DOMAIN, "extract_map_data", {"entity_id": "camera.other"}, blocking=True, return_response=True
        )


async def test_extract_map_needs_target(hass: HomeAssistant, setup_entry) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "extract_map_data", {}, blocking=True, return_response=True)


async def test_extract_map_unknown_device(hass: HomeAssistant, setup_entry) -> None:
    with pytest.raises(ServiceValidationError, match="not found"):
        await hass.services.async_call(
            DOMAIN, "extract_map_data", {"device_id": "nope"}, blocking=True, return_response=True
        )


async def test_service_rejects_foreign_device(hass: HomeAssistant, setup_entry) -> None:
    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("other", "x")})
    with pytest.raises(ServiceValidationError, match="not a loaded"):
        await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id, "room_id": "1"}, blocking=True)


@pytest.mark.parametrize(
    ("data", "body"),
    [
        ({"room_id": "2"}, {"segment_ids": ["2"], "iterations": 1}),
        ({"room_id": 1}, {"segment_ids": ["1"], "iterations": 1}),
        ({"room_name": "küche"}, {"segment_ids": ["1"], "iterations": 1}),  # case-insensitive
        ({"room_name": "Segment 2", "iterations": 2}, {"segment_ids": ["2"], "iterations": 2}),
        ({"room_name": "Küche", "iterations": 9}, {"segment_ids": ["1"], "iterations": 3}),  # clamped to robot max
    ],
)
async def test_clean_room(hass: HomeAssistant, setup_entry, robot, data, body) -> None:
    device = robot_device(hass, setup_entry)
    await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id, **data}, blocking=True)
    assert robot.puts_to("MapSegmentationCapability") == [{"action": "start_segment_action", **body}]


async def test_clean_room_errors(hass: HomeAssistant, setup_entry, robot) -> None:
    device = robot_device(hass, setup_entry)
    with pytest.raises(ServiceValidationError, match="room_id or room_name"):
        await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id}, blocking=True)
    with pytest.raises(ServiceValidationError, match="Unknown room"):
        await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id, "room_name": "Keller"}, blocking=True)
    assert robot.puts == []


async def test_clean_room_duplicate_label(hass: HomeAssistant, setup_entry, robot) -> None:
    robot.segments = [{"id": "1", "name": "Bad"}, {"id": "2", "name": "Bad"}]
    await refresh(hass, setup_entry)
    device = robot_device(hass, setup_entry)
    await hass.services.async_call(DOMAIN, "clean_room", {"device_id": device.id, "room_name": "Bad (2)"}, blocking=True)
    assert robot.puts_to("MapSegmentationCapability")[0]["segment_ids"] == ["2"]


async def test_clean_segments(hass: HomeAssistant, setup_entry, robot) -> None:
    device = robot_device(hass, setup_entry)
    await hass.services.async_call(
        DOMAIN,
        "clean_segments",
        {"device_id": device.id, "segments": ["Segment 2", "Küche"], "iterations": 2, "custom_order": True},
        blocking=True,
    )
    assert robot.puts_to("MapSegmentationCapability") == [
        {"action": "start_segment_action", "segment_ids": ["2", "1"], "iterations": 2, "customOrder": True}
    ]


async def test_clean_segments_custom_order_unsupported(hass: HomeAssistant, host, robot) -> None:
    from homeassistant.const import CONF_HOST
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    robot.segmentation_props = {"iterationCount": {"min": 1, "max": 1}, "customOrderSupport": False}
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: host}, options={"use_sse": False}, title="Robo")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    device = robot_device(hass, entry)
    await hass.services.async_call(
        DOMAIN, "clean_segments", {"device_id": device.id, "segments": ["1"], "iterations": 3, "custom_order": True}, blocking=True
    )
    assert robot.puts_to("MapSegmentationCapability") == [
        {"action": "start_segment_action", "segment_ids": ["1"], "iterations": 1}
    ]
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ diagnostics / icons
async def test_diagnostics_redacts(hass: HomeAssistant, setup_entry) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_entry)
    assert diag["system_id"] == "FakeRobot123"
    assert "MapSegmentationCapability" in diag["capabilities"]
    assert diag["data"]["wifi"]["details"]["ssid"] == "**REDACTED**"
    assert diag["data"]["wifi"]["details"]["ips"] == "**REDACTED**"
    # map is summarised, no pixel data
    assert "compressedPixels" not in str(diag["data"]["map"])
    assert diag["data"]["map"]["metaData"]["nonce"] == "n1"


async def test_icons_registered_once(hass: HomeAssistant, setup_entry) -> None:
    add_js = hass.data["_test_add_extra_js_url"]
    urls = [c.args[1] for c in add_js.call_args_list]
    assert [u.split("?v=")[0] for u in urls] == ["/valetudo_rest/icons.js", "/valetudo_rest/room-select.js"]
    hass.http.async_register_static_paths.assert_awaited_once()
    paths = hass.http.async_register_static_paths.await_args.args[0]
    assert all(Path(p.path).is_file() for p in paths)
    # reload: no second registration
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert add_js.call_count == 2
