"""Sensors: battery, status, cleaning area and time, consumables."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    RestoreSensor,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfArea, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IjaiConfigEntry, is_active
from .entity import IjaiEntity
from .lib.robot.adapter import RobotState
from .lib.robot.ijai_v19_spec import DOOR_NAMES, STATUS_NAMES, SWEEP_TYPE_NAMES


def _consumable(key: str, field: str) -> Callable[[RobotState], Any]:
    def get(st: RobotState) -> Any:
        for c in st.consumables:
            if c.key == key:
                return getattr(c, field)
        return None
    return get


@dataclass(frozen=True, kw_only=True)
class IjaiSensorDescription(SensorEntityDescription):
    value: Callable[[RobotState], Any]


SENSORS: tuple[IjaiSensorDescription, ...] = (
    IjaiSensorDescription(key="battery", device_class=SensorDeviceClass.BATTERY,
                          native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
                          value=lambda s: s.battery),
    IjaiSensorDescription(key="status", translation_key="status", device_class=SensorDeviceClass.ENUM,
                          options=list(STATUS_NAMES.values()), value=lambda s: s.status if s.status != "unknown" else None),
    IjaiSensorDescription(key="cleaning_area", translation_key="cleaning_area", device_class=SensorDeviceClass.AREA,
                          native_unit_of_measurement=UnitOfArea.SQUARE_METERS, state_class=SensorStateClass.MEASUREMENT,
                          value=lambda s: s.cleaning_area_m2),
    IjaiSensorDescription(key="cleaning_time", translation_key="cleaning_time", device_class=SensorDeviceClass.DURATION,
                          native_unit_of_measurement=UnitOfTime.MINUTES, state_class=SensorStateClass.MEASUREMENT,
                          value=lambda s: s.cleaning_time_min),
    IjaiSensorDescription(key="cleaning_type", translation_key="cleaning_type", device_class=SensorDeviceClass.ENUM,
                          options=list(SWEEP_TYPE_NAMES.values()), entity_category=EntityCategory.DIAGNOSTIC,
                          value=lambda s: s.sweep_type),
    IjaiSensorDescription(key="water_tank", translation_key="water_tank", device_class=SensorDeviceClass.ENUM,
                          options=list(DOOR_NAMES.values()), entity_category=EntityCategory.DIAGNOSTIC,
                          value=lambda s: s.water_tank),
    IjaiSensorDescription(key="fault", translation_key="fault", entity_category=EntityCategory.DIAGNOSTIC,
                          value=lambda s: s.fault),
    *(
        IjaiSensorDescription(key=f"{c}_life", translation_key=f"{c}_life", native_unit_of_measurement=PERCENTAGE,
                              state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC,
                              value=_consumable(c, "life_percent"))
        for c in ("main_brush", "side_brush", "filter", "mop")
    ),
    *(
        IjaiSensorDescription(key=f"{c}_left", translation_key=f"{c}_left", device_class=SensorDeviceClass.DURATION,
                              native_unit_of_measurement=UnitOfTime.HOURS, state_class=SensorStateClass.MEASUREMENT,
                              entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False,
                              value=_consumable(c, "hours_left"))
        for c in ("main_brush", "side_brush", "filter", "mop")
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([IjaiSensor(entry, d) for d in SENSORS] + [
        MapUpdatedSensor(entry), LastCleaningSensor(entry), CleaningsCountSensor(entry),
        LastCleaningValueSensor(entry, "area"), LastCleaningValueSensor(entry, "time"),
    ])


class IjaiSensor(IjaiEntity, SensorEntity):
    entity_description: IjaiSensorDescription

    def __init__(self, entry: IjaiConfigEntry, description: IjaiSensorDescription) -> None:
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.st) if self.st else None


class MapUpdatedSensor(IjaiEntity, SensorEntity):
    """When the robot last uploaded its map to the cloud."""

    _attr_translation_key = "map_updated"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "map_updated")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.data.map.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        m = self.data.map.data
        return datetime.fromtimestamp(m.upload_time, timezone.utc) if m and m.upload_time else None


class _HistoryEntity(IjaiEntity, SensorEntity):
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.data.history_coordinator.async_add_listener(self.async_write_ha_state))


class LastCleaningSensor(_HistoryEntity):
    """When the last cleaning ended (from Xiaomi Cloud)."""

    _attr_translation_key = "last_cleaning"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:calendar-check"

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "last_cleaning")

    @property
    def native_value(self) -> datetime | None:
        h = self.data.history
        return datetime.fromtimestamp(h[0], timezone.utc) if h else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"recent": [datetime.fromtimestamp(t, timezone.utc).isoformat() for t in self.data.history[:20]]}


class CleaningsCountSensor(_HistoryEntity):
    """Number of cleanings in the last 30 days."""

    _attr_translation_key = "cleanings_30d"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:counter"

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "cleanings_30d")

    @property
    def native_value(self) -> int:
        return len(self.data.history)


class LastCleaningValueSensor(IjaiEntity, RestoreSensor):
    """Area / duration of the last finished cleaning.

    Xiaomi Cloud does not keep them, so the integration remembers the robot's counters at the moment
    a cleaning ends (status goes from working to docked) and restores them after a restart.
    """

    def __init__(self, entry: IjaiConfigEntry, which: str) -> None:
        super().__init__(entry, f"last_cleaning_{which}")
        self.which = which
        self._attr_translation_key = f"last_cleaning_{which}"
        if which == "area":
            self._attr_device_class = SensorDeviceClass.AREA
            self._attr_native_unit_of_measurement = UnitOfArea.SQUARE_METERS
        else:
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        self._attr_native_value = None
        self._was_active = False
        self._seen: int | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None:
            self._attr_native_value = last.native_value
        self._was_active = is_active(self.st)

    @callback
    def _handle_coordinator_update(self) -> None:
        st = self.st
        active = is_active(st)
        val = (st.cleaning_area_m2 if self.which == "area" else st.cleaning_time_min) if st else None
        if active and val is not None:
            self._seen = val  # counters reset when a new cleaning starts; keep the last value seen
        if self._was_active and not active:
            final = val if val is not None and val >= (self._seen or 0) else self._seen
            if final is not None:
                self._attr_native_value = final
        self._was_active = active
        super()._handle_coordinator_update()
