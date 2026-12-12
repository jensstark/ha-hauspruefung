"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME
from .coordinator import HauspruefungCoordinator


class HauspruefungEntity(CoordinatorEntity[HauspruefungCoordinator]):
    """Common entity attributes."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HauspruefungCoordinator, key: str) -> None:
        """Initialise."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=NAME,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Stay available before the first run."""
        return True
