"""The individual checks of Hausprüfung.

Every check is a coroutine taking the context and returning a list of findings.
A check that fails (for instance because an internal Home Assistant API
changed) produces a single finding about itself instead of breaking the run.
"""

from __future__ import annotations

import fnmatch
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_get_setup_timings
from homeassistant.util import dt as dt_util

from .const import (
    ALWAYS_IGNORED_DOMAINS,
    CAT_AUTOMATIONS,
    CAT_ENTITIES,
    CAT_INTEGRATIONS,
    CAT_SYSTEM,
    DOMAIN,
    LOOKBACK_HOURS,
    SEVERITY_ERROR,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    TOP_WRITERS,
)

_LOGGER = logging.getLogger(__name__)

WARNING_PLATFORMS = frozenset({"nina", "dwd_weather_warnings", "meteoalarm", "weatheralerts"})


@dataclass(slots=True)
class Finding:
    """One finding of a check."""

    check: str
    category: str
    severity: str
    title: str
    subject: str
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Stable identity used to detect new findings."""
        return f"{self.check}:{self.subject}"

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        data = asdict(self)
        data["key"] = self.key
        return data


@dataclass(slots=True)
class CheckContext:
    """Settings and helpers shared by all checks."""

    hass: HomeAssistant
    battery_threshold: float
    unavailable_minutes: int
    slow_setup_seconds: float
    ignore: list[str]
    now: datetime = field(default_factory=dt_util.utcnow)
    extras: dict[str, Any] = field(default_factory=dict)

    def ignored(self, *candidates: str | None) -> bool:
        """Return True if any candidate matches an ignore pattern."""
        for cand in candidates:
            if not cand:
                continue
            low = cand.lower()
            for pattern in self.ignore:
                if fnmatch.fnmatchcase(low, pattern.lower()):
                    return True
        return False


CheckFunc = Callable[[CheckContext], Awaitable[list[Finding]]]


def _device_name(device: dr.DeviceEntry | None) -> str | None:
    if device is None:
        return None
    return device.name_by_user or device.name


# ---------------------------------------------------------------------------
# Entities and devices
# ---------------------------------------------------------------------------


async def check_unavailable(ctx: CheckContext) -> list[Finding]:
    """Enabled entities that have been unavailable for a while, grouped by device."""
    hass = ctx.hass
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    limit = ctx.now - timedelta(minutes=ctx.unavailable_minutes)
    by_device: dict[str, list[dict[str, Any]]] = {}
    loose: list[Finding] = []

    for state in hass.states.async_all():
        if state.state != STATE_UNAVAILABLE or state.domain in ALWAYS_IGNORED_DOMAINS:
            continue
        if state.attributes.get("restored"):
            continue  # reported by check_orphaned
        if state.last_changed > limit:
            continue
        entry = ent_reg.async_get(state.entity_id)
        device = dev_reg.async_get(entry.device_id) if entry and entry.device_id else None
        if device and device.disabled_by:
            continue
        if ctx.ignored(state.entity_id, _device_name(device), entry.platform if entry else None):
            continue
        item = {
            "entity_id": state.entity_id,
            "since": state.last_changed.isoformat(),
            "hours": round((ctx.now - state.last_changed).total_seconds() / 3600, 1),
        }
        if device:
            by_device.setdefault(device.id, []).append(item)
        else:
            loose.append(
                Finding(
                    "unavailable_entity",
                    CAT_ENTITIES,
                    SEVERITY_WARNING,
                    f"{state.name} nicht verfügbar",
                    state.entity_id,
                    item,
                )
            )

    findings: list[Finding] = []
    for device_id, items in by_device.items():
        device = dev_reg.async_get(device_id)
        total = len(er.async_entries_for_device(ent_reg, device_id))
        whole = len(items) >= total
        findings.append(
            Finding(
                "unavailable_device" if whole else "unavailable_entities",
                CAT_ENTITIES,
                SEVERITY_WARNING,
                f"{_device_name(device)}: "
                + (
                    "Gerät nicht verfügbar"
                    if whole
                    else f"{len(items)} von {total} Entitäten nicht verfügbar"
                ),
                device_id,
                {
                    "device": _device_name(device),
                    "area_id": device.area_id if device else None,
                    "since": min(i["since"] for i in items),
                    "entities": [i["entity_id"] for i in items],
                },
            )
        )
    return findings + loose


async def check_orphaned(ctx: CheckContext) -> list[Finding]:
    """Registry entries restored at startup that no integration provides anymore.

    Grouped per integration. Entities of config entries that are not loaded are
    skipped: check_config_entries reports the entry itself.
    """
    hass = ctx.hass
    ent_reg = er.async_get(hass)
    groups: dict[str, list[str]] = {}
    for state in hass.states.async_all():
        if not state.attributes.get("restored"):
            continue
        if ctx.ignored(state.entity_id):
            continue
        entry = ent_reg.async_get(state.entity_id)
        platform = entry.platform if entry else "unknown"
        if entry and entry.config_entry_id:
            cfg = hass.config_entries.async_get_entry(entry.config_entry_id)
            if cfg is not None and cfg.state is not ConfigEntryState.LOADED:
                continue
        if ctx.ignored(platform):
            continue
        groups.setdefault(platform, []).append(state.entity_id)
    return [
        Finding(
            "orphaned_entities",
            CAT_ENTITIES,
            SEVERITY_INFO,
            f"{platform}: {len(ids)} verwaiste Entitäten (von der Integration nicht mehr "
            "bereitgestellt)",
            platform,
            {"platform": platform, "entities": sorted(ids)},
        )
        for platform, ids in sorted(groups.items())
    ]


async def check_batteries(ctx: CheckContext) -> list[Finding]:
    """Battery sensors below the threshold and battery-low binary sensors."""
    hass = ctx.hass
    findings: list[Finding] = []
    for state in hass.states.async_all(("sensor", "binary_sensor")):
        if state.attributes.get("device_class") != "battery":
            continue
        if ctx.ignored(state.entity_id):
            continue
        if state.domain == "binary_sensor":
            if state.state != STATE_ON:
                continue
            level: float | None = None
        else:
            try:
                level = float(state.state)
            except ValueError:
                continue
            if level >= ctx.battery_threshold:
                continue
        findings.append(
            Finding(
                "battery_low",
                CAT_ENTITIES,
                SEVERITY_WARNING if level is None or level >= 10 else SEVERITY_ERROR,
                f"{state.name}: Batterie {'schwach' if level is None else f'{level:g} %'}",
                state.entity_id,
                {"entity_id": state.entity_id, "level": level},
            )
        )
    return findings


async def check_problem_sensors(ctx: CheckContext) -> list[Finding]:
    """Binary sensors of class problem/safety/smoke/moisture/gas/co that are on."""
    hass = ctx.hass
    classes = {"problem", "safety", "smoke", "moisture", "gas", "carbon_monoxide"}
    ent_reg = er.async_get(hass)
    findings: list[Finding] = []
    for state in hass.states.async_all("binary_sensor"):
        if state.state != STATE_ON or state.attributes.get("device_class") not in classes:
            continue
        entry = ent_reg.async_get(state.entity_id)
        if entry and entry.platform in WARNING_PLATFORMS:
            continue  # weather/civil-protection warnings are not house problems
        if ctx.ignored(state.entity_id):
            continue
        findings.append(
            Finding(
                "problem_sensor",
                CAT_ENTITIES,
                SEVERITY_ERROR
                if state.attributes.get("device_class") != "problem"
                else SEVERITY_WARNING,
                f"{state.name} meldet „{state.attributes.get('device_class')}“",
                state.entity_id,
                {"entity_id": state.entity_id, "since": state.last_changed.isoformat()},
            )
        )
    return findings


# ---------------------------------------------------------------------------
# Automations and scripts
# ---------------------------------------------------------------------------


def _referenced_entities(hass: HomeAssistant, entity_id: str) -> list[str]:
    domain = entity_id.split(".", 1)[0]
    if domain == "automation":
        from homeassistant.components.automation import entities_in_automation

        return entities_in_automation(hass, entity_id)
    from homeassistant.components.script import entities_in_script

    return entities_in_script(hass, entity_id)


async def check_automation_refs(ctx: CheckContext) -> list[Finding]:
    """Automations/scripts that are unavailable or reference missing entities."""
    hass = ctx.hass
    ent_reg = er.async_get(hass)
    findings: list[Finding] = []
    for state in hass.states.async_all(("automation", "script")):
        if ctx.ignored(state.entity_id):
            continue
        if state.state == STATE_UNAVAILABLE:
            findings.append(
                Finding(
                    "automation_unavailable",
                    CAT_AUTOMATIONS,
                    SEVERITY_ERROR,
                    f"{state.name} nicht verfügbar (Konfigurationsfehler?)",
                    state.entity_id,
                    {"entity_id": state.entity_id},
                )
            )
            continue
        try:
            refs = _referenced_entities(hass, state.entity_id)
        except Exception:
            _LOGGER.debug("Could not read references of %s", state.entity_id, exc_info=True)
            continue
        missing = sorted(
            ref
            for ref in refs
            if hass.states.get(ref) is None
            and ent_reg.async_get(ref) is None
            and not ref.startswith("scene.")  # often created at runtime by scene.create
        )
        disabled = sorted(
            ref
            for ref in refs
            if (e := ent_reg.async_get(ref)) is not None and e.disabled_by is not None
        )
        if missing or disabled:
            findings.append(
                Finding(
                    "automation_missing_refs",
                    CAT_AUTOMATIONS,
                    SEVERITY_INFO
                    if state.state == "off"
                    else (SEVERITY_ERROR if missing else SEVERITY_WARNING),
                    f"{state.name}{' (aus)' if state.state == 'off' else ''} verweist auf "
                    + ", ".join(
                        p
                        for p in (
                            f"{len(missing)} fehlende" if missing else "",
                            f"{len(disabled)} deaktivierte" if disabled else "",
                        )
                        if p
                    )
                    + " Entitäten",
                    state.entity_id,
                    {"entity_id": state.entity_id, "missing": missing, "disabled": disabled},
                )
            )
    return findings


async def check_traces(ctx: CheckContext) -> list[Finding]:
    """Automation/script runs with an error in the lookback window."""
    hass = ctx.hass
    if "trace_store" not in hass.data:
        return []  # trace integration not loaded (no automations/scripts)
    from homeassistant.components.trace.util import async_list_traces

    since = ctx.now - timedelta(hours=LOOKBACK_HOURS)
    errors: dict[str, dict[str, Any]] = {}
    for domain in ("automation", "script"):
        for trace in await async_list_traces(hass, domain, None):
            if not trace.get("error") and trace.get("script_execution") not in (
                "error",
                "failed_single",
            ):
                continue
            start = trace.get("timestamp", {}).get("start")
            if isinstance(start, str):
                start = dt_util.parse_datetime(start)
            if start is None or start < since:
                continue
            item_id = trace.get("item_id")
            entity_id = _entity_for_item(hass, domain, item_id)
            if ctx.ignored(entity_id):
                continue
            entry = errors.setdefault(
                entity_id,
                {"entity_id": entity_id, "count": 0, "last": None, "error": None, "run_id": None},
            )
            entry["count"] += 1
            if entry["last"] is None or start.isoformat() > entry["last"]:
                entry["last"] = start.isoformat()
                entry["error"] = trace.get("error") or trace.get("script_execution")
                entry["run_id"] = trace.get("run_id")
    return [
        Finding(
            "automation_errors",
            CAT_AUTOMATIONS,
            SEVERITY_ERROR,
            f"{_friendly(hass, eid)}: {data['count']}× Fehler in {LOOKBACK_HOURS} h",
            eid,
            data,
        )
        for eid, data in errors.items()
    ]


def _entity_for_item(hass: HomeAssistant, domain: str, item_id: str | None) -> str:
    if domain == "script":
        return f"script.{item_id}"
    for state in hass.states.async_all("automation"):
        if state.attributes.get("id") == item_id:
            return state.entity_id
    return f"automation.{item_id}"


def _friendly(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    return state.name if state else entity_id


# ---------------------------------------------------------------------------
# Integrations
# ---------------------------------------------------------------------------

_BAD_STATES = {
    ConfigEntryState.SETUP_ERROR: SEVERITY_ERROR,
    ConfigEntryState.SETUP_RETRY: SEVERITY_WARNING,
    ConfigEntryState.MIGRATION_ERROR: SEVERITY_ERROR,
    ConfigEntryState.FAILED_UNLOAD: SEVERITY_WARNING,
    ConfigEntryState.NOT_LOADED: SEVERITY_WARNING,
}


async def check_config_entries(ctx: CheckContext) -> list[Finding]:
    """Config entries that are enabled but not loaded."""
    findings: list[Finding] = []
    for entry in ctx.hass.config_entries.async_entries():
        if entry.disabled_by or entry.source == "ignore":
            continue
        severity = _BAD_STATES.get(entry.state)
        if severity is None:
            continue
        if ctx.ignored(entry.domain, entry.title):
            continue
        findings.append(
            Finding(
                "config_entry_not_loaded",
                CAT_INTEGRATIONS,
                severity,
                f"{entry.title} ({entry.domain}): {entry.state.value}",
                entry.entry_id,
                {
                    "domain": entry.domain,
                    "title": entry.title,
                    "state": entry.state.value,
                    "reason": entry.reason,
                },
            )
        )
    return findings


async def check_setup_times(ctx: CheckContext) -> list[Finding]:
    """Integrations whose setup took longer than the threshold."""
    timings = async_get_setup_timings(ctx.hass)
    ctx.extras["setup_times"] = {
        d: round(t, 1) for d, t in sorted(timings.items(), key=lambda x: -x[1])[:10]
    }
    return [
        Finding(
            "slow_setup",
            CAT_INTEGRATIONS,
            SEVERITY_INFO,
            f"{domain} brauchte beim Start {secs:.1f} s",
            domain,
            {"domain": domain, "seconds": round(secs, 1)},
        )
        for domain, secs in sorted(timings.items(), key=lambda x: -x[1])
        if secs >= ctx.slow_setup_seconds and not ctx.ignored(domain)
    ]


async def check_repairs(ctx: CheckContext) -> list[Finding]:
    """Active (not dismissed) repair issues."""
    findings: list[Finding] = []
    for issue in ir.async_get(ctx.hass).issues.values():
        if not issue.active or issue.dismissed_version is not None:
            continue
        if issue.domain == DOMAIN or ctx.ignored(issue.domain, issue.issue_id):
            continue
        findings.append(
            Finding(
                "repair_issue",
                CAT_INTEGRATIONS,
                SEVERITY_ERROR
                if issue.severity in (ir.IssueSeverity.ERROR, ir.IssueSeverity.CRITICAL)
                else SEVERITY_WARNING,
                f"Reparatur offen: {issue.domain} / {issue.translation_key or issue.issue_id}",
                f"{issue.domain}.{issue.issue_id}",
                {
                    "domain": issue.domain,
                    "issue_id": issue.issue_id,
                    "translation_key": issue.translation_key,
                    "placeholders": issue.translation_placeholders,
                    "breaks_in": issue.breaks_in_ha_version,
                },
            )
        )
    return findings


async def check_updates(ctx: CheckContext) -> list[Finding]:
    """Pending updates (update entities that are on)."""
    findings: list[Finding] = []
    for state in ctx.hass.states.async_all("update"):
        if state.state != STATE_ON or ctx.ignored(state.entity_id):
            continue
        if state.attributes.get("skipped_version") == state.attributes.get("latest_version"):
            continue
        findings.append(
            Finding(
                "update_available",
                CAT_INTEGRATIONS,
                SEVERITY_INFO,
                f"Update: {state.name} {state.attributes.get('installed_version')} → "
                f"{state.attributes.get('latest_version')}",
                state.entity_id,
                {
                    "entity_id": state.entity_id,
                    "installed": state.attributes.get("installed_version"),
                    "latest": state.attributes.get("latest_version"),
                },
            )
        )
    return findings


# ---------------------------------------------------------------------------
# System
# ---------------------------------------------------------------------------


async def check_log_errors(ctx: CheckContext) -> list[Finding]:
    """ERROR/CRITICAL entries in the system log within the lookback window."""
    handler = ctx.hass.data.get("system_log")
    if handler is None:
        return []
    since = (ctx.now - timedelta(hours=LOOKBACK_HOURS)).timestamp()
    findings: list[Finding] = []
    for rec in handler.records.to_list():
        if rec.get("level") not in ("ERROR", "CRITICAL"):
            continue
        if (rec.get("timestamp") or 0) < since:
            continue
        name = rec.get("name", "")
        if ctx.ignored(name):
            continue
        msg = (rec.get("message") or [""])[0]
        source = rec.get("source") or ("", 0)
        findings.append(
            Finding(
                "log_error",
                CAT_SYSTEM,
                SEVERITY_WARNING,
                f"Log: {name}: {msg[:120]}",
                f"{name}:{source[0]}:{source[1]}",
                {
                    "logger": name,
                    "message": msg[:500],
                    "count": rec.get("count"),
                    "source": list(source),
                    "last": dt_util.utc_from_timestamp(rec["timestamp"]).isoformat(),
                },
            )
        )
    return findings


async def check_backup(ctx: CheckContext) -> list[Finding]:
    """Age of the last successful automatic backup."""
    state = ctx.hass.states.get("sensor.backup_last_successful_automatic_backup")
    if state is None:
        return []
    last = (
        dt_util.parse_datetime(state.state)
        if state.state
        not in (
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
        )
        else None
    )
    ctx.extras["last_backup"] = last.isoformat() if last else None
    if last is not None and ctx.now - last < timedelta(hours=36):
        return []
    return [
        Finding(
            "backup_old",
            CAT_SYSTEM,
            SEVERITY_ERROR,
            "Letzte automatische Sicherung "
            + (f"vor {(ctx.now - last).days} Tagen" if last else "unbekannt"),
            "backup",
            {"last": last.isoformat() if last else None},
        )
    ]


async def check_recorder(ctx: CheckContext) -> list[Finding]:
    """Database size and the entities that wrote the most states."""
    hass = ctx.hass
    from homeassistant.components.recorder import get_instance

    instance = get_instance(hass)
    url = instance.db_url
    size_mb: float | None = None
    if url.startswith("sqlite:///"):
        path = url.removeprefix("sqlite:///")
        size_mb = await hass.async_add_executor_job(
            lambda: os.path.getsize(path) / 1e6 if os.path.exists(path) else None
        )
    since = (ctx.now - timedelta(hours=LOOKBACK_HOURS)).timestamp()

    def _query() -> list[tuple[str, int]]:
        from homeassistant.components.recorder.util import session_scope
        from sqlalchemy import text

        with session_scope(hass=hass, read_only=True) as session:
            rows = session.execute(
                text(
                    "SELECT m.entity_id, COUNT(*) AS n FROM states s "
                    "JOIN states_meta m ON s.metadata_id = m.metadata_id "
                    "WHERE s.last_updated_ts > :since "
                    "GROUP BY s.metadata_id ORDER BY n DESC LIMIT :lim"
                ),
                {"since": since, "lim": TOP_WRITERS},
            ).all()
        return [(r[0], int(r[1])) for r in rows]

    top = await instance.async_add_executor_job(_query)
    ctx.extras["database_mb"] = round(size_mb, 1) if size_mb is not None else None
    ctx.extras["top_writers"] = [{"entity_id": e, "states_24h": n} for e, n in top]
    findings = [
        Finding(
            "heavy_writer",
            CAT_SYSTEM,
            SEVERITY_INFO,
            f"{e} schrieb {n} Zustände in {LOOKBACK_HOURS} h",
            e,
            {"entity_id": e, "states_24h": n},
        )
        for e, n in top
        if n >= 2880 and not ctx.ignored(e)  # more often than every 30 s
    ]
    return findings


CHECKS: dict[str, CheckFunc] = {
    "unavailable": check_unavailable,
    "orphaned": check_orphaned,
    "batteries": check_batteries,
    "problem_sensors": check_problem_sensors,
    "automation_refs": check_automation_refs,
    "traces": check_traces,
    "config_entries": check_config_entries,
    "setup_times": check_setup_times,
    "repairs": check_repairs,
    "updates": check_updates,
    "log_errors": check_log_errors,
    "backup": check_backup,
    "recorder": check_recorder,
}


async def async_run_checks(ctx: CheckContext) -> tuple[list[Finding], dict[str, str]]:
    """Run all checks; return findings and errors of checks that failed."""
    findings: list[Finding] = []
    failures: dict[str, str] = {}
    for name, func in CHECKS.items():
        try:
            findings.extend(await func(ctx))
        except Exception as err:
            _LOGGER.warning("Check %s failed: %s", name, err, exc_info=True)
            failures[name] = f"{type(err).__name__}: {err}"
    order = {SEVERITY_ERROR: 0, SEVERITY_WARNING: 1, SEVERITY_INFO: 2}
    findings.sort(key=lambda f: (order[f.severity], f.category, f.title))
    return findings, failures
