"""Config flow: manual host entry, zeroconf discovery (_valetudo._tcp), reauth, reconfigure, options."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import ValetudoAuthError, ValetudoClient, ValetudoError
from .const import CONF_SSE, DOMAIN


async def _probe(hass, host: str, username: str | None, password: str | None) -> dict[str, Any]:
    client = ValetudoClient(async_get_clientsession(hass), host, username, password)
    valetudo = await client.get("valetudo")
    robot = await client.get("robot")
    if not isinstance(valetudo, dict) or "systemId" not in valetudo:
        raise ValetudoError("Not a Valetudo instance")
    return {"system_id": valetudo["systemId"], "robot": robot}


class ValetudoRestFlowHandler(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._name: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return ValetudoRestOptionsFlow()

    def _schema(self, defaults: Mapping[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, self._host or "")): str,
                vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
            }
        )

    async def _validate(self, user_input: dict[str, Any], errors: dict[str, str]) -> dict[str, Any] | None:
        try:
            return await _probe(
                self.hass,
                user_input[CONF_HOST],
                user_input.get(CONF_USERNAME) or None,
                user_input.get(CONF_PASSWORD) or None,
            )
        except ValetudoAuthError:
            errors["base"] = "invalid_auth"
        except ValetudoError:
            errors["base"] = "cannot_connect"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            info = await self._validate(user_input, errors)
            if info:
                await self.async_set_unique_id(info["system_id"])
                self._abort_if_unique_id_configured(updates={CONF_HOST: user_input[CONF_HOST]})
                robot = info["robot"] or {}
                title = self._name or f"{robot.get('manufacturer', '')} {robot.get('modelName', '')}".strip()
                return self.async_create_entry(title=title or "Valetudo", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=self._schema(user_input or {}), errors=errors
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        props = discovery_info.properties or {}
        system_id = props.get("id")
        self._host = discovery_info.host
        if system_id:
            await self.async_set_unique_id(system_id)
            self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
        else:
            # an older Valetudo announces no ID: at least don't offer a robot that is set up at this address
            self._async_abort_entries_match({CONF_HOST: self._host})
        self._name = props.get("name") or (discovery_info.hostname or "").removesuffix(".local.") or None
        model = f"{props.get('manufacturer', '')} {props.get('model', '')}".strip()
        self.context["title_placeholders"] = {"name": self._name or model or self._host}
        return await self.async_step_user()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            if await self._validate(data, errors):
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")): str,
                    vol.Optional(CONF_PASSWORD, default=""): str,
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_PASSWORD) and user_input.get(CONF_USERNAME) == entry.data.get(CONF_USERNAME):
                user_input = {**user_input, CONF_PASSWORD: entry.data.get(CONF_PASSWORD, "")}
            info = await self._validate(user_input, errors)
            if info:
                await self.async_set_unique_id(info["system_id"])
                self._abort_if_unique_id_mismatch(reason="wrong_robot")
                return self.async_update_reload_and_abort(entry, data=user_input)
        return self.async_show_form(
            step_id="reconfigure", data_schema=self._schema(user_input or entry.data), errors=errors
        )


class ValetudoRestOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Required(CONF_SSE, default=self.config_entry.options.get(CONF_SSE, True)): bool}
            ),
        )
