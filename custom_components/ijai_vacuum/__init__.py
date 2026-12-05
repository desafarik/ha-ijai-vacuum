"""IJAI Vacuum: Xiaomi Robot Vacuum-Mop 2S (ijai.vacuum.v19) with the real map.

Status is read over the local network (miIO), with Xiaomi Cloud as fallback.
Commands and the map go through Xiaomi Cloud: on firmware 4.3.x the robot acknowledges local
commands but does not execute them.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.ssl import get_default_context

from . import websocket
from .const import (
    CARD_URL,
    CONF_DID,
    CONF_HOST,
    CONF_MAC,
    CONF_MODEL,
    CONF_OWNER_UID,
    CONF_REGION,
    CONF_SESSION,
    CONF_TOKEN,
    DOMAIN,
    VERSION,
)
from .coordinator import HistoryCoordinator, IjaiConfigEntry, IjaiData, MapCoordinator, StateCoordinator
from .lib.cloud.xiaomi_cloud import CloudDevice, CloudSession, XiaomiCloud
from .lib.robot.ijai_v19_adapter import IjaiV19Adapter

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.VACUUM,
    Platform.SENSOR,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.TIME,
    Platform.IMAGE,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def make_cloud(hass: HomeAssistant, session: CloudSession | None, region: str = "de") -> XiaomiCloud:
    """Cloud client with its own cookie jar; HA's preloaded SSL context avoids blocking the loop."""
    ssl_ctx = get_default_context()
    client = httpx.AsyncClient(verify=ssl_ctx, follow_redirects=True, timeout=httpx.Timeout(15))
    api = httpx.AsyncClient(verify=ssl_ctx, timeout=httpx.Timeout(15))
    return XiaomiCloud(session, region, client=client, api_client=api)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the map card and register the websocket API (once per Home Assistant start)."""
    await hass.http.async_register_static_paths([
        StaticPathConfig(CARD_URL, str(Path(__file__).parent / "frontend" / "ijai-vacuum-map-card.js"), False)
    ])
    add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
    websocket.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry) -> bool:
    data = entry.data
    session = CloudSession.from_dict(data[CONF_SESSION])
    session.region = data.get(CONF_REGION, session.region)
    cloud = make_cloud(hass, session)
    device = CloudDevice(
        did=data[CONF_DID], name=entry.title, model=data[CONF_MODEL], mac=data.get(CONF_MAC),
        local_ip=data.get(CONF_HOST), token=data.get(CONF_TOKEN), owner_uid=data[CONF_OWNER_UID],
        region=session.region, is_online=None,
    )
    host = entry.options.get(CONF_HOST) or data.get(CONF_HOST)
    adapter = IjaiV19Adapter(host, data.get(CONF_TOKEN), data[CONF_MODEL], cloud, device=device)
    await adapter.start()

    state = StateCoordinator(hass, entry, adapter)
    map_coordinator = MapCoordinator(hass, entry, adapter, state)
    history = HistoryCoordinator(hass, entry, adapter, state)
    try:
        await state.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        await cloud.close()
        raise
    # the map is optional for setup: entities show it as soon as it arrives
    await map_coordinator.async_refresh()
    await history.async_refresh()

    entry.runtime_data = IjaiData(adapter=adapter, cloud=cloud, state=state, map=map_coordinator,
                                  history_coordinator=history)
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload_on_options(hass: HomeAssistant, entry: IjaiConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IjaiConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.adapter.close()
    return ok
