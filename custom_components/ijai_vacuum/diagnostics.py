"""Diagnostics download (Settings → Devices → robot → ⋮ → Download diagnostics).

Secrets are removed: Xiaomi session, device token, MAC, ids and IP addresses never leave the system.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_DID, CONF_HOST, CONF_MAC, CONF_OWNER_UID, CONF_SESSION, CONF_TOKEN, VERSION
from .coordinator import IjaiConfigEntry

TO_REDACT = {CONF_SESSION, CONF_TOKEN, CONF_MAC, CONF_DID, CONF_OWNER_UID, CONF_HOST,
             "user_id", "ssecurity", "service_token", "token", "mac", "did", "ip", "local_ip", "owner_uid"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: IjaiConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data
    st = data.state.data
    m = data.map.data
    info = data.adapter._info  # noqa: SLF001
    return {
        "integration_version": VERSION,
        "entry": {
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "device": {
            "model": data.adapter.model,
            "firmware": info.get("fw_ver"),
            "hardware": info.get("hw_ver"),
            "local_api": bool(data.adapter.local),
        },
        "capabilities": [{"key": c.key, "support": c.support.value, "note": c.note}
                         for c in data.adapter.capabilities()],
        "state": async_redact_data(st.to_dict(), TO_REDACT) if st else None,
        "state_last_update_success": data.state.last_update_success,
        "map": {
            "available": m is not None,
            "map_id": m.map_id if m else None,
            "size": [m.width, m.height] if m else None,
            "resolution": m.resolution if m else None,
            "bounds": [m.min_x, m.min_y, m.max_x, m.max_y] if m else None,
            "rooms": [{"id": r["id"], "cells": r.get("cells")} for r in m.rooms] if m else [],
            "has_robot": bool(m and m.robot),
            "has_charger": bool(m and m.charger),
            "zones": len(m.zones) if m else 0,
            "virtual_walls": len(m.virtual_walls) if m else 0,
            "no_go_zones": len(m.no_go_zones) if m else 0,
            "path_points": len(m.path) if m else None,
        },
        "map_last_update_success": data.map.last_update_success,
        "history_count": len(data.history),
    }
