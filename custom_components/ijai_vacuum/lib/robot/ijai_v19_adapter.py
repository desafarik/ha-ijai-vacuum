"""Adapter for Xiaomi Robot Vacuum-Mop 2S (ijai.vacuum.v19), as verified on fw 4.3.3_0081:

* state  — read locally over miIO (fallback: through the cloud);
* commands — through Xiaomi Cloud /miotspec (local actions are acknowledged but ignored);
* map    — Xiaomi Cloud file `{owner}/{did}/0`, AES key with did or "0".
"""

from __future__ import annotations

import asyncio
import hashlib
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
        self._consumables_every = consumables_every
        self._map_hash: str | None = None
        self._map: MapModel | None = None
        self._last_rooms: str = ""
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
            Capability("state", V, "статус, батарея, режим — локально"),
            Capability("map", V, "карта из Xiaomi Cloud, обновление каждые 5–10 с во время уборки"),
            Capability("clean_rooms", V, "через облако"),
            Capability("pause", V, "через облако"),
            Capability("resume", V, "через облако, продолжает текущую уборку"),
            Capability("dock", V, "через облако"),
            Capability("clean_all", E, "уборка всей квартиры: команда из спецификации, на роботе не проверялась"),
            Capability("stop", E, "остановка без возврата на базу: не проверялась"),
            Capability("locate", E, "звуковой сигнал «найти робота»: не проверялся"),
            Capability("mode", E, "сухая / сухая+влажная / влажная: не проверялось", list(_MODE_VALUES)),
            Capability("suction", E, "мощность всасывания: не проверялась", list(_SUCTION_VALUES)),
            Capability("water", E, "подача воды: не проверялась", list(_WATER_VALUES)),
            Capability("repeat", E, "повторный проход: не проверялся"),
            Capability("consumables", V, "ресурс расходников — только чтение"),
            Capability("zone_clean", Support.UNSUPPORTED, "формат координат ещё не проверен"),
            Capability("point_clean", Support.UNSUPPORTED, "формат координат ещё не проверен"),
            Capability("room_edit", Support.UNSUPPORTED, "переименование/разделение комнат на роботе пока не реализовано"),
            Capability("virtual_walls_edit", Support.UNSUPPORTED, "стены и запретные зоны пока только отображаются"),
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
        st.consumables = self._consumables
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
        await self._cloud_action(spec.A_SET_ROOM_CLEAN, ["", 0, 1])

    async def clean_rooms(self, room_ids: list[int]) -> None:
        if not room_ids:
            raise CommandError("no rooms selected")
        if any(not (10 <= r <= 59) for r in room_ids):
            raise CommandError("invalid room id")
        ids = ",".join(str(r) for r in room_ids)
        self._last_rooms = ids
        await self._cloud_action(spec.A_SET_ROOM_CLEAN, [ids, 0, 1])

    async def pause(self) -> None:
        await self._cloud_action(spec.A_SET_ROOM_CLEAN, [self._last_rooms, 0, 2])

    async def resume(self) -> None:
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
