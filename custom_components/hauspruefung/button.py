"""Button to run the checks now."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HauspruefungConfigEntry
from .entity import HauspruefungEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HauspruefungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the button."""
    async_add_entities([RunButton(entry.runtime_data)])


class RunButton(HauspruefungEntity, ButtonEntity):
    """Run the checks now."""

    def __init__(self, coordinator: Any) -> None:
        """Initialise."""
        super().__init__(coordinator, "run_now")

    async def async_press(self) -> None:
        """Run."""
        await self.coordinator.async_refresh()
