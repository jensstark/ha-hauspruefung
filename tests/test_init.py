"""Tests for Hausprüfung."""

from __future__ import annotations

import json
import os
from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hauspruefung.const import DOMAIN


async def _setup(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Hausprüfung", options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _device_with_entity(hass, entry, name, entity_id, state, attrs=None, area_id=None):
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", name)}, name=name
    )
    if area_id:
        dr.async_get(hass).async_update_device(dev.id, area_id=area_id)
    domain, obj = entity_id.split(".")
    er.async_get(hass).async_get_or_create(
        domain, "test", obj, device_id=dev.id, suggested_object_id=obj
    )
    hass.states.async_set(entity_id, state, attrs or {})
    return dev


async def test_run_report(
    recorder_mock, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Findings for unavailable, battery, problem sensor and update."""
    entry = await _setup(
        hass, unavailable_minutes=0, battery_threshold=20, ignore="sensor.ignored*"
    )
    _device_with_entity(hass, entry, "Kühlschrank", "sensor.kuehl", "unavailable")
    hass.states.async_set("sensor.ignored_x", "unavailable")
    hass.states.async_set("sensor.batt", "7", {"device_class": "battery"})
    hass.states.async_set("binary_sensor.leak", "on", {"device_class": "moisture"})
    hass.states.async_set("update.foo", "on", {"installed_version": "1", "latest_version": "2"})
    freezer.tick(timedelta(minutes=1))

    resp = await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    checks = {f["check"] for f in resp["findings"]}
    assert {"unavailable_device", "battery_low", "problem_sensor", "update_available"} <= checks
    assert not any("ignored" in f["subject"] for f in resp["findings"])
    assert "recorder" not in resp["failed_checks"], resp["failed_checks"]
    assert resp["failed_checks"] == {}, resp["failed_checks"]
    batt = next(f for f in resp["findings"] if f["check"] == "battery_low")
    assert batt["severity"] == "error"

    # Second run: nothing new
    resp2 = await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    assert resp2["new"] == 0
    hass.states.async_set("binary_sensor.smoke", "on", {"device_class": "smoke"})
    resp3 = await hass.services.async_call(
        DOMAIN, "run", {"only_new": True}, blocking=True, return_response=True
    )
    assert [f["subject"] for f in resp3["findings"]] == ["binary_sensor.smoke"]

    filt = await hass.services.async_call(
        DOMAIN, "get_report", {"category": ["integrations"]}, blocking=True, return_response=True
    )
    assert all(f["category"] == "integrations" for f in filt["findings"])

    state = hass.states.get("sensor.hausprufung_befunde") or hass.states.get(
        "sensor.hausprufung_findings"
    )
    assert state is not None
    assert int(state.state) == resp3["total"]


async def test_room_report_hausplan(recorder_mock, hass: HomeAssistant) -> None:
    """Devices are placed in the smallest containing room."""
    entry = await _setup(hass)
    dev_ok = _device_with_entity(hass, entry, "Lampe", "light.lampe", "on")
    dev_bad = _device_with_entity(hass, entry, "Fühler", "sensor.fuehler", "unavailable")
    plan = {
        "floors": [
            {
                "id": "eg",
                "name": "Erdgeschoss",
                "rooms": [
                    {
                        "id": "wz",
                        "name": "Wohnzimmer",
                        "area_id": "wohnzimmer",
                        "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
                    },
                    {
                        "id": "kamin",
                        "name": "Kamin",
                        "area_id": "wohnzimmer",
                        "points": [[1, 1], [2, 1], [2, 2], [1, 2]],
                    },
                ],
                "devices": [
                    {"id": dev_ok.id, "x": 5, "y": 5},
                    {"id": dev_bad.id, "x": 1.5, "y": 1.5},
                ],
                "objects": [{"name": "Telefon", "type": "telefon", "x": 20, "y": 20}],
            }
        ]
    }
    path = hass.config.path(".storage", "lovelace.hausplan_daten")
    os.makedirs(os.path.dirname(path), exist_ok=True)

    def _write() -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"data": {"config": {"hausplan": plan}}}, fh)

    await hass.async_add_executor_job(_write)

    resp = await hass.services.async_call(
        DOMAIN, "room_report", {}, blocking=True, return_response=True
    )
    rooms = {r["room"]: r for r in resp["rooms"]}
    assert rooms["Wohnzimmer"]["devices"][0]["name"] == "Lampe"
    assert rooms["Wohnzimmer"]["devices"][0]["primary"] == "light.lampe"
    assert rooms["Kamin"]["devices"][0]["issues"] == ["Gerät nicht verfügbar"]
    assert rooms["(außerhalb der Räume)"]["objects"][0]["name"] == "Telefon"

    only = await hass.services.async_call(
        DOMAIN, "room_report", {"only_issues": True}, blocking=True, return_response=True
    )
    assert [r["room"] for r in only["rooms"]] == ["Kamin"]
    sel = await hass.services.async_call(
        DOMAIN, "room_report", {"room": "kamin"}, blocking=True, return_response=True
    )
    assert sel["room_count"] == 1


async def test_room_report_areas(recorder_mock, hass: HomeAssistant) -> None:
    """Without Hausplan data, areas are used."""
    entry = await _setup(hass, hausplan_dashboard="gibt-es-nicht")
    area = ar.async_get(hass).async_create("Werkstatt")
    _device_with_entity(hass, entry, "Säge", "switch.saege", "off", area_id=area.id)
    resp = await hass.services.async_call(
        DOMAIN, "room_report", {"room": "werkstatt"}, blocking=True, return_response=True
    )
    assert resp["source"] == "areas"
    assert resp["rooms"][0]["devices"][0]["name"] == "Säge"


async def test_options_flow(recorder_mock, hass: HomeAssistant) -> None:
    """Config and options flow work, single instance."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "run_time": "03:00:00",
            "battery_threshold": 15,
            "unavailable_minutes": 30,
            "slow_setup_seconds": 10,
            "hausplan_dashboard": "hausplan-daten",
        },
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert again["type"] == "abort"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "run_time": "05:00:00",
            "battery_threshold": 25,
            "unavailable_minutes": 60,
            "slow_setup_seconds": 10,
            "hausplan_dashboard": "hausplan-daten",
            "notify_service": "notify.x",
        },
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert hass.config_entries.async_entries(DOMAIN)[0].options["battery_threshold"] == 25


