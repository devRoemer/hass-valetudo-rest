"""Services: extract_map_data (upstream), clean_room (FaserF fork), clean_segments."""

from __future__ import annotations

import copy

import voluptuous as vol
from homeassistant.components import camera
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .api import ValetudoError
from .const import CAP_SEGMENTATION, DOMAIN, EVENT_INTERACTIONS
from .coordinator import ValetudoCoordinator
from .map_utils import extract_and_parse_map, unpack_pixels

ATTR_DEVICE_ID = "device_id"
ATTR_ENTITY_ID = "entity_id"


def _coordinator_for_device(hass: HomeAssistant, device_id: str) -> ValetudoCoordinator:
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="device_not_found", translation_placeholders={"device_id": device_id})
    # HA >= 2026.10: one config entry per device (config_entries is deprecated there)
    entry_ids = [device.config_entry_id] if hasattr(device, "config_entry_id") else device.config_entries
    for entry_id in entry_ids:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry and entry.domain == DOMAIN and entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="device_not_loaded", translation_placeholders={"name": device.name_by_user or device.name or device_id})


def _coordinator_for_entity(hass: HomeAssistant, entity_id: str) -> ValetudoCoordinator | None:
    entry = er.async_get(hass).async_get(entity_id)
    if entry and entry.platform == DOMAIN and entry.device_id:
        return _coordinator_for_device(hass, entry.device_id)
    return None


def _resolve_segments(coordinator: ValetudoCoordinator, wanted: list[str]) -> list[str]:
    segments = coordinator.data.segments
    by_name = {coordinator.segment_label(sid).casefold(): sid for sid in segments}
    # also accept the room-select label of duplicate names, e.g. "Bad (3)"
    by_name.update({f"{coordinator.segment_label(sid)} ({sid})".casefold(): sid for sid in segments})
    out = []
    for item in wanted:
        item = str(item).strip()
        if item in segments:
            out.append(item)
        elif item.casefold() in by_name:
            out.append(by_name[item.casefold()])
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_room",
                translation_placeholders={
                    "room": item,
                    "known": ", ".join(f"{coordinator.segment_label(s)} ({s})" for s in segments),
                },
            )
    return out


async def _start_segments(
    coordinator: ValetudoCoordinator, ids: list[str], iterations: int, custom_order: bool
) -> None:
    if not coordinator.has(CAP_SEGMENTATION):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="segments_not_supported")
    await coordinator.async_clean_segments(ids, iterations, custom_order)


async def async_setup_services(hass: HomeAssistant) -> None:
    async def extract_map_data(call: ServiceCall) -> ServiceResponse:
        device_id = call.data.get(ATTR_DEVICE_ID)
        entity_id = call.data.get(ATTR_ENTITY_ID)
        coordinator = None
        if device_id:
            coordinator = _coordinator_for_device(hass, device_id)
        elif entity_id:
            coordinator = _coordinator_for_entity(hass, entity_id)
            if coordinator is None:
                # Any camera with an embedded ValetudoMap (e.g. the MQTT map camera) works too
                try:
                    image = await camera.async_get_image(hass, entity_id)
                except HomeAssistantError as err:
                    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="camera_image_failed", translation_placeholders={"entity_id": entity_id, "error": str(err)}) from err
                try:
                    data = await hass.async_add_executor_job(extract_and_parse_map, image.content)
                except ValueError as err:
                    raise ServiceValidationError(
                        translation_domain=DOMAIN,
                        translation_key="map_in_image_unreadable",
                        translation_placeholders={"entity_id": entity_id, "error": str(err)},
                    ) from err
                if not data:
                    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_map_in_image", translation_placeholders={"entity_id": entity_id})
                return data
        else:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="device_or_entity_required")

        map_data = coordinator.data.map
        if not map_data:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_map_yet")
        return await hass.async_add_executor_job(lambda: unpack_pixels(copy.deepcopy(map_data)))

    async def clean_room(call: ServiceCall) -> None:
        coordinator = _coordinator_for_device(hass, call.data[ATTR_DEVICE_ID])
        room = call.data.get("room_id") or call.data.get("room_name")
        if not room:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="room_required")
        await _start_segments(coordinator, _resolve_segments(coordinator, [room]), call.data["iterations"], False)

    async def interact_event(call: ServiceCall) -> None:
        coordinator = _coordinator_for_device(hass, call.data[ATTR_DEVICE_ID])
        event_id = call.data["event_id"]
        if not any(e.get("id") == event_id for e in coordinator.data.events):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_event", translation_placeholders={"event_id": event_id})
        try:
            await coordinator.client.put(f"events/{event_id}/interact", {"interaction": call.data["interaction"]})
        except ValetudoError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="valetudo_error", translation_placeholders={"error": str(err)}) from err
        await coordinator.async_request_full_refresh()

    async def clean_segments(call: ServiceCall) -> None:
        coordinator = _coordinator_for_device(hass, call.data[ATTR_DEVICE_ID])
        ids = _resolve_segments(coordinator, call.data["segments"])
        await _start_segments(coordinator, ids, call.data["iterations"], call.data["custom_order"])

    hass.services.async_register(
        DOMAIN,
        "extract_map_data",
        extract_map_data,
        schema=vol.Schema(
            {vol.Optional(ATTR_DEVICE_ID): cv.string, vol.Optional(ATTR_ENTITY_ID): cv.entity_id}
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "clean_room",
        clean_room,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DEVICE_ID): cv.string,
                vol.Optional("room_id"): vol.Coerce(str),
                vol.Optional("room_name"): cv.string,
                vol.Optional("iterations", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "interact_event",
        interact_event,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DEVICE_ID): cv.string,
                vol.Required("event_id"): cv.string,
                vol.Optional("interaction", default="ok"): vol.In(EVENT_INTERACTIONS),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "clean_segments",
        clean_segments,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DEVICE_ID): cv.string,
                vol.Required("segments"): vol.All(cv.ensure_list, [vol.Coerce(str)]),
                vol.Optional("iterations", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
                vol.Optional("custom_order", default=False): cv.boolean,
            }
        ),
    )
