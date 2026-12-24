"""How many threads are running and waiting, and how the last one ended."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import T3CodeEntry
from .entity import T3CodeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: T3CodeEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([Threads(entry, "running"), Threads(entry, "waiting"), LastResult(entry, "last_result")])


class Threads(T3CodeEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        return len(self.told.get(self.translation_key, []))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"threads": self.told.get(self.translation_key, [])}


class LastResult(T3CodeEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["completed", "failed", "interrupted", "cancelled", "lost"]

    @property
    def native_value(self) -> str | None:
        status = (self.told.get("last") or {}).get("status")
        return status if status in self._attr_options else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {name: value for name, value in (self.told.get("last") or {}).items() if name != "status"}
