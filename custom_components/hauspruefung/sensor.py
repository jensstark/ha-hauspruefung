"""Sensors of Hausprüfung."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import MAX_ATTRIBUTE_FINDINGS
from .coordinator import HauspruefungConfigEntry
from .entity import HauspruefungEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HauspruefungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            FindingsSensor(coordinator),
            NewFindingsSensor(coordinator),
            LastRunSensor(coordinator),
        ]
    )


class FindingsSensor(HauspruefungEntity, SensorEntity):
    """Number of findings, with a compact list as attributes."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Befunde"
    _unrecorded_attributes = frozenset({"findings", "by_severity", "by_category", "failed_checks"})

    def __init__(self, coordinator: Any) -> None:
        """Initialise."""
        super().__init__(coordinator, "findings")

    @property
    def native_value(self) -> int | None:
        """Total findings."""
        data = self.coordinator.data
        return data["total"] if data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Compact findings list."""
        data = self.coordinator.data
        if not data:
            return None
        return {
            "by_severity": data["by_severity"],
            "by_category": data["by_category"],
            "failed_checks": data["failed_checks"],
            "findings": [
                {"severity": f["severity"], "title": f["title"], "new": f["new"]}
                for f in data["findings"][:MAX_ATTRIBUTE_FINDINGS]
            ],
        }


class NewFindingsSensor(HauspruefungEntity, SensorEntity):
    """Findings new since the previous run."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Befunde"

    def __init__(self, coordinator: Any) -> None:
        """Initialise."""
        super().__init__(coordinator, "new_findings")

    @property
    def native_value(self) -> int | None:
        """New findings."""
        data = self.coordinator.data
        return data["new"] if data else None


class LastRunSensor(HauspruefungEntity, SensorEntity):
    """Timestamp of the last run."""

    _attr_device_class = "timestamp"

    def __init__(self, coordinator: Any) -> None:
        """Initialise."""
        super().__init__(coordinator, "last_run")

    @property
    def native_value(self) -> Any:
        """Last run."""
        data = self.coordinator.data
        return dt_util.parse_datetime(data["generated"]) if data else None
