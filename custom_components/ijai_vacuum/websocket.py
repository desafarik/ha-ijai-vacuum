"""Websocket API for the map card: `ijai_vacuum/map/subscribe` pushes the map on every change."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


@callback
def async_register(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_subscribe_map)


def _entry_for(hass: HomeAssistant, entity_id: str):  # noqa: ANN202
    ent = er.async_get(hass).async_get(entity_id)
    if not ent or ent.platform != DOMAIN or not ent.config_entry_id:
        return None
    entry = hass.config_entries.async_get_entry(ent.config_entry_id)
    return entry if entry and hasattr(entry, "runtime_data") else None


@websocket_api.websocket_command({
    vol.Required("type"): "ijai_vacuum/map/subscribe",
    vol.Required("entity_id"): str,
})
@websocket_api.async_response
async def ws_subscribe_map(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                           msg: dict[str, Any]) -> None:
    entry = _entry_for(hass, msg["entity_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "Not an ijai_vacuum entity or the robot is not loaded")
        return
    coordinator = entry.runtime_data.map
    sent: dict[str, str | None] = {"version": "-"}

    @callback
    def push() -> None:
        m = coordinator.data
        if m is None or coordinator.version == sent["version"]:
            return
        sent["version"] = coordinator.version
        payload = m.to_json()
        payload.pop("unknown_pixels", None)
        connection.send_message(websocket_api.event_message(msg["id"], {"map": payload}))

    unsub = coordinator.async_add_listener(push)
    connection.subscriptions[msg["id"]] = unsub
    connection.send_result(msg["id"])
    if coordinator.data is None:
        connection.send_message(websocket_api.event_message(msg["id"], {"map": None}))
    push()
