"""Constants for Hausprüfung."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "hauspruefung"
NAME: Final = "Hausprüfung"

CONF_RUN_TIME: Final = "run_time"
CONF_BATTERY_THRESHOLD: Final = "battery_threshold"
CONF_UNAVAILABLE_MINUTES: Final = "unavailable_minutes"
CONF_IGNORE: Final = "ignore"
CONF_NOTIFY_SERVICE: Final = "notify_service"
CONF_SLOW_SETUP_SECONDS: Final = "slow_setup_seconds"
CONF_HAUSPLAN_DASHBOARD: Final = "hausplan_dashboard"

DEFAULT_RUN_TIME: Final = "04:30:00"
DEFAULT_BATTERY_THRESHOLD: Final = 20
DEFAULT_UNAVAILABLE_MINUTES: Final = 60
DEFAULT_SLOW_SETUP_SECONDS: Final = 10.0
DEFAULT_HAUSPLAN_DASHBOARD: Final = "hausplan-daten"

SEVERITY_ERROR: Final = "error"
SEVERITY_WARNING: Final = "warning"
SEVERITY_INFO: Final = "info"
SEVERITIES: Final = (SEVERITY_ERROR, SEVERITY_WARNING, SEVERITY_INFO)

CAT_ENTITIES: Final = "entities"
CAT_AUTOMATIONS: Final = "automations"
CAT_INTEGRATIONS: Final = "integrations"
CAT_SYSTEM: Final = "system"
CATEGORIES: Final = (CAT_ENTITIES, CAT_AUTOMATIONS, CAT_INTEGRATIONS, CAT_SYSTEM)

SERVICE_RUN: Final = "run"
SERVICE_GET_REPORT: Final = "get_report"
SERVICE_ROOM_REPORT: Final = "room_report"

# Entities whose state "unavailable"/"unknown" is normal or noisy.
ALWAYS_IGNORED_DOMAINS: Final = frozenset({"event", "scene", "button", "input_button"})

# Lookback for traces, top writers and log errors.
LOOKBACK_HOURS: Final = 24
TOP_WRITERS: Final = 15
MAX_ATTRIBUTE_FINDINGS: Final = 50
