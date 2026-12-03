"""Cleaning settings: mode, suction power, water flow."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity
from .lib.robot.ijai_v19_spec import MODE_NAMES, SUCTION_NAMES, WATER_NAMES

SELECTS = {
    "mode": list(MODE_NAMES.values()),
    "suction": list(SUCTION_NAMES.values()),
    "water": list(WATER_NAMES.values()),
}


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([IjaiSelect(entry, key, options) for key, options in SELECTS.items()])


class IjaiSelect(IjaiEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: IjaiConfigEntry, key: str, options: list[str]) -> None:
        super().__init__(entry, key)
        self._key = key
        self._attr_translation_key = key
        self._attr_options = options

    @property
    def current_option(self) -> str | None:
        return getattr(self.st, self._key, None) if self.st else None

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        # water flow only matters with the water tank or the 2-in-1 container
        if self._key == "water" and self.st and self.st.water_tank in ("none", "dust_box"):
            return False
        return True

    async def async_select_option(self, option: str) -> None:
        await self.run(lambda: self.data.adapter.set_cleaning_settings(**{self._key: option}))