async def test_automation_refs_and_errors(recorder_mock, hass: HomeAssistant) -> None:
    """Missing references and failing runs are reported."""
    assert await async_setup_component(hass, "system_log", {})
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "a1",
                    "alias": "Kaputt",
                    "triggers": [{"trigger": "event", "event_type": "go"}],
                    "actions": [
                        {"action": "light.turn_on", "target": {"entity_id": "light.gibtsnicht"}}
                    ],
                }
            ]
        },
    )
    await hass.async_block_till_done()
    await _setup(hass)
    hass.bus.async_fire("go")
    await hass.async_block_till_done()
    resp = await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    checks = {f["check"] for f in resp["findings"]}
    assert "automation_missing_refs" in checks
    assert "automation_errors" in checks, resp["findings"]
    assert resp["failed_checks"] == {}


async def test_scene_refs_and_warning_platforms(recorder_mock, hass: HomeAssistant) -> None:
    """scene.* refs are not missing; nina warnings are not problems."""
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "s1",
                    "alias": "Szene",
                    "triggers": [{"trigger": "event", "event_type": "x"}],
                    "actions": [
                        {"action": "scene.turn_on", "target": {"entity_id": "scene.dynamisch"}}
                    ],
                }
            ]
        },
    )
    entry = await _setup(hass)
    er.async_get(hass).async_get_or_create(
        "binary_sensor", "nina", "w1", suggested_object_id="warnung_1"
    )
    hass.states.async_set("binary_sensor.warnung_1", "on", {"device_class": "safety"})
    assert entry
    resp = await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    checks = {f["check"] for f in resp["findings"]}
    assert "automation_missing_refs" not in checks
    assert "problem_sensor" not in checks


async def test_restore_and_reload(recorder_mock, hass: HomeAssistant) -> None:
    """Last report is restored on reload; reload logs no listener error."""
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    await hass.async_block_till_done()
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_findings")
    total = hass.states.get(eid).state
    assert total not in ("unknown", "unavailable")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == total


async def test_repairs_sync_and_fix(recorder_mock, hass: HomeAssistant) -> None:
    """Warnings and orphans become issues; fix removes orphans; stale issues vanish."""
    from homeassistant.helpers import issue_registry as ir

    from custom_components.hauspruefung.repairs import async_create_fix_flow

    await async_setup_component(hass, "repairs", {})
    entry = await _setup(hass)
    er.async_get(hass).async_get_or_create("sensor", "ghost", "g1", suggested_object_id="ghost_1")
    hass.states.async_set("sensor.ghost_1", "unavailable", {"restored": True})
    hass.states.async_set("binary_sensor.leak", "on", {"device_class": "moisture"})
    hass.states.async_set("sensor.batt", "5", {"device_class": "battery"})
    await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    issues = {
        i.translation_key: i for (d, _), i in ir.async_get(hass).issues.items() if d == DOMAIN
    }
    assert set(issues) == {"finding", "remove_entities"}  # battery skipped
    orphan = issues["remove_entities"]
    assert orphan.is_fixable

    flow = await async_create_fix_flow(hass, orphan.issue_id, orphan.data)
    flow.hass = hass
    flow.issue_id = orphan.issue_id
    res = await flow.async_step_init()
    assert res["type"] == "form"
    res = await flow.async_step_confirm({})
    assert res["type"] == "create_entry"
    assert er.async_get(hass).async_get("sensor.ghost_1") is None

    hass.states.async_set("binary_sensor.leak", "off", {"device_class": "moisture"})
    await hass.services.async_call(DOMAIN, "run", {}, blocking=True, return_response=True)
    assert not [i for (d, _), i in ir.async_get(hass).issues.items() if d == DOMAIN]
    assert entry
