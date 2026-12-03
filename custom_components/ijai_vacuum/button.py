"""One "clean this room" button per room of the map, added as rooms appear."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    known: set[int] = set()

    @callback
    def add_new_rooms() -> None:
        m = entry.runtime_data.map.data
        if not m:
            return
        new = [r for r in m.rooms if r.get("cells") and r["id"] not in known]
        for r in new:
            known.add(r["id"])
        if new:
            add([RoomCleanButton(entry, r["id"]) for r in new])

    add_new_rooms()
    entry.async_on_unload(entry.runtime_data.map.async_add_listener(add_new_rooms))


class RoomCleanButton(IjaiEntity, ButtonEntity):
    _attr_translation_key = "clean_room"
    _attr_icon = "mdi:floor-plan"

    def __init__(self, entry: IjaiConfigEntry, room_id: int) -> None:
        super().__init__(entry, f"clean_room_{room_id}")
        self.room_id = room_id

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.data.map.async_add_listener(self.async_write_ha_state))

    @property
    def _room_name(self) -> str:
        m = self.data.map.data
        for r in m.rooms if m else []:
            if r["id"] == self.room_id and r.get("name"):
                return r["name"]
        return f"#{self.room_id}"

    @property
    def translation_placeholders(self) -> dict[str, str]:
        return {"room": self._room_name}

    @property
    def available(self) -> bool:
        m = self.data.map.data
        return super().available and bool(m and any(r["id"] == self.room_id and r.get("cells") for r in m.rooms))

    async def async_press(self) -> None:
        await self.run(lambda: self.data.adapter.clean_rooms([self.room_id]))
