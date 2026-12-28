"""Diagnostics: safe to attach to a public issue."""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.const import CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant

from .const import CONF_BACKUP_URL
from .coordinator import TelltaleConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TelltaleConfigEntry
) -> dict[str, Any]:
    """Return counts and settings: no addresses, names, domains or token."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "options": dict(entry.options),
        "https": entry.data[CONF_URL].startswith("https"),
        "verify_ssl": entry.data[CONF_VERIFY_SSL],
        "backup_address": bool(entry.data.get(CONF_BACKUP_URL)),
        "admin_token": coordinator.is_admin,
        "last_update_success": coordinator.last_update_success,
        "last_error": type(coordinator.last_exception).__name__,
        "version": data.info.get("version"),
        "build": data.info.get("build"),
        "update_state": (data.info.get("update") or {}).get("state"),
        "health": data.health.get("level"),
        "health_codes": [r.get("code") for r in data.health.get("reasons") or []],
        "nodes": [
            {
                key: node.get(key)
                for key in ("role", "version", "up", "ready", "configLag", "eligible")
            }
            for node in data.nodes.values()
        ],
        "installs": Counter(u.get("install") for u in data.updates.values()),
        "groups": None if data.groups is None else len(data.groups),
        "lists": None
        if data.lists is None
        else Counter(f"{i['kind']}/{i['state']}" for i in data.lists.values()),
        "anomalies": None
        if data.anomalies is None
        else Counter(a["kind"] for a in data.anomalies),
        "upstreams": None
        if data.upstreams is None
        else Counter(u["breaker"] for u in data.upstreams.values()),
        "alerts": None if data.alerts is None else len(data.alerts),
        "blocking_readable": data.blocking is not None,
    }
