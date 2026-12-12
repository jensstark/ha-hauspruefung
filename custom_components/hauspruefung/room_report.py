"""Room status report ("Raum-Lagebericht").

Uses the data of the Hausplan card (stored in a Lovelace dashboard config under
the key ``hausplan``) to place devices in rooms. Without Hausplan data it falls
back to Home Assistant areas and floors.
"""

from __future__ import annotations

import json
import os
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr

PROBLEM_CLASSES = {"problem", "safety", "smoke", "moisture", "gas", "carbon_monoxide"}
PRIMARY_ORDER = (
    "lock",
    "climate",
    "light",
    "cover",
    "fan",
    "media_player",
    "vacuum",
    "lawn_mower",
    "switch",
    "camera",
    "sensor",
    "binary_sensor",
)
SENSOR_PRIMARY_CLASSES = (
    "temperature",
    "power",
    "humidity",
    "carbon_dioxide",
    "pm25",
    "illuminance",
    "battery",
)
MEASURE_CLASSES = ("temperature", "humidity", "power", "carbon_dioxide", "battery")


def _point_in_polygon(x: float, y: float, pts: list[list[float]]) -> bool:
    inside = False
    j = len(pts) - 1
    for i, (xi, yi) in enumerate(pts):
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def _area(pts: list[list[float]]) -> float:
    s = 0.0
    for i, (x1, y1) in enumerate(pts):
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


async def async_load_hausplan(hass: HomeAssistant, dashboard: str) -> dict[str, Any] | None:
    """Load the Hausplan data from the dashboard's storage file."""
    path = hass.config.path(".storage", f"lovelace.{dashboard.replace('-', '_')}")

    def _read() -> dict[str, Any] | None:
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        return (raw.get("data") or {}).get("config", {}).get("hausplan")

    return await hass.async_add_executor_job(_read)


def _state_summary(state: State) -> str:
    value = state.state
    try:
        num = float(value)
        value = f"{num:.1f}".rstrip("0").rstrip(".")
    except ValueError:
        pass
    unit = state.attributes.get("unit_of_measurement")
    return f"{value} {unit}" if unit else value


def _distance_to_polygon(x: float, y: float, pts: list[list[float]]) -> float:
    best = float("inf")
    for i, (x1, y1) in enumerate(pts):
        x2, y2 = pts[(i + 1) % len(pts)]
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / ((dx * dx + dy * dy) or 1e-12)))
        px, py = x1 + t * dx, y1 + t * dy
        best = min(best, ((x - px) ** 2 + (y - py) ** 2) ** 0.5)
    return best


NEAREST_ROOM_MAX_M = 0.3  # devices drawn on a wall line


def _device_status(
    hass: HomeAssistant,
    ent_reg: er.EntityRegistry,
    device: dr.DeviceEntry,
    battery_threshold: float,
    primary_override: str | None,
) -> dict[str, Any]:
    entries = [
        e
        for e in er.async_entries_for_device(ent_reg, device.id)
        if e.disabled_by is None
        and not ((st := hass.states.get(e.entity_id)) and st.attributes.get("restored"))
    ]
    states = {e.entity_id: hass.states.get(e.entity_id) for e in entries}
    main_entities = {e.entity_id for e in entries if e.entity_category is None}
    issues: list[str] = []
    unavailable = [eid for eid, s in states.items() if s and s.state == STATE_UNAVAILABLE]
    if entries and len(unavailable) == len(entries):
        issues.append("Gerät nicht verfügbar")
    elif unavailable:
        issues.append(f"{len(unavailable)} von {len(entries)} Entitäten nicht verfügbar")
    measures: dict[str, str] = {}
    for s in states.values():
        if s is None or s.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue
        dc = s.attributes.get("device_class")
        if dc == "battery":
            if s.domain == "binary_sensor" and s.state == STATE_ON:
                issues.append("Batterie schwach")
            elif s.domain == "sensor":
                try:
                    if float(s.state) < battery_threshold:
                        issues.append(f"Batterie {s.state} %")
                except ValueError:
                    pass
        if s.domain == "binary_sensor" and dc in PROBLEM_CLASSES and s.state == STATE_ON:
            issues.append(f"{s.name}: {dc}")
        if s.domain == "sensor" and dc in MEASURE_CLASSES and dc not in measures:
            measures[dc] = _state_summary(s)

    primary = primary_override if primary_override in states else None
    if primary is None:
        for domain in PRIMARY_ORDER:
            cands = [eid for eid in main_entities if eid.startswith(f"{domain}.")]
            if not cands:
                continue
            if domain == "sensor":
                rank = {dc: i for i, dc in enumerate(SENSOR_PRIMARY_CLASSES)}
                cands.sort(
                    key=lambda e: (
                        rank.get(
                            (states[e].attributes.get("device_class") if states[e] else None),
                            len(rank),
                        ),
                        e,
                    )
                )
                primary = cands[0]
            else:
                primary = min(cands)
            break
    pstate = states.get(primary) if primary else None
    return {
        "device_id": device.id,
        "name": device.name_by_user or device.name,
        "manufacturer": device.manufacturer,
        "model": device.model,
        "primary": primary,
        "state": _state_summary(pstate) if pstate else None,
        "measures": measures,
        "issues": issues,
        "unavailable": sorted(unavailable),
        "ok": not issues,
    }


