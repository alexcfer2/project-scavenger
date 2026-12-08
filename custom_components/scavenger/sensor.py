"""How many differences and alerts there are, and what they say."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfDataRate
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ScavengerEntry
from .entity import ScavengerEntity

MOST = 20


async def async_setup_entry(hass: HomeAssistant, entry: ScavengerEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([ListSensor(c, "differences"), ListSensor(c, "alerts"), Devices(c, "devices"),
                        InternetSpeed(c, "internet_download", "down"), InternetSpeed(c, "internet_upload", "up")])


class ListSensor(ScavengerEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"items"})

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data[self.translation_key])

    @property
    def extra_state_attributes(self) -> dict:
        found = self.coordinator.data[self.translation_key][:MOST]
        out: dict = {"items": [{"title": i["title"], "explanation": i["explanation"], "kind": i["kind"]} for i in found]}
        if self.translation_key == "differences":
            out["has_design"] = self.coordinator.data.get("design", False)
        return out


class Devices(ScavengerEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.get("devices")


class InternetSpeed(ScavengerEntity, SensorEntity):
    """The latest of Scavenger's internet tests."""

    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator, key: str, part: str) -> None:
        super().__init__(coordinator, key)
        self.part = part

    @property
    def native_value(self) -> float | None:
        return (self.coordinator.data.get("internet") or {}).get(self.part)

    @property
    def extra_state_attributes(self) -> dict:
        return {"tested": (self.coordinator.data.get("internet") or {}).get("at")}
