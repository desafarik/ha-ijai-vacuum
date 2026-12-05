"""Voice volume."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([VolumeNumber(entry)])


class VolumeNumber(IjaiEntity, NumberEntity):
    """0..10 on the robot; the Mi Home app shows it ×10 (0..100 %)."""

    _attr_translation_key = "volume"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:volume-high"

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "volume")

    @property
    def native_value(self) -> float | None:
        return self.st.volume if self.st else None

    async def async_set_native_value(self, value: float) -> None:
        await self.run(lambda: self.data.adapter.set_volume(int(round(value))))
