"""Data update coordinators: robot state (local, cloud fallback) and the cloud map."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ACTIVE_STATUSES,
    DOMAIN,
    HISTORY_INTERVAL,
    MAP_INTERVAL_ACTIVE,
    MAP_INTERVAL_IDLE,
    STATE_INTERVAL_ACTIVE,
    STATE_INTERVAL_IDLE,
)
from .lib.cloud.xiaomi_cloud import XiaomiCloud
from .lib.map.ijai_map import MapModel
from .lib.robot.adapter import CommandError, RobotState
from .lib.robot.ijai_v19_adapter import IjaiV19Adapter

_LOGGER = logging.getLogger(__name__)


@dataclass
class IjaiData:
    adapter: IjaiV19Adapter
    cloud: XiaomiCloud
    state: StateCoordinator
    map: MapCoordinator
    history_coordinator: HistoryCoordinator

    @property
    def history(self) -> list[int]:
        return self.history_coordinator.data or []


type IjaiConfigEntry = ConfigEntry[IjaiData]


def is_active(state: RobotState | None) -> bool:
    return bool(state and (state.is_cleaning or state.status in ACTIVE_STATUSES))


class StateCoordinator(DataUpdateCoordinator[RobotState]):
    """Polls robot status: every 5 s while working, every 30 s otherwise."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, adapter: IjaiV19Adapter) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} state",
                         update_interval=STATE_INTERVAL_IDLE)
        self.adapter = adapter
        self._reauth_started = False

    async def _async_update_data(self) -> RobotState:
        st = await self.adapter.read_state()
        if st.error:
            raise UpdateFailed(st.error)
        self.update_interval = STATE_INTERVAL_ACTIVE if is_active(st) else STATE_INTERVAL_IDLE
        if st.cloud_auth_required and not self._reauth_started and self.config_entry:
            # Local status keeps working; commands and the map need a fresh cloud login.
            self._reauth_started = True
            self.config_entry.async_start_reauth(self.hass)
        return st

    async def run_command(self, fn: Callable[[], Awaitable[Any]], map_coordinator: MapCoordinator) -> None:
        try:
            await fn()
        except CommandError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_failed",
                translation_placeholders={"error": str(exc)},
            ) from exc
        # the robot needs a moment to change status; then refresh state and, a bit later, the map
        self.hass.async_create_background_task(self._after_command(map_coordinator), f"{DOMAIN} after command")

    async def _after_command(self, map_coordinator: MapCoordinator) -> None:
        await asyncio.sleep(2)
        await self.async_request_refresh()
        await asyncio.sleep(4)
        await map_coordinator.async_request_refresh()


class MapCoordinator(DataUpdateCoordinator[MapModel | None]):
    """Downloads the map from Xiaomi Cloud: every 10 s while cleaning, every 5 min otherwise."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, adapter: IjaiV19Adapter,
                 state: StateCoordinator) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} map",
                         update_interval=MAP_INTERVAL_IDLE)
        self.adapter = adapter
        self.version: str | None = None
        self._state = state
        self._last_status: str | None = None
        state.async_add_listener(self._on_state)

    @callback
    def _on_state(self) -> None:
        st = self._state.data
        active = is_active(st)
        wanted = MAP_INTERVAL_ACTIVE if active else MAP_INTERVAL_IDLE
        status = st.status if st else None
        changed = status != self._last_status
        self._last_status = status
        if wanted != self.update_interval:
            self.update_interval = wanted
            self.hass.async_create_task(self.async_request_refresh())
        elif changed and self.data is not None:
            self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> MapModel | None:
        try:
            m, version = await self.adapter.fetch_map()
        except Exception as exc:  # noqa: BLE001 - keep the last good map on any failure
            raise UpdateFailed(f"map update failed: {exc}") from exc
        if m is None and self.data is None:
            raise UpdateFailed("map is not available (cloud login required or map not uploaded yet)")
        self.version = version
        return m if m is not None else self.data


class HistoryCoordinator(DataUpdateCoordinator[list[int]]):
    """End times of past cleanings (Xiaomi Cloud keeps only the time, newest first).

    Refreshed every 30 min and right after a cleaning finishes.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, adapter: IjaiV19Adapter,
                 state: StateCoordinator) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} history",
                         update_interval=HISTORY_INTERVAL)
        self.adapter = adapter
        self._state = state
        self._was_active = False
        state.async_add_listener(self._on_state)

    @callback
    def _on_state(self) -> None:
        active = is_active(self._state.data)
        if self._was_active and not active:
            # the robot reports the event when it is back on the dock; give the cloud a moment
            self.hass.async_create_background_task(self._refresh_later(), f"{DOMAIN} history refresh")
        self._was_active = active

    async def _refresh_later(self) -> None:
        await asyncio.sleep(60)
        await self.async_request_refresh()

    async def _async_update_data(self) -> list[int]:
        return await self.adapter.last_cleanings()
