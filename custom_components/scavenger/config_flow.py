"""Adding Scavenger: paste the code it gives you."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import BadCode, BadKey, Unreachable, read, unpack
from .const import DOMAIN

FORM = vol.Schema({vol.Required("code"): str})


class ScavengerFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _form(self, step: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                conf = unpack(user_input["code"])
                await read(async_get_clientsession(self.hass), conf)
            except BadCode:
                errors["base"] = "bad_code"
            except BadKey:
                errors["base"] = "invalid_auth"
            except Unreachable:
                errors["base"] = "cannot_connect"
            else:
                if self.source == SOURCE_REAUTH:
                    return self.async_update_reload_and_abort(self._get_reauth_entry(), data=conf)
                if self.source == SOURCE_RECONFIGURE:
                    return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=conf)
                self._async_abort_entries_match({"url": conf["url"]})
                return self.async_create_entry(title="Scavenger", data=conf)
        return self.async_show_form(step_id=step, data_schema=FORM, errors=errors)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._form("user", user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._form("reconfigure", user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._form("reauth_confirm", user_input)
