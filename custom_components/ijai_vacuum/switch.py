"""Switches: second pass, carpet boost, do-not-disturb."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([RepeatSwitch(entry), CarpetBoostSwitch(entry), DndSwitch(entry), RoomSettingsSwitch(entry)])


class RepeatSwitch(IjaiEntity, SwitchEntity):
    _attr_translation_key = "repeat"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "repeat")

    @property
    def is_on(self) -> bool | None:
        return self.st.repeat if self.st else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_cleaning_settings(repeat=True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_cleaning_settings(repeat=False))


class CarpetBoostSwitch(IjaiEntity, SwitchEntity):
    _attr_translation_key = "carpet_booster"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "carpet_booster")

    @property
    def is_on(self) -> bool | None:
        return self.st.carpet_booster if self.st else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_carpet_booster(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_carpet_booster(False))


def utc_offset_s() -> int:
    off = dt_util.now().utcoffset()
    return int(off.total_seconds()) if off else 0


class DndSwitch(IjaiEntity, SwitchEntity):
    """Do not disturb: the robot does not resume or start scheduled cleanings, voice is muted."""

    _attr_translation_key = "dnd"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "dnd")

    @property
    def is_on(self) -> bool | None:
        return self.st.dnd_enabled if self.st else None

    async def _set(self, on: bool) -> None:
        st = self.st
        await self.run(lambda: self.data.adapter.set_dnd(
            on, st.dnd_start or "22:00", st.dnd_end or "08:00", utc_offset_s()))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class RoomSettingsSwitch(IjaiEntity, SwitchEntity):
    """On: every room is cleaned with its own settings (service set_room_settings); off: global settings."""

    _attr_translation_key = "room_settings"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "room_settings")

    @property
    def is_on(self) -> bool | None:
        return self.st.room_settings_on if self.st else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_room_settings_enabled(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_room_settings_enabled(False))
