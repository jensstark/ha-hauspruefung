"""Hausprüfung: daily health report and room status for Home Assistant."""

from __future__ import annotations

from datetime import time

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import CONF_RUN_TIME, DEFAULT_RUN_TIME, DOMAIN
from .coordinator import HauspruefungConfigEntry, HauspruefungCoordinator
from .issues import async_sync_issues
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
    await coordinator.async_restore()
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
    def _schedule_first(_hass: HomeAssistant) -> None:
        entry.async_on_unload(async_call_later(hass, STARTUP_DELAY, _first_run))

    entry.async_on_unload(async_at_started(hass, _schedule_first))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: HauspruefungConfigEntry) -> bool:
    """Unload."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: HauspruefungConfigEntry) -> None:
    """Delete our repairs when the integration is removed."""
    async_sync_issues(hass, [])
