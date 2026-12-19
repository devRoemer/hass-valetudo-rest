"""Valetudo firmware update entity (feature of the FaserF fork), driven via /api/v2/updater."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp
from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import ValetudoError
from .const import DOMAIN, VALETUDO_LATEST_RELEASE_API, VALETUDO_RELEASES_URL
from .coordinator import ValetudoCoordinator
from .entity import ValetudoEntity

_LOGGER = logging.getLogger(__name__)

S_IDLE = "ValetudoUpdaterIdleState"
S_ERROR = "ValetudoUpdaterErrorState"
S_DISABLED = "ValetudoUpdaterDisabledState"
S_DOWNLOADING = "ValetudoUpdaterDownloadingState"
S_APPLY_PENDING = "ValetudoUpdaterApplyPendingState"
S_NO_UPDATE = "ValetudoUpdaterNoUpdateRequiredState"
S_APPROVAL_PENDING = "ValetudoUpdaterApprovalPendingState"

GITHUB_TTL = 6 * 3600
POLL = 3
TIMEOUT_CHECK = 120
TIMEOUT_DOWNLOAD = 1800


# one command at a time: the robot handles them in order
PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ValetudoUpdate(entry.runtime_data)])


class ValetudoUpdate(ValetudoEntity, UpdateEntity):
    _attr_translation_key = "firmware"
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS | UpdateEntityFeature.RELEASE_NOTES
    )
    _attr_release_url = VALETUDO_RELEASES_URL
    _attr_title = "Valetudo"

    def __init__(self, coordinator: ValetudoCoordinator) -> None:
        super().__init__(coordinator, "firmware")
        self._gh_release: dict[str, Any] | None = None
        self._gh_fetched = 0.0
        self._installing = False
        self._progress: int | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.hass.async_create_task(self._async_fetch_github())

    async def _async_fetch_github(self, force: bool = False) -> None:
        if not force and time.monotonic() - self._gh_fetched < GITHUB_TTL and self._gh_release:
            return
        self._gh_fetched = time.monotonic()
        try:
            async with async_get_clientsession(self.hass).get(
                VALETUDO_LATEST_RELEASE_API,
                headers={"Accept": "application/vnd.github+json"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status == 200:
                    self._gh_release = await resp.json()
                    self.async_write_ha_state()
                else:
                    _LOGGER.debug("GitHub release check: HTTP %s", resp.status)
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("GitHub release check failed: %s", err)

    @callback
    def _handle_coordinator_update(self) -> None:
        if time.monotonic() - self._gh_fetched >= GITHUB_TTL:
            self.hass.async_create_task(self._async_fetch_github())
        super()._handle_coordinator_update()

    @property
    def installed_version(self) -> str | None:
        updater = self.coordinator.data.updater or {}
        return updater.get("currentVersion") or self.coordinator.version

    @property
    def latest_version(self) -> str | None:
        updater = self.coordinator.data.updater or {}
        if updater.get("__class") in (S_APPROVAL_PENDING, S_DOWNLOADING, S_APPLY_PENDING) and updater.get("version"):
            return updater["version"]
        if self._gh_release and self._gh_release.get("tag_name"):
            return str(self._gh_release["tag_name"]).lstrip("v")
        return self.installed_version

    @property
    def release_summary(self) -> str | None:
        body = (self._gh_release or {}).get("body") or ""
        return body[:250] or None

    @property
    def in_progress(self) -> bool:
        return self._installing

    @property
    def update_percentage(self) -> int | None:
        return self._progress if self._installing else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        updater = self.coordinator.data.updater or {}
        return {"updater_state": updater.get("__class"), "busy": updater.get("busy")}

    async def async_release_notes(self) -> str | None:
        await self._async_fetch_github()
        return (self._gh_release or {}).get("body")

    # ------------------------------------------------------------- install
    async def _state(self) -> dict[str, Any]:
        return await self.coordinator.client.get("updater/state") or {}

    async def _action(self, action: str) -> None:
        await self.coordinator.client.put("updater", {"action": action}, timeout=30)

    def _set_progress(self, pct: int) -> None:
        self._progress = pct
        self.async_write_ha_state()

    async def _wait_for(self, targets: set[str], timeout: float, start: int, end: int) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            state = await self._state()
            cls = state.get("__class")
            progress = (state.get("metaData") or {}).get("progress")
            if isinstance(progress, (int, float)):
                self._set_progress(int(start + progress / 100 * (end - start)))
            if not state.get("busy"):
                if cls in targets:
                    return state
                if cls == S_ERROR:
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="updater_error", translation_placeholders={"message": str(state.get("message", "unknown"))})
            if loop.time() > deadline:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="updater_timeout", translation_placeholders={"state": str(cls)})
            await asyncio.sleep(POLL)

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """idle/error -> check -> approval pending -> download -> apply pending -> apply (reboot)."""
        self._installing = True
        self._set_progress(0)
        try:
            state = await self._state()
            if state.get("busy"):
                state = await self._wait_for(
                    {S_IDLE, S_ERROR, S_APPROVAL_PENDING, S_APPLY_PENDING, S_NO_UPDATE}, TIMEOUT_DOWNLOAD, 0, 5
                )
            cls = state.get("__class")
            if cls == S_DISABLED:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="updater_disabled")
            if cls in (S_IDLE, S_ERROR, S_NO_UPDATE):
                await self._action("check")
                # not S_IDLE: right after "check" the updater may not have left idle yet
                state = await self._wait_for({S_APPROVAL_PENDING, S_NO_UPDATE}, TIMEOUT_CHECK, 5, 15)
                cls = state.get("__class")
                if cls != S_APPROVAL_PENDING:
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_update_available")
            if cls in (S_APPROVAL_PENDING, S_DOWNLOADING):
                if cls != S_DOWNLOADING:
                    await self._action("download")
                state = await self._wait_for({S_APPLY_PENDING}, TIMEOUT_DOWNLOAD, 15, 90)
            if state.get("__class") != S_APPLY_PENDING:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="updater_unexpected_state", translation_placeholders={"state": str(state.get("__class"))})
            await self._action("apply")
            self._set_progress(100)
            _LOGGER.info("Valetudo update applied, robot is rebooting")
        except ValetudoError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="update_failed", translation_placeholders={"error": str(err)}) from err
        finally:
            self._installing = False
            self._progress = None
            self.async_write_ha_state()
            await self.coordinator.async_request_refresh()
