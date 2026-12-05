"""MIoT mapping for ijai.vacuum.v19 (Xiaomi Robot Vacuum-Mop 2S, XMSTJQR2S).

Source: https://home.miot-spec.com/spec/ijai.vacuum.v19
URN:    urn:miot-spec-v2:device:vacuum:0000A006:ijai-v19:1
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Prop:
    siid: int
    piid: int
    name: str
    readable: bool = True


@dataclass(frozen=True)
class Action:
    siid: int
    aiid: int
    name: str
    safe_read: bool = False  # True: only returns data, does not move the robot or change the map


# ---- properties ----------------------------------------------------------
STATUS = Prop(2, 1, "status")
FAULT = Prop(2, 2, "fault")
MODE = Prop(2, 4, "mode")
SWEEP_TYPE = Prop(2, 8, "sweep_type")
BATTERY = Prop(3, 1, "battery")
ALARM = Prop(4, 1, "alarm")
VOLUME = Prop(4, 2, "volume")
REPEAT = Prop(7, 1, "repeat_state")
DOOR = Prop(7, 3, "door_state")
CLOTH = Prop(7, 4, "cloth_state")
SUCTION = Prop(7, 5, "suction")
WATER = Prop(7, 6, "water")
MOP_ROUTE = Prop(7, 7, "mop_route")
SIDE_BRUSH_LIFE = Prop(7, 8, "side_brush_life")
SIDE_BRUSH_HOURS = Prop(7, 9, "side_brush_hours")
MAIN_BRUSH_LIFE = Prop(7, 10, "main_brush_life")
MAIN_BRUSH_HOURS = Prop(7, 11, "main_brush_hours")
FILTER_LIFE = Prop(7, 12, "filter_life")
FILTER_HOURS = Prop(7, 13, "filter_hours")
MOP_LIFE = Prop(7, 14, "mop_life")
MOP_HOURS = Prop(7, 15, "mop_hours")
TIME_ZONE = Prop(7, 20, "time_zone")
CUR_LANG = Prop(7, 21, "cur_lang")
CLEANING_TIME = Prop(7, 22, "cleaning_time")
CLEANING_AREA = Prop(7, 23, "cleaning_area")
DIRT_RECOGNIZE = Prop(7, 35, "dirt_recognize")
PET_RECOGNIZE = Prop(7, 36, "pet_recognize")
AI_RECOGNIZE = Prop(7, 42, "ai_recognize")
CARPET_BOOSTER = Prop(7, 44, "carpet_booster")
MULTI_PROP = Prop(7, 45, "multi_prop_vacuum")
TANK_SHAKE = Prop(7, 48, "tank_shake")
SHAKE_SHIFT = Prop(7, 50, "shake_shift")
MAP_ENCRYPT = Prop(7, 55, "map_encrypt")
TARGET_POINT = Prop(9, 5, "target_point")
REMEMBER_MAP = Prop(10, 1, "remember_map")
CUR_MAP_ID = Prop(10, 2, "cur_map_id")
MAP_NUM = Prop(10, 3, "map_num")
CUR_CLEANING_PATH = Prop(10, 5, "cur_cleaning_path")
BUILD_MAP = Prop(10, 14, "build_map")
HAS_NEW_MAP = Prop(10, 19, "has_new_map")
DND_ENABLE = Prop(12, 1, "dnd_enable")
DND_START_H = Prop(12, 2, "dnd_start_hour")
DND_START_M = Prop(12, 3, "dnd_start_minute")
DND_END_H = Prop(12, 4, "dnd_end_hour")
DND_END_M = Prop(12, 5, "dnd_end_minute")

READABLE_PROPS: list[Prop] = [
    STATUS, FAULT, MODE, SWEEP_TYPE, BATTERY, ALARM, VOLUME,
    REPEAT, DOOR, CLOTH, SUCTION, WATER, MOP_ROUTE,
    SIDE_BRUSH_LIFE, SIDE_BRUSH_HOURS, MAIN_BRUSH_LIFE, MAIN_BRUSH_HOURS,
    FILTER_LIFE, FILTER_HOURS, MOP_LIFE, MOP_HOURS,
    TIME_ZONE, CUR_LANG, CLEANING_TIME, CLEANING_AREA,
    DIRT_RECOGNIZE, PET_RECOGNIZE, AI_RECOGNIZE, CARPET_BOOSTER, MULTI_PROP,
    TANK_SHAKE, SHAKE_SHIFT, MAP_ENCRYPT, TARGET_POINT,
    REMEMBER_MAP, CUR_MAP_ID, MAP_NUM, CUR_CLEANING_PATH, BUILD_MAP, HAS_NEW_MAP,
    DND_ENABLE, DND_START_H, DND_START_M, DND_END_H, DND_END_M,
]

# ---- actions -------------------------------------------------------------
A_START_SWEEP = Action(2, 1, "start_sweep")
A_STOP_SWEEPING = Action(2, 2, "stop_sweeping")
A_START_ONLY_SWEEP = Action(2, 3, "start_only_sweep")
A_START_SWEEP_MOP = Action(2, 5, "start_sweep_mop")
A_START_MOP = Action(2, 6, "start_mop")
A_START_ROOM_SWEEP = Action(2, 7, "start_room_sweep")
A_START_CHARGE = Action(3, 1, "start_charge")
A_RESET_CONSUMABLE = Action(7, 1, "reset_consumable")
A_SET_ROOM_CLEAN = Action(7, 3, "set_room_clean")  # in: room_ids(str), mode(0 global/1 edge), oper(0 stop/1 start/2 pause)
A_SET_PREFERENCE_CLEAN = Action(7, 4, "set_preference_clean")
A_GET_PREFERENCE_CLEAN = Action(7, 5, "get_preference_clean", safe_read=True)  # in: map id; out: [prefs, on, prefs_ii, on_ii]
A_SET_PREFERENCE_TYPE = Action(7, 6, "set_preference_type")  # in: 0 auto / 1 room / 2 material
A_ERASE_PREFERENCE = Action(7, 8, "erase_preference")  # in: room ids, map id, prefer type
A_SET_GO_CHARGING = Action(7, 7, "set_go_charging")  # in: 1 start / 0 stop
A_PAUSE_POINT_CLEAN = Action(9, 2, "pause_point_clean")  # in: pause_type (0 pause)
A_START_ZONE_CLEAN = Action(9, 3, "start_zone_clean")
A_PAUSE_ZONE_CLEAN = Action(9, 4, "pause_zone_clean")  # in: pause_type (0 pause)
A_SET_VIRTUAL_WALL = Action(9, 6, "set_virtual_wall")
A_SET_ZONE_POINT = Action(9, 8, "set_zone_point")  # in: "x1,y1,...,x4,y4" in metres (4 corners)
A_START_POINT_CLEAN_II = Action(9, 9, "start_point_clean_ii")  # in: "x,y" in metres
A_GET_MAP_LIST = Action(10, 1, "get_map_list", safe_read=True)
A_SET_CUR_MAP = Action(10, 3, "set_cur_map")
A_RENAME_MAP = Action(10, 5, "rename_map")
A_UPLOAD_BY_MAPTYPE = Action(10, 6, "upload_by_maptype")  # asks robot to upload map to cloud
A_RENAME_ROOM = Action(10, 7, "rename_room")
A_ARRANGE_ROOM = Action(10, 8, "arrange_room")
A_SPLIT_ROOM = Action(10, 9, "split_room")
A_GET_CUR_PATH = Action(10, 12, "get_cur_path", safe_read=True)
A_GET_MAP_ROOM_LIST = Action(10, 13, "get_map_room_list", safe_read=True)
A_SET_NOTDISTURB = Action(12, 1, "set_notdisturb")  # in: enable, start h, start m, end h, end m, timezone

# Never sent by this application: delete map (10/4), reset map (10/10, 10/16), new map (10/11, 10/17).
FORBIDDEN_ACTIONS = {(10, 4), (10, 10), (10, 11), (10, 16), (10, 17)}

# consumable-index for reset_consumable (7/1)
CONSUMABLE_INDEX = {"main_brush": 1, "side_brush": 2, "filter": 3, "mop": 4}

# ---- enums ---------------------------------------------------------------
STATUS_NAMES = {
    0: "sleep", 1: "idle", 2: "paused", 3: "returning", 4: "charging",
    5: "sweeping", 6: "sweeping_mopping", 7: "mopping", 8: "upgrading",
}
MODE_NAMES = {0: "sweep", 1: "sweep_mop", 2: "mop"}
SWEEP_TYPE_NAMES = {0: "global", 1: "mop", 2: "edge", 3: "zone", 4: "point", 5: "remote", 6: "mapping", 7: "room", 8: "floor"}
SUCTION_NAMES = {0: "silent", 1: "standard", 2: "medium", 3: "turbo"}
WATER_NAMES = {0: "low", 1: "mid", 2: "high"}
DOOR_NAMES = {0: "none", 1: "dust_box", 2: "water_tank", 3: "two_in_one"}
BUILD_MAP_NAMES = {0: "none", 1: "building", 2: "cleaning"}

# Index of wifi serial inside the comma-separated 7/45 string (used for the map AES key).
WIFI_SN_POS = 11
WIFI_SN_LEN = 18


def extract_wifi_sn(multi_prop: str) -> str | None:
    parts = str(multi_prop).split(",")
    if len(parts) <= WIFI_SN_POS:
        return None
    sn = parts[WIFI_SN_POS].replace('"', "").strip()[:WIFI_SN_LEN]
    return sn or None
