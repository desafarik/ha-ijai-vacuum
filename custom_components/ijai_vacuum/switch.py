"""Second pass (repeat cleaning)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([RepeatSwitch(entry)])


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
