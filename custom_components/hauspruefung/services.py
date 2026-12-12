"""Services of Hausprüfung."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import (
    CATEGORIES,
    CONF_BATTERY_THRESHOLD,
    CONF_HAUSPLAN_DASHBOARD,
    DEFAULT_BATTERY_THRESHOLD,
    DEFAULT_HAUSPLAN_DASHBOARD,
    DOMAIN,
    SERVICE_GET_REPORT,
    SERVICE_ROOM_REPORT,
    SERVICE_RUN,
    SEVERITIES,
)
from .coordinator import HauspruefungCoordinator
from .room_report import async_room_report

FILTER_SCHEMA = {
    vol.Optional("category"): vol.All(cv.ensure_list, [vol.In(CATEGORIES)]),
    vol.Optional("severity"): vol.All(cv.ensure_list, [vol.In(SEVERITIES)]),
    vol.Optional("only_new", default=False): cv.boolean,
}
ROOM_SCHEMA = vol.Schema(
    {
        vol.Optional("room"): cv.string,
        vol.Optional("floor"): cv.string,
        vol.Optional("only_issues", default=False): cv.boolean,
    }
)


def _coordinator(hass: HomeAssistant) -> HauspruefungCoordinator:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")


def _filtered(report: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    items = report.get("findings", [])
    if cats := data.get("category"):
        items = [i for i in items if i["category"] in cats]
    if sevs := data.get("severity"):
        items = [i for i in items if i["severity"] in sevs]
    if data.get("only_new"):
        items = [i for i in items if i.get("new")]
    return {**report, "findings": items, "shown": len(items)}


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the services."""

    async def _run(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass)
        await coordinator.async_refresh()
        if coordinator.data is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="run_failed")
        return _filtered(coordinator.data, call.data) if call.return_response else None

    async def _get(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass)
        if coordinator.data is None:
            await coordinator.async_refresh()
        if coordinator.data is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="run_failed")
        return _filtered(coordinator.data, call.data)

    async def _room(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass)
        opts = coordinator.config_entry.options
        return await async_room_report(
            hass,
            opts.get(CONF_HAUSPLAN_DASHBOARD, DEFAULT_HAUSPLAN_DASHBOARD),
            float(opts.get(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD)),
            room=call.data.get("room"),
            floor=call.data.get("floor"),
            only_issues=call.data["only_issues"],
        )

    hass.services.async_register(
        DOMAIN, SERVICE_RUN, _run, vol.Schema(FILTER_SCHEMA), SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GET_REPORT, _get, vol.Schema(FILTER_SCHEMA), SupportsResponse.ONLY
    )
    hass.services.async_register(
        DOMAIN, SERVICE_ROOM_REPORT, _room, ROOM_SCHEMA, SupportsResponse.ONLY
    )
