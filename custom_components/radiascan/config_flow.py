"""Config and options flows of the RadiaScan integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import (
    CONF_DOSE_RATE_UNIT,
    CONF_SCREEN_REFRESH_SECONDS,
    CONF_SERIAL_NUMBER,
    CONF_SYNC_TIME,
    DEFAULT_DOSE_RATE_UNIT,
    DEFAULT_SCREEN_REFRESH_SECONDS,
    DEFAULT_SYNC_TIME,
    DOMAIN,
    DOSE_RATE_UNITS,
    MAX_SCREEN_REFRESH_SECONDS,
    MODEL,
)
from .coordinator import RadiaScanConfigEntry
from .device import DeviceInfo, RadiaScanClient, RadiaScanConnectionError, RadiaScanError


def _read_device_info() -> DeviceInfo:
    """Open the dosimeter just long enough to identify it."""
    client = RadiaScanClient.open()
    try:
        return client.read_device_info()
    finally:
        client.close()


class RadiaScanConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds the dosimeter plugged into this machine."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                device_info = await self.hass.async_add_executor_job(_read_device_info)
            except RadiaScanConnectionError:
                errors["base"] = "cannot_connect"
            except RadiaScanError:
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(device_info.hardware_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=MODEL, data=user_input)

        # The serial number is printed on the device; it cannot be read over USB.
        schema = vol.Schema({vol.Optional(CONF_SERIAL_NUMBER): str})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: RadiaScanConfigEntry) -> OptionsFlow:
        return RadiaScanOptionsFlow()


class RadiaScanOptionsFlow(OptionsFlow):
    """Options that change how Home Assistant presents the device."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DOSE_RATE_UNIT,
                    default=options.get(CONF_DOSE_RATE_UNIT, DEFAULT_DOSE_RATE_UNIT),
                ): SelectSelector(SelectSelectorConfig(options=DOSE_RATE_UNITS)),
                vol.Required(
                    CONF_SYNC_TIME, default=options.get(CONF_SYNC_TIME, DEFAULT_SYNC_TIME)
                ): bool,
                vol.Required(
                    CONF_SCREEN_REFRESH_SECONDS,
                    default=options.get(
                        CONF_SCREEN_REFRESH_SECONDS, DEFAULT_SCREEN_REFRESH_SECONDS
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=MAX_SCREEN_REFRESH_SECONDS,
                        step=1,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
