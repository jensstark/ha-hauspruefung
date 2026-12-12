"""Hausprüfung: daily health report and room status for Home Assistant."""

from __future__ import annotations

from datetime import time

from homeassistant.const import Platform
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.typing import ConfigType

from .const import CONF_RUN_TIME, DEFAULT_RUN_TIME, DOMAIN
from .coordinator import HauspruefungConfigEntry, HauspruefungCoordinator
from .services import async_setup_services

PLATFORMS = [Platform.BUTTON, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
STARTUP_DELAY = 120


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HauspruefungConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = HauspruefungCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    run_at = time.fromisoformat(entry.options.get(CONF_RUN_TIME, DEFAULT_RUN_TIME))

    @callback
    def _scheduled(_now: object) -> None:
        hass.async_create_task(coordinator.async_refresh(), eager_start=False)

    entry.async_on_unload(
        async_track_time_change(
            hass, _scheduled, hour=run_at.hour, minute=run_at.minute, second=run_at.second
        )
    )

    # First run shortly after startup has settled (setup times, unavailable entities).
    @callback
    def _first_run(_now: object) -> None:
        hass.async_create_task(coordinator.async_refresh(), eager_start=False)

    @callback
    def _schedule_first(_event: object = None) -> None:
        entry.async_on_unload(async_call_later(hass, STARTUP_DELAY, _first_run))

    if hass.state is CoreState.running:
        _schedule_first()
    else:
        entry.async_on_unload(hass.bus.async_listen_once("homeassistant_started", _schedule_first))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: HauspruefungConfigEntry) -> bool:
    """Unload."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
