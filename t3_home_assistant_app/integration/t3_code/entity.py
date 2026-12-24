"""What all entities have in common."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import T3CodeEntry
from .const import DOMAIN


class T3CodeEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: T3CodeEntry, key: str) -> None:
        self.client = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="T3 Code",
            manufacturer="T3 Home Assistant App (unofficial)",
            entry_type=DeviceEntryType.SERVICE,
            sw_version=(self.client.state or {}).get("t3"),
            configuration_url=f"homeassistant://{entry.data['slug']}",
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.client.listen(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self.client.state is not None and self.client.state["known"]

    @property
    def told(self) -> dict[str, Any]:
        return self.client.state or {}
