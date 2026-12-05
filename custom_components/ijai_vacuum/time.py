"""Do-not-disturb start and end time."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity
from .switch import utc_offset_s


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([DndTime(entry, "start"), DndTime(entry, "end")])


class DndTime(IjaiEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: IjaiConfigEntry, which: str) -> None:
        super().__init__(entry, f"dnd_{which}")
        self.which = which
        self._attr_translation_key = f"dnd_{which}"

    @property
    def native_value(self) -> time | None:
        raw = (self.st.dnd_start if self.which == "start" else self.st.dnd_end) if self.st else None
        if not raw:
            return None
        h, m = (int(x) for x in raw.split(":"))
        return time(h, m)

    async def async_set_value(self, value: time) -> None:
        st = self.st
        hhmm = f"{value.hour:02d}:{value.minute:02d}"
        start = hhmm if self.which == "start" else (st.dnd_start or "22:00")
        end = hhmm if self.which == "end" else (st.dnd_end or "08:00")
        await self.run(lambda: self.data.adapter.set_dnd(bool(st.dnd_enabled), start, end, utc_offset_s()))
