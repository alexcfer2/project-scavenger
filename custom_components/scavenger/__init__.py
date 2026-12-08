"""Scavenger for Home Assistant: what's different from your network's design, and what needs a look."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import ScavengerCoordinator, ScavengerEntry

PLATFORMS = [Platform.EVENT, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ScavengerEntry) -> bool:
    entry.runtime_data = ScavengerCoordinator(hass, entry)
    await entry.runtime_data.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ScavengerEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ScavengerEntry) -> None:
    await ScavengerCoordinator(hass, entry).store.async_remove()
