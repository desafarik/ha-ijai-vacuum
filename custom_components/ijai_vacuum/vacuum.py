"""Vacuum entity."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import voluptuous as vol
from homeassistant.components.vacuum import StateVacuumEntity, VacuumActivity, VacuumEntityFeature

try:  # Home Assistant 2026.x: native "clean area" (vacuum segments mapped to HA areas)
    from homeassistant.components.vacuum import Segment
    CLEAN_AREA = VacuumEntityFeature.CLEAN_AREA
except ImportError:  # older Home Assistant: rooms via ijai_vacuum.clean_rooms only
    Segment = None  # type: ignore[assignment,misc]
    CLEAN_AREA = VacuumEntityFeature(0)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ATTR_ROOMS, DOMAIN, SERVICE_CLEAN_ROOMS, SERVICE_CLEAN_ZONE, SERVICE_GOTO, SERVICE_SET_ROOM_SETTINGS
from .coordinator import IjaiConfigEntry
from .entity import IjaiEntity
from .lib.robot.ijai_v19_spec import MODE_NAMES, SUCTION_NAMES, WATER_NAMES

ACTIVITY = {
    "sleep": VacuumActivity.IDLE,
    "idle": VacuumActivity.IDLE,
    "paused": VacuumActivity.PAUSED,
    "returning": VacuumActivity.RETURNING,
    "charging": VacuumActivity.DOCKED,
    "sweeping": VacuumActivity.CLEANING,
    "sweeping_mopping": VacuumActivity.CLEANING,
    "mopping": VacuumActivity.CLEANING,
    "upgrading": VacuumActivity.DOCKED,
}
FAN_SPEEDS = list(SUCTION_NAMES.values())


async def async_setup_entry(hass: HomeAssistant, entry: IjaiConfigEntry, add: AddEntitiesCallback) -> None:
    add([IjaiVacuum(entry)])
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_CLEAN_ROOMS,
        {vol.Required(ATTR_ROOMS): vol.All(cv.ensure_list, [vol.Any(vol.Coerce(int), cv.string)])},
        "async_clean_rooms",
    )
    platform.async_register_entity_service(
        SERVICE_CLEAN_ZONE,
        {vol.Required("x1"): vol.Coerce(float), vol.Required("y1"): vol.Coerce(float),
         vol.Required("x2"): vol.Coerce(float), vol.Required("y2"): vol.Coerce(float)},
        "async_clean_zone",
    )
    platform.async_register_entity_service(
        SERVICE_GOTO,
        {vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float)},
        "async_goto",
    )
    platform.async_register_entity_service(
        SERVICE_SET_ROOM_SETTINGS,
        {vol.Required(ATTR_ROOMS): vol.All(cv.ensure_list, [vol.Any(vol.Coerce(int), cv.string)]),
         vol.Required("mode"): vol.In(list(MODE_NAMES.values())),
         vol.Required("suction"): vol.In(list(SUCTION_NAMES.values())),
         vol.Required("water"): vol.In(list(WATER_NAMES.values())),
         vol.Optional("repeat", default=False): cv.boolean},
        "async_set_room_settings",
    )


class IjaiVacuum(IjaiEntity, StateVacuumEntity):
    _attr_name = None  # the device name
    _attr_translation_key = "robot"
    _attr_fan_speed_list = FAN_SPEEDS
    _attr_supported_features = (
        VacuumEntityFeature.STATE
        | VacuumEntityFeature.START
        | VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.LOCATE
        | VacuumEntityFeature.FAN_SPEED
        | CLEAN_AREA
    )

    def __init__(self, entry: IjaiConfigEntry) -> None:
        super().__init__(entry, "vacuum")
        self._segments_issue = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # room list lives in the map: re-publish attributes when the map changes
        self.async_on_remove(self.data.map.async_add_listener(self._handle_coordinator_update))

    @property
    def activity(self) -> VacuumActivity | None:
        return ACTIVITY.get(self.st.status) if self.st else None

    @property
    def fan_speed(self) -> str | None:
        return self.st.suction if self.st else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self.st
        m = self.data.map.data
        rooms = [{"id": r["id"], "name": r.get("name") or f"Room {r['id']}"}
                 for r in (m.rooms if m else []) if r.get("cells")]
        return {
            "status": st.status if st else None,
            "battery": st.battery if st else None,
            "cleaning_area": st.cleaning_area_m2 if st else None,
            "cleaning_time": st.cleaning_time_min if st else None,
            "mode": st.mode if st else None,
            "rooms": rooms,
            "last_rooms": [int(x) for x in self.data.adapter._last_rooms.split(",") if x],  # noqa: SLF001
            "local_connection": st.local_ok if st else None,
            "room_settings": {str(k): v for k, v in st.room_settings.items()} if st else {},
            "room_settings_on": st.room_settings_on if st else None,
            "last_cleanings": [datetime.fromtimestamp(t, timezone.utc).isoformat() for t in self.data.history[:10]],
        }

    async def async_start(self) -> None:
        if self.st and self.st.status == "paused":
            await self.run(self.data.adapter.resume)
        else:
            await self.run(self.data.adapter.clean_all)

    async def async_pause(self) -> None:
        await self.run(self.data.adapter.pause)

    async def async_stop(self, **kwargs: Any) -> None:
        await self.run(self.data.adapter.stop)

    async def async_return_to_base(self, **kwargs: Any) -> None:
        await self.run(self.data.adapter.dock)

    async def async_locate(self, **kwargs: Any) -> None:
        await self.run(self.data.adapter.locate)

    async def async_set_fan_speed(self, fan_speed: str, **kwargs: Any) -> None:
        await self.run(lambda: self.data.adapter.set_cleaning_settings(suction=fan_speed))

    # ---- Home Assistant "clean area" (2026.x) --------------------------------
    def _segments(self) -> list[Any]:
        m = self.data.map.data
        return [Segment(id=str(r["id"]), name=r.get("name") or f"Room {r['id']}")
                for r in (m.rooms if m else []) if r.get("cells")]

    async def async_get_segments(self) -> list[Any]:
        return self._segments()

    async def async_clean_segments(self, segment_ids: list[str], **kwargs: Any) -> None:
        ids = [int(s) for s in segment_ids]
        await self.run(lambda: self.data.adapter.clean_rooms(ids))

    @callback
    def _check_segments_changed(self) -> None:
        """Ask the user to re-map areas when the robot's rooms change (HA repair issue)."""
        if Segment is None or self.registry_entry is None:
            return
        seen = self.last_seen_segments
        if seen is None:
            return
        now = {(s.id, s.name) for s in self._segments()}
        changed = bool(now) and now != {(s.id, s.name) for s in seen}
        if changed and not self._segments_issue:
            self.async_create_segments_issue()
        self._segments_issue = changed

    @callback
    def _handle_coordinator_update(self) -> None:
        self._check_segments_changed()
        super()._handle_coordinator_update()

    async def async_clean_zone(self, x1: float, y1: float, x2: float, y2: float) -> None:
        """Clean a rectangle; corners in map metres (the coordinates of the map card / map JSON)."""
        await self.run(lambda: self.data.adapter.clean_zone(x1, y1, x2, y2))

    async def async_goto(self, x: float, y: float) -> None:
        """Drive to a point (map metres) and spot-clean there."""
        await self.run(lambda: self.data.adapter.goto_point(x, y))

    async def async_set_room_settings(self, rooms: list[int | str], mode: str, suction: str, water: str,
                                      repeat: bool = False) -> None:
        """Own mode / suction / water / second pass for the given rooms (switches room settings on)."""
        ids = self._resolve_rooms(rooms)
        map_id = self.st.current_map_id if self.st else None

        async def go() -> None:
            for rid in ids:
                await self.data.adapter.set_room_settings(rid, map_id, mode, suction, water, repeat)
        await self.run(go)

    async def async_clean_rooms(self, rooms: list[int | str]) -> None:
        """Clean the given rooms: room ids (10, 11, …) or room names as shown in the map."""
        ids = self._resolve_rooms(rooms)
        await self.run(lambda: self.data.adapter.clean_rooms(ids))

    @callback
    def _resolve_rooms(self, rooms: list[int | str]) -> list[int]:
        m = self.data.map.data
        known = {r["id"]: (r.get("name") or "").strip().lower() for r in (m.rooms if m else [])}
        by_name = {name: rid for rid, name in known.items() if name}
        out: list[int] = []
        for item in rooms:
            rid: int | None = None
            if isinstance(item, int) or (isinstance(item, str) and item.strip().isdigit()):
                rid = int(item)
            elif isinstance(item, str):
                rid = by_name.get(item.strip().lower())
            if rid is None or (known and rid not in known):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="unknown_room",
                    translation_placeholders={"room": str(item)},
                )
            if rid not in out:
                out.append(rid)
        if not out:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_rooms")
        return out
