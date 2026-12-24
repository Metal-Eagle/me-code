"""Whether an agent waits for you."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import T3CodeEntry
from .entity import T3CodeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: T3CodeEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([NeedsYou(entry, "needs_you")])


class NeedsYou(T3CodeEntity, BinarySensorEntity):
    @property
    def is_on(self) -> bool:
        return bool(self.told.get("waiting"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"threads": self.told.get("waiting", [])}
