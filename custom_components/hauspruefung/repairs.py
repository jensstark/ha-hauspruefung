"""Fix flows for Hausprüfung repairs."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN


class HauspruefungFixFlow(RepairsFlow):
    """Confirm, then remove orphaned entities or reload a config entry."""

    def __init__(self, issue_id: str, data: dict[str, Any]) -> None:
        """Initialise."""
        self._issue_id = issue_id
        self._data = data

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Start."""
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Ask for confirmation, then fix."""
        if user_input is None:
            issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self._issue_id)
            placeholders = (issue.translation_placeholders if issue else None) or {}
            return self.async_show_form(
                step_id="confirm",
                data_schema=vol.Schema({}),
                description_placeholders=placeholders,
            )

        fix = self._data.get("fix")
        if fix == "remove_entities":
            ent_reg = er.async_get(self.hass)
            for entity_id in self._data.get("entities", []):
                if ent_reg.async_get(entity_id):
                    ent_reg.async_remove(entity_id)
                self.hass.states.async_remove(entity_id)
        elif fix == "reload_entry":
            entry_id = self._data.get("entry_id")
            if entry_id and self.hass.config_entries.async_get_entry(entry_id):
                await self.hass.config_entries.async_reload(entry_id)
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Create the fix flow."""
    return HauspruefungFixFlow(issue_id, data or {})
