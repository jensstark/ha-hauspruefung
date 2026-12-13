"""Coordinator running the checks and keeping the last report."""

from __future__ import annotations

import logging
from collections import Counter
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .checks import CheckContext, async_run_checks
from .const import (
    CATEGORIES,
    CONF_BATTERY_THRESHOLD,
    CONF_IGNORE,
    CONF_NOTIFY_SERVICE,
    CONF_SLOW_SETUP_SECONDS,
    CONF_UNAVAILABLE_MINUTES,
    DEFAULT_BATTERY_THRESHOLD,
    DEFAULT_SLOW_SETUP_SECONDS,
    DEFAULT_UNAVAILABLE_MINUTES,
    DOMAIN,
    SEVERITIES,
)
from .issues import async_sync_issues

_LOGGER = logging.getLogger(__name__)

type HauspruefungConfigEntry = ConfigEntry[HauspruefungCoordinator]


class HauspruefungCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Runs the checks on demand and on a daily schedule."""

    config_entry: HauspruefungConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HauspruefungConfigEntry) -> None:
        """Initialise."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,
        )
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._known_keys: set[str] | None = None

    def option(self, key: str, default: Any) -> Any:
        """Return an option value."""
        return self.config_entry.options.get(key, default)

    async def async_restore(self) -> None:
        """Show the last stored report until the first run after (re)start."""
        stored = await self._store.async_load() or {}
        self._known_keys = set(stored.get("keys", []))
        if report := stored.get("report"):
            self.data = report

    async def _async_update_data(self) -> dict[str, Any]:
        if self._known_keys is None:
            stored = await self._store.async_load() or {}
            self._known_keys = set(stored.get("keys", []))

        ignore_raw = self.option(CONF_IGNORE, "")
        ignore = [p.strip() for p in ignore_raw.replace(",", "\n").splitlines() if p.strip()]
        ctx = CheckContext(
            hass=self.hass,
            battery_threshold=float(self.option(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD)),
            unavailable_minutes=int(
                self.option(CONF_UNAVAILABLE_MINUTES, DEFAULT_UNAVAILABLE_MINUTES)
            ),
            slow_setup_seconds=float(
                self.option(CONF_SLOW_SETUP_SECONDS, DEFAULT_SLOW_SETUP_SECONDS)
            ),
            ignore=ignore,
        )
        started = dt_util.utcnow()
        findings, failures = await async_run_checks(ctx)
        duration = (dt_util.utcnow() - started).total_seconds()

        items = [f.as_dict() for f in findings]
        keys = {f.key for f in findings}
        new_keys = keys - self._known_keys if self._known_keys else set()
        first_run = not self._known_keys
        for item in items:
            item["new"] = item["key"] in new_keys
        self._known_keys = keys

        report: dict[str, Any] = {
            "generated": started.isoformat(),
            "duration_s": round(duration, 2),
            "total": len(items),
            "new": len(new_keys),
            "by_severity": {
                s: c for s in SEVERITIES if (c := Counter(i["severity"] for i in items)[s])
            },
            "by_category": {
                c: n for c in CATEGORIES if (n := Counter(i["category"] for i in items)[c])
            },
            "system": ctx.extras,
            "failed_checks": failures,
            "findings": items,
        }
        await self._store.async_save({"keys": sorted(keys), "report": report})
        async_sync_issues(self.hass, items)

        notify = self.option(CONF_NOTIFY_SERVICE, "")
        if notify and new_keys and not first_run:
            await self._async_notify(notify, [i for i in items if i["new"]])
        return report

    async def _async_notify(self, service: str, new_items: list[dict[str, Any]]) -> None:
        domain, _, name = service.partition(".")
        if not name:
            domain, name = "notify", domain
        lines = [f"• {i['title']}" for i in new_items[:10]]
        if len(new_items) > 10:
            lines.append(f"… und {len(new_items) - 10} weitere")
        try:
            await self.hass.services.async_call(
                domain,
                name,
                {
                    "title": f"Hausprüfung: {len(new_items)} neue Befunde",
                    "message": "\n".join(lines),
                },
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Notification via %s failed: %s", service, err)
