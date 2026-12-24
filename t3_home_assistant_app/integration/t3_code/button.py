"""Stops the last task given by voice or by the action."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import T3CodeEntry, ask
from .entity import T3CodeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: T3CodeEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([Stop(entry, "stop")])


class Stop(T3CodeEntity, ButtonEntity):
    async def async_press(self) -> None:
        await ask(self.client, "stop")
