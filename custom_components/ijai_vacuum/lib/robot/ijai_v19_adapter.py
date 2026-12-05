"""Adapter for Xiaomi Robot Vacuum-Mop 2S (ijai.vacuum.v19), as verified on fw 4.3.3_0081:

* state  — read locally over miIO (fallback: through the cloud);
* commands — through Xiaomi Cloud /miotspec (local actions are acknowledged but ignored);
* map    — Xiaomi Cloud file `{owner}/{did}/0`, AES key with did or "0".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any

from ..cloud.xiaomi_cloud import CloudAuthError, CloudDevice, CloudError, XiaomiCloud
from ..map.ijai_map import MapDecodeError, MapKeyInputs, MapModel, decode
from . import ijai_v19_spec as spec
from .adapter import Capability, CommandError, Consumable, RobotAdapter, RobotState, Support
from .miio_protocol import MiioError, MiioProtocol
from .miot_client import MiotClient

_LOGGER = logging.getLogger(__name__)

STATE_PROPS = [
    spec.STATUS, spec.FAULT, spec.MODE, spec.SWEEP_TYPE, spec.BATTERY, spec.VOLUME,
    spec.REPEAT, spec.DOOR, spec.CLOTH, spec.SUCTION, spec.WATER,
    spec.CLEANING_TIME, spec.CLEANING_AREA, spec.CUR_MAP_ID, spec.MAP_NUM,
    spec.CARPET_BOOSTER,
    spec.DND_ENABLE, spec.DND_START_H, spec.DND_START_M, spec.DND_END_H, spec.DND_END_M,
]
CONSUMABLE_PROPS = [
    spec.MAIN_BRUSH_LIFE, spec.MAIN_BRUSH_HOURS, spec.SIDE_BRUSH_LIFE, spec.SIDE_BRUSH_HOURS,
    spec.FILTER_LIFE, spec.FILTER_HOURS, spec.MOP_LIFE, spec.MOP_HOURS,
]
CLEANING_STATUSES = {5, 6, 7}

_MODE_VALUES = {v: k for k, v in spec.MODE_NAMES.items()}
_SUCTION_VALUES = {v: k for k, v in spec.SUCTION_NAMES.items()}
_WATER_VALUES = {v: k for k, v in spec.WATER_NAMES.items()}


class IjaiV19Adapter(RobotAdapter):
    def __init__(self, host: str | None, token_hex: str | None, model: str, cloud: XiaomiCloud | None,
                 consumables_every: float = 600, did: str | None = None,
                 device: CloudDevice | None = None) -> None:
        self.model = model
        self.did = did or (device.did if device else None)
        self.cloud = cloud
        did_int = int(did or (device.did if device else 0) or 0) or None
        self.local = (MiotClient(MiioProtocol(host, token_hex, timeout=3, retries=2, did=did_int))
                      if host and token_hex else None)
        self._local_down_until = 0.0  # after a local failure, use the cloud for a while
        self.device: CloudDevice | None = device
        self.key: MapKeyInputs | None = None
        self._info: dict[str, Any] = {}
        self._consumables: list[Consumable] = []
        self._consumables_at = 0.0
        self._room_prefs: dict[int, dict[str, Any]] = {}
        self._room_prefs_raw: list[str] = []
        self._room_prefs_on: bool | None = None
        self._consumables_every = consumables_every
        self._map_hash: str | None = None
        self._map: MapModel | None = None
        self._last_rooms: str = ""
        # what the last start command was, so pause/resume use the matching action
        self._last_task: tuple[str, Any] = ("rooms", "")
        self._cloud_auth_required = False

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        if self.local:
            try:
                self._info = await self.local.info()
            except MiioError as exc:
                _LOGGER.warning("local miIO not reachable: %s", exc)
        await self._ensure_cloud_device()

    async def close(self) -> None:
        if self.cloud:
            await self.cloud.close()

    def set_cloud(self, cloud: XiaomiCloud) -> None:
        self.cloud = cloud
        self.key = None
        self._cloud_auth_required = False

    async def _ensure_cloud_device(self) -> CloudDevice | None:
        if self.device or not self.cloud or self.cloud.session is None:
            return self.device
        try:
            self.device = await self.cloud.find_vacuum(self.model, self.did)
        except CloudAuthError:
            self._cloud_auth_required = True
            return None
        except (CloudError, OSError) as exc:
            _LOGGER.warning("cloud device lookup failed: %s", exc)
            return None
        if self.device is None:
            _LOGGER.error("%s not found in the Xiaomi account", self.model)
        return self.device

    async def _ensure_key(self) -> MapKeyInputs | None:
        if self.key:
            return self.key
        dev = await self._ensure_cloud_device()
        if not dev:
            return None
        raw: Any = None
        if self.local:
            try:
                raw = await self.local.get_property(spec.MULTI_PROP)
            except (MiioError, RuntimeError):
                raw = None
        if raw is None and self.cloud:
            res = await self.cloud.miot_get_properties(dev.did, [(7, 45)])
            raw = res[0].get("value") if res else None
        sn = spec.extract_wifi_sn(raw or "")
        mac = dev.mac or self._info.get("mac")
        if not sn or not mac:
            return None
        self.key = MapKeyInputs(sn, dev.owner_uid, dev.did, self.model, mac)
        return self.key

    # ------------------------------------------------------------------ capabilities
    def capabilities(self) -> list[Capability]:
        V, E = Support.VERIFIED, Support.EXPERIMENTAL
        return [
            Capability("state", V, "status, battery, mode: local, cloud fallback"),
            Capability("map", V, "map from Xiaomi Cloud, every 10 s while cleaning"),
            Capability("clean_rooms", E, "cloud 7/3; acknowledged by the robot, run from HA not yet checked"),
            Capability("pause", E, "cloud"),
            Capability("resume", E, "cloud"),
            Capability("dock", E, "cloud 7/7"),
            Capability("clean_all", E, "cloud 7/3 with no rooms"),
            Capability("stop", E, "cloud"),
            Capability("locate", E, "find-robot sound"),
            Capability("mode", E, "sweep / sweep+mop / mop", list(_MODE_VALUES)),
            Capability("suction", E, "suction power", list(_SUCTION_VALUES)),
            Capability("water", E, "water flow", list(_WATER_VALUES)),
            Capability("repeat", E, "second pass"),
            Capability("consumables", V, "life of brushes, filter, mop: read"),
            Capability("consumable_reset", E, "7/1 reset-consumable"),
            Capability("zone_clean", E, "9/8 set-zone-point + 9/3, four corners in metres (vendor app format)"),
            Capability("point_clean", E, "9/9 start-point-clean-ii, x,y in metres"),
            Capability("volume", E, "4/2, 0..10"),
            Capability("carpet_booster", E, "7/44"),
            Capability("dnd", E, "12/1 set-notdisturb"),
            Capability("history", V, "end times of cleanings from cloud event 7.2"),
            Capability("room_preferences", E, "7/5 read, 7/4 + 7/6 write; entries type_id_mode_suction_water_twice_carpet (vendor app)"),
            Capability("room_edit", Support.UNSUPPORTED, "rename/split rooms is not implemented"),
            Capability("virtual_walls_edit", Support.UNSUPPORTED, "walls and no-go zones are shown only"),
        ]

    # ------------------------------------------------------------------ state
    async def _read_props(self, props: list[spec.Prop]) -> tuple[dict[str, Any], bool]:
        """Returns (values, via_local)."""
        if self.local and time.monotonic() >= self._local_down_until:
            try:
                res = await self.local.get_properties(props)
                return {k: r.value for k, r in res.items() if r.ok}, True
            except MiioError as exc:
                _LOGGER.debug("local read failed: %s", exc)
                self._local_down_until = time.monotonic() + 300
        dev = await self._ensure_cloud_device()
        if not dev or not self.cloud:
            raise MiioError("robot unreachable locally and cloud is not available")
        out: dict[str, Any] = {}
        by_key = {(p.siid, p.piid): p for p in props}
        for i in range(0, len(props), 15):
            chunk = props[i:i + 15]
            for r in await self.cloud.miot_get_properties(dev.did, [(p.siid, p.piid) for p in chunk]):
                p = by_key.get((r.get("siid"), r.get("piid")))
                if p and r.get("code", 0) == 0:
                    out[p.name] = r.get("value")
        return out, False

    async def read_state(self) -> RobotState:
        st = RobotState(model=self.model, firmware=self._info.get("fw_ver"),
                        name=self.device.name if self.device else None)
        try:
            v, via_local = await self._read_props(STATE_PROPS)
        except (MiioError, CloudError, OSError) as exc:
            if isinstance(exc, CloudAuthError):
                self._cloud_auth_required = True
            st.error = "robot unreachable"
            st.cloud_auth_required = self._cloud_auth_required
            return st
        st.local_ok = via_local
        st.cloud_ok = bool(self.cloud and self.cloud.session and self.device and not self._cloud_auth_required)
        st.cloud_auth_required = self._cloud_auth_required or not (self.cloud and self.cloud.session)
        st.updated_at = time.time()
        code = v.get("status")
        st.status_code = code
        st.status = spec.STATUS_NAMES.get(code, "unknown") if code is not None else "unknown"
        st.is_cleaning = code in CLEANING_STATUSES
        st.fault = v.get("fault")
        st.battery = v.get("battery")
        st.mode = spec.MODE_NAMES.get(v.get("mode"))
        st.suction = spec.SUCTION_NAMES.get(v.get("suction"))
        st.water = spec.WATER_NAMES.get(v.get("water"))
        st.repeat = bool(v["repeat_state"]) if "repeat_state" in v else None
        st.sweep_type = spec.SWEEP_TYPE_NAMES.get(v.get("sweep_type"))
        st.water_tank = spec.DOOR_NAMES.get(v.get("door_state"))
        st.mop_attached = bool(v["cloth_state"]) if "cloth_state" in v else None
        st.cleaning_time_min = v.get("cleaning_time")
        st.cleaning_area_m2 = v.get("cleaning_area")
        st.current_map_id = v.get("cur_map_id")
        st.map_count = v.get("map_num")
        st.volume = v.get("volume")
        st.carpet_booster = bool(v["carpet_booster"]) if "carpet_booster" in v else None
        if "dnd_enable" in v:
            st.dnd_enabled = bool(v["dnd_enable"])
            st.dnd_start = f"{v.get('dnd_start_hour', 0):02d}:{v.get('dnd_start_minute', 0):02d}"
            st.dnd_end = f"{v.get('dnd_end_hour', 0):02d}:{v.get('dnd_end_minute', 0):02d}"

        if time.time() - self._consumables_at > self._consumables_every:
            try:
                c, _ = await self._read_props(CONSUMABLE_PROPS)
                self._consumables = [
                    Consumable("main_brush", c.get("main_brush_life"), c.get("main_brush_hours")),
                    Consumable("side_brush", c.get("side_brush_life"), c.get("side_brush_hours")),
                    Consumable("filter", c.get("filter_life"), c.get("filter_hours")),
                    Consumable("mop", c.get("mop_life"), c.get("mop_hours")),
                ]
                self._consumables_at = time.time()
            except (MiioError, CloudError, OSError):
                pass
            await self._read_room_prefs(st.current_map_id)
        st.consumables = self._consumables
        st.room_settings = self._room_prefs
        st.room_settings_on = self._room_prefs_on
        return st

    # ------------------------------------------------------------------ map
    async def fetch_map(self) -> tuple[MapModel | None, str | None]:
        if not self.cloud or not self.cloud.session:
            return None, None
        key = await self._ensure_key()
        if not key or not self.device:
            return self._map, self._map_hash
        try:
            raw = await self.cloud.download(await self.cloud.get_map_url(self.device.owner_uid, self.device.did, "0"))
        except CloudAuthError:
            self._cloud_auth_required = True
            return self._map, self._map_hash
        except (CloudError, OSError) as exc:
            _LOGGER.warning("map download failed: %s", exc)
            return self._map, self._map_hash
        h = hashlib.md5(raw).hexdigest()
        if h == self._map_hash and self._map is not None:
            return self._map, h
        try:
            m = await asyncio.to_thread(decode, raw, key)
        except MapDecodeError as exc:
            _LOGGER.error("map decode failed: %s", exc)
            return self._map, self._map_hash
        self._map, self._map_hash = m, h
        return m, h

    # ------------------------------------------------------------------ commands
    async def _cloud_action(self, action: spec.Action, args: list[Any]) -> None:
        if (action.siid, action.aiid) in spec.FORBIDDEN_ACTIONS:
            raise CommandError("command is blocked by policy")
        if not self.cloud or not self.cloud.session:
            raise CommandError("Xiaomi Cloud login required")
        dev = await self._ensure_cloud_device()
        if not dev:
            raise CommandError("robot not found in the Xiaomi account")
        try:
            res = await self.cloud.miot_action(dev.did, action.siid, action.aiid, args)
        except CloudAuthError as exc:
            self._cloud_auth_required = True
            raise CommandError("Xiaomi Cloud session expired") from exc
        except (CloudError, OSError) as exc:
            raise CommandError(f"Xiaomi Cloud error: {exc}") from exc
        code = res.get("code", 0)
        if code != 0:
            raise CommandError(f"robot rejected the command (code {code})")
        _LOGGER.info("action %s/%s %s ok", action.siid, action.aiid, action.name)

    async def _cloud_set(self, props: list[tuple[spec.Prop, Any]]) -> None:
        if not self.cloud or not self.cloud.session:
            raise CommandError("Xiaomi Cloud login required")
        dev = await self._ensure_cloud_device()
        if not dev:
            raise CommandError("robot not found in the Xiaomi account")
        try:
            res = await self.cloud.miot_set_properties(dev.did, [(p.siid, p.piid, v) for p, v in props])
        except CloudAuthError as exc:
            self._cloud_auth_required = True
            raise CommandError("Xiaomi Cloud session expired") from exc
        except (CloudError, OSError) as exc:
            raise CommandError(f"Xiaomi Cloud error: {exc}") from exc
        bad = [r for r in res if r.get("code", 0) != 0]
        if bad:
            raise CommandError(f"robot rejected the setting (code {bad[0].get('code')})")

    async def clean_all(self) -> None:
        self._last_rooms = ""
        self._last_task = ("rooms", "")
        await self._cloud_action(spec.A_SET_ROOM_CLEAN, ["", 0, 1])

    async def clean_rooms(self, room_ids: list[int]) -> None:
        if not room_ids:
            raise CommandError("no rooms selected")
        if any(not (10 <= r <= 59) for r in room_ids):
            raise CommandError("invalid room id")
        ids = ",".join(str(r) for r in room_ids)
        self._last_rooms = ids
        self._last_task = ("rooms", ids)
        await self._cloud_action(spec.A_SET_ROOM_CLEAN, [ids, 0, 1])

    async def clean_zone(self, x1: float, y1: float, x2: float, y2: float) -> None:
        """Clean one rectangle given by two opposite corners in map metres (same as the map JSON)."""
        x0, x1_ = sorted((float(x1), float(x2)))
        y0, y1_ = sorted((float(y1), float(y2)))
        if x1_ - x0 < 0.3 or y1_ - y0 < 0.3:
            raise CommandError("zone is too small (min 0.3 m)")
        if x1_ - x0 > 30 or y1_ - y0 > 30:
            raise CommandError("zone is too large")
        corners = [(x0, y1_), (x0, y0), (x1_, y0), (x1_, y1_)]  # order used by the vendor app
        pts = ",".join(f"{c:.3f}" for p in corners for c in p)
        await self._cloud_action(spec.A_SET_ZONE_POINT, [pts])
        self._last_task = ("zone", pts)
        await self._cloud_action(spec.A_START_ZONE_CLEAN, [])

    async def goto_point(self, x: float, y: float) -> None:
        """Send the robot to a point (map metres) and spot-clean there."""
        pt = f"{float(x):.3f},{float(y):.3f}"
        self._last_task = ("point", pt)
        await self._cloud_action(spec.A_START_POINT_CLEAN_II, [pt])

    async def pause(self) -> None:
        kind, _ = self._last_task
        if kind == "zone":
            await self._cloud_action(spec.A_PAUSE_ZONE_CLEAN, [0])
        elif kind == "point":
            await self._cloud_action(spec.A_PAUSE_POINT_CLEAN, [0])
        else:
            await self._cloud_action(spec.A_SET_ROOM_CLEAN, [self._last_rooms, 0, 2])

    async def resume(self) -> None:
        kind, arg = self._last_task
        if kind == "zone":
            await self._cloud_action(spec.A_START_ZONE_CLEAN, [])
        elif kind == "point":
            await self._cloud_action(spec.A_START_POINT_CLEAN_II, [arg])
        else:
            await self._cloud_action(spec.A_SET_ROOM_CLEAN, [self._last_rooms, 0, 1])

    async def stop(self) -> None:
        await self._cloud_action(spec.A_SET_ROOM_CLEAN, [self._last_rooms, 0, 0])

    async def dock(self) -> None:
        await self._cloud_action(spec.A_SET_GO_CHARGING, [1])

    async def locate(self) -> None:
        await self._cloud_set([(spec.ALARM, True)])

    async def set_cleaning_settings(self, mode: str | None = None, suction: str | None = None,
                                    water: str | None = None, repeat: bool | None = None) -> None:
        props: list[tuple[spec.Prop, Any]] = []
        try:
            if mode is not None:
                props.append((spec.MODE, _MODE_VALUES[mode]))
            if suction is not None:
                props.append((spec.SUCTION, _SUCTION_VALUES[suction]))
            if water is not None:
                props.append((spec.WATER, _WATER_VALUES[water]))
        except KeyError as exc:
            raise CommandError(f"invalid value: {exc}") from exc
        if repeat is not None:
            props.append((spec.REPEAT, 1 if repeat else 0))
        if props:
            await self._cloud_set(props)

    # ------------------------------------------------------------------ settings, maintenance
    async def reset_consumable(self, key: str) -> None:
        idx = spec.CONSUMABLE_INDEX.get(key)
        if idx is None:
            raise CommandError(f"unknown consumable: {key}")
        await self._cloud_action(spec.A_RESET_CONSUMABLE, [idx])
        self._consumables_at = 0.0  # re-read on the next update

    async def set_volume(self, volume: int) -> None:
        if not 0 <= int(volume) <= 10:
            raise CommandError("volume must be 0..10")
        await self._cloud_set([(spec.VOLUME, int(volume))])

    async def set_carpet_booster(self, on: bool) -> None:
        await self._cloud_set([(spec.CARPET_BOOSTER, 1 if on else 0)])

    async def set_dnd(self, enabled: bool, start: str, end: str, utc_offset_s: int) -> None:
        """start/end are local "HH:MM". The robot takes all fields at once (12/1).

        The vendor app sends the phone's JS getTimezoneOffset() in seconds: UTC+3 -> -10800.
        """
        try:
            sh, sm = (int(x) for x in start.split(":")[:2])
            eh, em = (int(x) for x in end.split(":")[:2])
        except (ValueError, AttributeError) as exc:
            raise CommandError("time must be HH:MM") from exc
        if not (0 <= sh < 24 and 0 <= eh < 24 and 0 <= sm < 60 and 0 <= em < 60):
            raise CommandError("time must be HH:MM")
        await self._cloud_action(spec.A_SET_NOTDISTURB, [1 if enabled else 0, sh, sm, eh, em, -int(utc_offset_s)])

    async def last_cleanings(self, days: int = 30, limit: int = 50) -> list[int]:
        """Unix times when cleanings ended (event 7.2 kept by Xiaomi Cloud), newest first."""
        dev = await self._ensure_cloud_device()
        if not dev or not self.cloud:
            return []
        now = int(time.time())
        try:
            res = await self.cloud.call("/user/get_user_device_data", {
                "did": dev.did, "key": "7.2", "type": "event",
                "time_start": now - days * 86400, "time_end": now, "limit": limit,
            })
        except (CloudError, OSError) as exc:
            _LOGGER.debug("cleaning history not available: %s", exc)
            return []
        rows = res.get("result") if isinstance(res, dict) else None
        return sorted((int(r["time"]) for r in rows or [] if r.get("time")), reverse=True)

    # ------------------------------------------------------------------ per-room settings
    # Entry format of the vendor app: "<type>_<room>_<mode>_<suction>_<water>_<twice>_<carpet>",
    # type 1 = room. The whole list is sent at once as a JSON array of strings (7/4).
    async def _read_room_prefs(self, map_id: int | None) -> None:
        dev = await self._ensure_cloud_device()
        if not dev or not self.cloud or map_id is None:
            return
        try:
            res = await self.cloud.miot_action(dev.did, 7, 5, [map_id])
        except (CloudError, OSError) as exc:
            _LOGGER.debug("room preferences not available: %s", exc)
            return
        out = res.get("out") if res.get("code", 0) == 0 else None
        if not out:
            return
        try:
            raw = json.loads(out[0]) if isinstance(out[0], str) and out[0] else []
        except ValueError:
            raw = []
        self._room_prefs_raw = [str(x) for x in raw]
        self._room_prefs_on = bool(out[1]) if len(out) > 1 else None
        prefs: dict[int, dict[str, Any]] = {}
        for item in self._room_prefs_raw:
            f = item.split("_")
            if len(f) < 7 or f[0] != "1":
                continue
            try:
                rid, mode, wind, water, twice, carpet = (int(x) for x in f[1:7])
            except ValueError:
                continue
            prefs[rid] = {"mode": spec.MODE_NAMES.get(mode), "suction": spec.SUCTION_NAMES.get(wind),
                          "water": spec.WATER_NAMES.get(water), "repeat": bool(twice), "carpet": carpet}
        self._room_prefs = prefs

    async def set_room_settings(self, room_id: int, map_id: int | None, mode: str, suction: str, water: str,
                                repeat: bool) -> None:
        if map_id is None:
            raise CommandError("current map id is unknown")
        try:
            entry = (f"1_{int(room_id)}_{_MODE_VALUES[mode]}_{_SUCTION_VALUES[suction]}_"
                     f"{_WATER_VALUES[water]}_{1 if repeat else 0}_"
                     f"{self._room_prefs.get(int(room_id), {}).get('carpet', 0)}")
        except KeyError as exc:
            raise CommandError(f"invalid value: {exc}") from exc
        items = [x for x in self._room_prefs_raw if not x.startswith(f"1_{int(room_id)}_")] + [entry]
        await self._cloud_action(spec.A_SET_PREFERENCE_CLEAN, [json.dumps(items, separators=(",", ":")), map_id])
        await self._cloud_action(spec.A_SET_PREFERENCE_TYPE, [1])
        await self._read_room_prefs(map_id)

    async def set_room_settings_enabled(self, on: bool) -> None:
        """Room settings on: each room uses its own settings; off: the global ones."""
        await self._cloud_action(spec.A_SET_PREFERENCE_TYPE, [1 if on else 0])
        self._room_prefs_on = on

    async def clear_room_settings(self, map_id: int | None) -> None:
        if map_id is None:
            raise CommandError("current map id is unknown")
        await self._cloud_action(spec.A_ERASE_PREFERENCE, ["", map_id, 1])
        await self._read_room_prefs(map_id)
