"""Switches: enable/disable capabilities (carpet mode, key lock, obstacle avoidance, DnD ...) and Valetudo timers."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import ValetudoError
from .const import CAP_DND, DOMAIN, TOGGLE_CAPABILITIES
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity, async_add_when_available
from .timeutil import fmt_local, utc_to_local

WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]  # Valetudo dow: 0 = Sunday


# one command at a time: the robot handles them in order
PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c: ValetudoCoordinator = entry.runtime_data

    def candidates():
        for cap, key in TOGGLE_CAPABILITIES.items():
            # only once the robot answered {"enabled": bool}: other capabilities share these names
            if c.has(cap) and cap in c.data.toggles:
                yield key, lambda cap=cap, key=key: ValetudoToggleSwitch(c, cap, key)
        if c.has(CAP_DND) and c.data.dnd is not None:
            yield "do_not_disturb", lambda: ValetudoDndSwitch(c)
        # timers are created in the Valetudo UI at any time
        for tid in c.data.timers:
            yield f"timer_{tid}", lambda tid=tid: ValetudoTimerSwitch(c, tid)

    async_add_when_available(entry, c, async_add_entities, candidates)


class ValetudoToggleSwitch(ValetudoEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ValetudoCoordinator, capability: str, key: str) -> None:
        super().__init__(coordinator, key)
        self._capability = capability
        self._attr_translation_key = key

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

    def __init__(self, coordinator: ValetudoCoordinator, timer_id: str) -> None:
        super().__init__(coordinator, f"timer_{timer_id}")
        self._timer_id = timer_id
        self._attr_translation_placeholders = {"name": self._label(self._timer() or {})}

    @callback
    def _handle_coordinator_update(self) -> None:
        # the name follows a label changed in Valetudo (and the local time after a DST change)
        if (timer := self._timer()) is not None:
            label = {"name": self._label(timer)}
            if label != self._attr_translation_placeholders:
                self._attr_translation_placeholders = label
                self.__dict__.pop("name", None)  # HA caches the name; same invalidation as its _attr_ setters
        super()._handle_coordinator_update()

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
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="timer_gone")
        # PUT replaces the whole timer
        body = {k: v for k, v in timer.items() if k not in ("__class", "id", "metaData")}
        body["enabled"] = on
        try:
            await self.coordinator.client.put(f"timers/{self._timer_id}", body)
        except ValetudoError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="valetudo_error", translation_placeholders={"error": str(err)}) from err
        timer["enabled"] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
