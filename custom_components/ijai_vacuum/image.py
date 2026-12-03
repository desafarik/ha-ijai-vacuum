"""Map as an image entity: works in any picture card; the interactive map is the custom card."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import IjaiConfigEntry
from .entity import device_info
from .const import CONF_DID
from .render import render_map


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([MapImage(hass, entry)])


class MapImage(ImageEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "map"
    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, entry: IjaiConfigEntry) -> None:
        super().__init__(hass)
        self.entry = entry
        self._attr_unique_id = f"{entry.data[CONF_DID]}_map"
        self._attr_device_info = device_info(entry)
        self._version: str | None = None
        self._png: bytes | None = None
        self._update_from_map()

    @property
    def coordinator(self):  # noqa: ANN201
        return self.entry.runtime_data.map

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_listener(self._on_map))

    @callback
    def _on_map(self) -> None:
        self._update_from_map()
        self.async_write_ha_state()

    @callback
    def _update_from_map(self) -> None:
        if self.coordinator.data is not None and self.coordinator.version != self._version:
            self._version = self.coordinator.version
            self._png = None
            self._attr_image_last_updated = dt_util.utcnow()

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None

    async def async_image(self) -> bytes | None:
        m = self.coordinator.data
        if m is None:
            return None
        if self._png is None:
            self._png = await self.hass.async_add_executor_job(render_map, m)
        return self._png
