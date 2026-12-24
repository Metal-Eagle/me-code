"""T3 Code, as a device. T3 Home Assistant App puts this here and gives it what it knows."""

from __future__ import annotations

import asyncio
from pathlib import Path

import voluptuous as vol
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .client import AppClient, Away, Refused
from .const import DOMAIN

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
ICONS = f"/{DOMAIN}/icons.js"
WITHOUT_DEVICE = (
    "sensor.t3_code_running",
    "sensor.t3_code_waiting",
    "sensor.t3_code_last_result",
    "binary_sensor.t3_code_needs_you",
)
"""The app shows these itself when there is no integration. The names must be free for the real ones."""

type T3CodeEntry = ConfigEntry[AppClient]


async def ask(client: AppClient, what: str, **more: str) -> str:
    """Have the app do something, with an error Home Assistant can show."""
    try:
        return await client.ask(what, **more)
    except Away as err:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="away") from err
    except Refused as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="refused", translation_placeholders={"reason": str(err)}
        ) from err


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    version = (await async_get_integration(hass, DOMAIN)).version
    await hass.http.async_register_static_paths(
        [StaticPathConfig(ICONS, str(Path(__file__).with_name("www") / "icons.js"), True)]
    )
    add_extra_js_url(hass, f"{ICONS}?{version}")

    async def start_task(call: ServiceCall) -> ServiceResponse:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                return {"text": await ask(entry.runtime_data, "start", text=call.data["text"])}
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="away")

    hass.services.async_register(
        DOMAIN,
        "start_task",
        start_task,
        schema=vol.Schema({vol.Required("text"): vol.All(cv.string, vol.Length(min=1, max=4000))}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: T3CodeEntry) -> bool:
    client = AppClient(async_get_clientsession(hass), entry.data["host"], entry.data["port"], entry.data["key"])
    job = entry.async_create_background_task(hass, client.run(), "T3 Code connection")
    entry.async_on_unload(client.stop)
    try:
        async with asyncio.timeout(10):
            await client.ready.wait()
    except TimeoutError as err:
        job.cancel()
        raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="away") from err
    entry.runtime_data = client
    known = er.async_get(hass)
    for entity in WITHOUT_DEVICE:
        if known.async_get(entity) is None:
            hass.states.async_remove(entity)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: T3CodeEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
