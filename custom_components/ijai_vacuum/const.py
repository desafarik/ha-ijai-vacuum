"""Constants for the IJAI Vacuum integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "ijai_vacuum"
VERSION: Final = "0.2.0"

CONF_SESSION: Final = "session"      # Xiaomi Cloud session (user_id, ssecurity, service_token, region)
CONF_DID: Final = "did"
CONF_MODEL: Final = "model"
CONF_MAC: Final = "mac"
CONF_OWNER_UID: Final = "owner_uid"
CONF_TOKEN: Final = "token"          # miIO device token (local LAN access)
CONF_HOST: Final = "host"
CONF_REGION: Final = "region"

# Models whose MIoT mapping is implemented. Only v19 is verified on a real robot.
SUPPORTED_MODELS: Final = {
    "ijai.vacuum.v19": "Xiaomi Robot Vacuum-Mop 2S (XMSTJQR2S)",
}

STATE_INTERVAL_ACTIVE: Final = timedelta(seconds=5)
STATE_INTERVAL_IDLE: Final = timedelta(seconds=30)
MAP_INTERVAL_ACTIVE: Final = timedelta(seconds=10)
MAP_INTERVAL_IDLE: Final = timedelta(minutes=5)

ACTIVE_STATUSES: Final = {"sweeping", "sweeping_mopping", "mopping", "returning", "paused"}

CARD_URL: Final = f"/{DOMAIN}/ijai-vacuum-map-card.js"

SERVICE_CLEAN_ROOMS: Final = "clean_rooms"
SERVICE_CLEAN_ZONE: Final = "clean_zone"
SERVICE_GOTO: Final = "goto"
SERVICE_SET_ROOM_SETTINGS: Final = "set_room_settings"
CONSUMABLES: Final = ("main_brush", "side_brush", "filter", "mop")
HISTORY_INTERVAL: Final = timedelta(minutes=30)
ATTR_ROOMS: Final = "rooms"
