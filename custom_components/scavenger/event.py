"""The latest change, for the logbook. Automations should use the scavenger_change event, which misses none."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ScavengerEntry
from .entity import ScavengerEntity


async def async_setup_entry(hass: HomeAssistant, entry: ScavengerEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([Change(entry.runtime_data, "change")])


class Change(ScavengerEntity, EventEntity):
    _attr_event_types = ["difference", "difference_resolved", "alert", "alert_resolved"]

    @callback
    def _handle_coordinator_update(self) -> None:
        for m in self.coordinator.messages if self.coordinator.last_update_success else []:
            self._trigger_event(m["type"], {"title": m["title"], "explanation": m["explanation"]})
            self.async_write_ha_state()
        self.async_write_ha_state()
