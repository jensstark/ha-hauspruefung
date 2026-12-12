"""Config flow for Hausprüfung."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_BATTERY_THRESHOLD,
    CONF_HAUSPLAN_DASHBOARD,
    CONF_IGNORE,
    CONF_NOTIFY_SERVICE,
    CONF_RUN_TIME,
    CONF_SLOW_SETUP_SECONDS,
    CONF_UNAVAILABLE_MINUTES,
    DEFAULT_BATTERY_THRESHOLD,
    DEFAULT_HAUSPLAN_DASHBOARD,
    DEFAULT_RUN_TIME,
    DEFAULT_SLOW_SETUP_SECONDS,
    DEFAULT_UNAVAILABLE_MINUTES,
    DOMAIN,
    NAME,
)


def _schema(opts: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_RUN_TIME, default=opts.get(CONF_RUN_TIME, DEFAULT_RUN_TIME)
            ): selector.TimeSelector(),
            vol.Required(
                CONF_BATTERY_THRESHOLD,
                default=opts.get(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, step=1, unit_of_measurement="%")
            ),
            vol.Required(
                CONF_UNAVAILABLE_MINUTES,
                default=opts.get(CONF_UNAVAILABLE_MINUTES, DEFAULT_UNAVAILABLE_MINUTES),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=10080, step=5, unit_of_measurement="min")
            ),
            vol.Required(
                CONF_SLOW_SETUP_SECONDS,
                default=opts.get(CONF_SLOW_SETUP_SECONDS, DEFAULT_SLOW_SETUP_SECONDS),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=300, step=0.5, unit_of_measurement="s")
            ),
            vol.Optional(
                CONF_IGNORE, description={"suggested_value": opts.get(CONF_IGNORE, "")}
            ): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional(
                CONF_NOTIFY_SERVICE,
                description={"suggested_value": opts.get(CONF_NOTIFY_SERVICE, "")},
            ): selector.TextSelector(),
            vol.Required(
                CONF_HAUSPLAN_DASHBOARD,
                default=opts.get(CONF_HAUSPLAN_DASHBOARD, DEFAULT_HAUSPLAN_DASHBOARD),
            ): selector.TextSelector(),
        }
    )


class HauspruefungConfigFlow(ConfigFlow, domain=DOMAIN):
    """Single-instance config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Create the entry."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HauspruefungOptionsFlow:
        """Options."""
        return HauspruefungOptionsFlow()


class HauspruefungOptionsFlow(OptionsFlowWithReload):
    """Options flow."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init", data_schema=_schema(dict(self.config_entry.options))
        )