def _locate(
    rooms: list[dict[str, Any]], x: float, y: float, fallback: dict[str, Any]
) -> tuple[dict[str, Any], float | None]:
    """Smallest room containing the point, else the nearest within NEAREST_ROOM_MAX_M."""
    hits = [r for r in rooms if _point_in_polygon(x, y, r["_pts"])]
    if hits:
        return min(hits, key=lambda r: r["_size"]), None
    if rooms:
        dist, room = min(
            ((_distance_to_polygon(x, y, r["_pts"]), r) for r in rooms), key=lambda t: t[0]
        )
        if dist <= NEAREST_ROOM_MAX_M:
            return room, round(dist, 2)
    return fallback, None


async def async_room_report(
    hass: HomeAssistant,
    dashboard: str,
    battery_threshold: float,
    room: str | None = None,
    floor: str | None = None,
    only_issues: bool = False,
) -> dict[str, Any]:
    """Build the room report."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    area_reg = ar.async_get(hass)
    plan = await async_load_hausplan(hass, dashboard)

    rooms: list[dict[str, Any]] = []
    if plan:
        meta = plan.get("dev_meta", {}) or {}
        hidden = set(plan.get("hidden_devices", []) or [])
        for fl in plan.get("floors", []):
            fl_rooms = [
                {
                    "floor_id": fl.get("id"),
                    "floor": fl.get("name"),
                    "room_id": r.get("id"),
                    "room": r.get("name"),
                    "area_id": r.get("area_id"),
                    "_pts": r.get("points") or [],
                    "_size": _area(r.get("points") or []) or 1e9,
                    "devices": [],
                    "objects": [],
                }
                for r in fl.get("rooms", [])
                if r.get("points")
            ]
            unplaced: dict[str, Any] = {
                "floor_id": fl.get("id"),
                "floor": fl.get("name"),
                "room_id": None,
                "room": "(außerhalb der Räume)",
                "area_id": None,
                "devices": [],
                "objects": [],
            }
            for d in fl.get("devices", []):
                if d.get("id") in hidden:
                    continue
                device = dev_reg.async_get(d.get("id", ""))
                if device is None or device.disabled_by:
                    continue
                x, y = float(d.get("x", 0)), float(d.get("y", 0))
                target, near = _locate(fl_rooms, x, y, unplaced)
                status = _device_status(
                    hass,
                    ent_reg,
                    device,
                    battery_threshold,
                    (meta.get(device.id) or {}).get("primary"),
                )
                status["position"] = {"x": x, "y": y, "z": d.get("z")}
                if near:
                    status["position"]["nearest_room_m"] = near
                if d.get("note"):
                    status["note"] = d["note"]
                target["devices"].append(status)
            for o in fl.get("objects", []) or []:
                x, y = float(o.get("x", 0)), float(o.get("y", 0))
                target, _ = _locate(fl_rooms, x, y, unplaced)
                target["objects"].append(
                    {"name": o.get("name"), "type": o.get("type"), "x": x, "y": y}
                )
            for r in fl_rooms:
                r.pop("_pts")
                r.pop("_size")
            rooms.extend(fl_rooms)
            if unplaced["devices"] or unplaced["objects"]:
                rooms.append(unplaced)
        source = f"hausplan ({dashboard})"
    else:
        floor_reg = fr.async_get(hass)
        for area in area_reg.async_list_areas():
            fl_entry = floor_reg.async_get_floor(area.floor_id) if area.floor_id else None
            devices = [
                _device_status(hass, ent_reg, dev, battery_threshold, None)
                for dev in dr.async_entries_for_area(dev_reg, area.id)
                if not dev.disabled_by
            ]
            rooms.append(
                {
                    "floor_id": area.floor_id,
                    "floor": fl_entry.name if fl_entry else None,
                    "room_id": area.id,
                    "room": area.name,
                    "area_id": area.id,
                    "devices": devices,
                    "objects": [],
                }
            )
        source = "areas"

    def _match(value: str | None, *cands: str | None) -> bool:
        if not value:
            return True
        v = value.casefold()
        return any(c and c.casefold() == v for c in cands)

    result_rooms = []
    for r in rooms:
        area = area_reg.async_get_area(r["area_id"]) if r.get("area_id") else None
        if not _match(floor, r.get("floor_id"), r.get("floor")):
            continue
        if not _match(
            room, r.get("room_id"), r.get("room"), r.get("area_id"), area.name if area else None
        ):
            continue
        if only_issues:
            r["devices"] = [d for d in r["devices"] if not d["ok"]]
            if not r["devices"]:
                continue
        r["area"] = area.name if area else None
        r["device_count"] = len(r["devices"])
        r["issue_count"] = sum(1 for d in r["devices"] if not d["ok"])
        result_rooms.append(r)

    return {
        "source": source,
        "room_count": len(result_rooms),
        "issue_count": sum(r["issue_count"] for r in result_rooms),
        "rooms": result_rooms,
    }
