"""Looks at Scavenger every few minutes, and says what changed."""

from __future__ import annotations

import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .changes import compare
from .client import BadKey, Unreachable, read
from .const import DOMAIN, EVENT, EVERY

_LOGGER = logging.getLogger(__name__)
type ScavengerEntry = ConfigEntry[ScavengerCoordinator]


class ScavengerCoordinator(DataUpdateCoordinator[dict]):
    config_entry: ScavengerEntry

    def __init__(self, hass: HomeAssistant, entry: ScavengerEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=EVERY)
        self.store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.known: dict | None = None
        self.messages: list[dict] = []

    async def _async_setup(self) -> None:
        self.known = await self.store.async_load()

    async def _async_update_data(self) -> dict:
        try:
            data = await read(async_get_clientsession(self.hass), dict(self.config_entry.data))
        except BadKey as err:
            raise ConfigEntryAuthFailed from err
        except Unreachable as err:
            raise UpdateFailed(str(err)) from err
        known, self.messages = compare(self.known, {"difference": data["differences"], "alert": data["alerts"]}, time.time())
        if known != self.known:
            self.known = known
            await self.store.async_save(known)
        for m in self.messages:
            self.hass.bus.async_fire(EVENT, m)
        return data
