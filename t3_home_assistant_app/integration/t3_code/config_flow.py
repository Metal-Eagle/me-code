"""T3 Home Assistant App announces itself. There is nothing to fill in."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from .const import DOMAIN


class T3CodeFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    _found: HassioServiceInfo

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_abort(reason="already_configured" if self._async_current_entries() else "from_app")

    async def async_step_hassio(self, discovery_info: HassioServiceInfo) -> ConfigFlowResult:
        # Home Assistant removes an entry with this id when the app takes back its announcement.
        await self.async_set_unique_id(discovery_info.uuid)
        data = {name: discovery_info.config[name] for name in ("host", "port", "key", "slug")}
        for entry in self._async_current_entries(include_ignore=False):
            # The app was installed again, or has another address.
            if entry.data != data or entry.unique_id != discovery_info.uuid:
                self.hass.config_entries.async_update_entry(entry, data=data, unique_id=discovery_info.uuid)
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_abort(reason="already_configured")
        self._abort_if_unique_id_configured()
        self._found, self._data = discovery_info, data
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="T3 Home Assistant App", data=self._data)
        self._set_confirm_only()
        return self.async_show_form(step_id="hassio_confirm", description_placeholders={"addon": self._found.name})
