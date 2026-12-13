"""Mirror findings into Home Assistant's repairs (issue registry)."""

from __future__ import annotations

import hashlib
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN, SEVERITY_ERROR, SEVERITY_INFO

# Findings never mirrored: already a repair of another integration, or shown
# by Home Assistant elsewhere (batteries in the maintenance dashboard).
SKIP_CHECKS = frozenset({"repair_issue", "battery_low"})

# Findings with a fix flow (mirrored even at severity info).
FIXABLE = {
    "orphaned_entities": "remove_entities",
    "config_entry_not_loaded": "reload_entry",
}


def issue_id_for(item: dict[str, Any]) -> str:
    """Stable, registry-safe issue id for a finding."""
    digest = hashlib.sha1(item["key"].encode()).hexdigest()[:12]
    return f"{item['check']}_{digest}"


def _wanted(item: dict[str, Any]) -> bool:
    if item["check"] in SKIP_CHECKS:
        return False
    return item["check"] in FIXABLE or item["severity"] != SEVERITY_INFO


def _details_text(item: dict[str, Any]) -> str:
    details = item.get("details") or {}
    lines: list[str] = []
    for key in ("entities", "missing", "disabled"):
        if values := details.get(key):
            lines.extend(f"- `{v}`" for v in values[:30])
            if len(values) > 30:
                lines.append(f"- … und {len(values) - 30} weitere")
    for key in ("reason", "message", "since", "last"):
        if value := details.get(key):
            lines.append(f"{key}: {value}")
    return "\n".join(lines) or "–"


def async_sync_issues(hass: HomeAssistant, findings: list[dict[str, Any]]) -> None:
    """Create/update issues for wanted findings and delete stale ones."""
    registry = ir.async_get(hass)
    wanted: set[str] = set()
    for item in findings:
        if not _wanted(item):
            continue
        issue_id = issue_id_for(item)
        wanted.add(issue_id)
        fix = FIXABLE.get(item["check"])
        details = item.get("details") or {}
        data: dict[str, Any] = {"fix": fix} if fix else {}
        if fix == "remove_entities":
            data["entities"] = details.get("entities", [])
        elif fix == "reload_entry":
            data["entry_id"] = item["subject"]
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=fix is not None,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR
            if item["severity"] == SEVERITY_ERROR
            else ir.IssueSeverity.WARNING,
            translation_key=fix or "finding",
            translation_placeholders={
                "title": item["title"],
                "details": _details_text(item),
            },
            data=data or None,
        )
    for (domain, issue_id), _issue in list(registry.issues.items()):
        if domain == DOMAIN and issue_id not in wanted:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
