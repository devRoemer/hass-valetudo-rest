"""Switches: enable/disable capabilities (carpet mode, key lock, obstacle avoidance, DnD ...) and Valetudo timers."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import ValetudoError

from .const import CAP_DND, TOGGLE_CAPABILITIES
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity
from .timeutil import fmt_local, utc_to_local

WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]  # Valetudo dow: 0 = Sunday


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data
    entities: list[SwitchEntity] = [
        ValetudoToggleSwitch(c, cap, key, icon) for cap, (key, icon) in TOGGLE_CAPABILITIES.items()
        if c.has(cap) and cap in c.data.toggles  # verified {"enabled": bool} answer
    ]
    if c.has(CAP_DND) and c.data.dnd is not None:
        entities.append(ValetudoDndSwitch(c))
    async_add_entities(entities)

    # Timers are created and deleted in the Valetudo UI at any time: add switches as they appear
    known: set[str] = set()

    @callback
    def add_new_timers() -> None:
        new = [tid for tid in c.data.timers if tid not in known]
        if new:
            known.update(new)
            async_add_entities(ValetudoTimerSwitch(c, tid) for tid in new)

    add_new_timers()
    entry.async_on_unload(c.async_add_listener(add_new_timers))


class ValetudoToggleSwitch(ValetudoEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ValetudoCoordinator, capability: str, key: str, icon: str) -> None:
        super().__init__(coordinator, key)
        self._capability = capability
        self._attr_translation_key = key
        self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.toggles.get(self._capability)

    async def _set(self, on: bool) -> None:
        await self._put(self._capability, {"action": "enable" if on else "disable"}, refresh=False)
        self.coordinator.data.toggles[self._capability] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class ValetudoDndSwitch(ValetudoEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "do_not_disturb"
    _attr_icon = "mdi:minus-circle-outline"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "do_not_disturb")

    @property
    def is_on(self) -> bool | None:
        dnd = self.coordinator.data.dnd
        return dnd.get("enabled") if dnd else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        dnd = self.coordinator.data.dnd or {}
        # Valetudo stores UTC, shown in HA's time zone like the Valetudo UI does
        return {"start": fmt_local(dnd.get("start")), "end": fmt_local(dnd.get("end"))}

    async def _set(self, on: bool) -> None:
        dnd = dict(self.coordinator.data.dnd or {})
        body = {"enabled": on, "start": dnd.get("start"), "end": dnd.get("end")}
        await self._put(CAP_DND, body, refresh=False)
        self.coordinator.data.dnd = {**dnd, "enabled": on}
        self.coordinator.async_update_listeners()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class ValetudoTimerSwitch(ValetudoEntity, SwitchEntity):
    """Enable/disable a timer from the Valetudo UI. Times are shown in HA's time zone."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "timer"
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: ValetudoCoordinator, timer_id: str) -> None:
        super().__init__(coordinator, f"timer_{timer_id}")
        self._timer_id = timer_id
        self._attr_translation_placeholders = {"name": self._label(self._timer() or {})}

    def _timer(self) -> dict[str, Any] | None:
        return self.coordinator.data.timers.get(self._timer_id)

    @staticmethod
    def _label(timer: dict[str, Any]) -> str:
        if timer.get("label"):
            return str(timer["label"])
        local, _ = utc_to_local(int(timer.get("hour", 0)), int(timer.get("minute", 0)))
        return local.strftime("%H:%M")

    @property
    def available(self) -> bool:
        # deleted in the Valetudo UI
        return super().available and self._timer() is not None

    @property
    def is_on(self) -> bool | None:
        timer = self._timer()
        return bool(timer.get("enabled")) if timer else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timer = self._timer()
        if not timer:
            return None
        local, shift = utc_to_local(int(timer.get("hour", 0)), int(timer.get("minute", 0)))
        action = timer.get("action") or {}
        return {
            "time": local.strftime("%H:%M"),
            "weekdays": [WEEKDAYS[(int(d) + shift) % 7] for d in sorted(timer.get("dow") or [])],
            "action": action.get("type"),
            "segment_ids": (action.get("params") or {}).get("segment_ids"),
            "pre_actions": {p.get("type"): (p.get("params") or {}).get("value") for p in timer.get("pre_actions") or []},
            "timer_id": self._timer_id,
        }

    async def _set(self, on: bool) -> None:
        timer = self._timer()
        if timer is None:
            raise HomeAssistantError("This timer no longer exists in Valetudo")
        # PUT replaces the whole timer
        body = {k: v for k, v in timer.items() if k not in ("__class", "id", "metaData")}
        body["enabled"] = on
        try:
            await self.coordinator.client.put(f"timers/{self._timer_id}", body)
        except ValetudoError as err:
            raise HomeAssistantError(f"Valetudo: {err}") from err
        timer["enabled"] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
