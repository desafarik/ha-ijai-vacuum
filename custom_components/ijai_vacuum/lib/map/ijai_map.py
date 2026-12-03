"""Decode iJai cloud maps into a frontend-friendly model and a diagnostic PNG.

Pipeline: base64 → AES-128-ECB (key from wifi_sn + owner uid + did + mac + model) → hex → zlib
→ protobuf RobotMap. Decryption, protobuf schema and "beautify" step come from the
`vacuum-map-parser-ijai` package (Apache-2.0); the data model below is ours.

Coordinate system
-----------------
World coordinates are the robot's map units (metres for v19 — confirmed on a real map
in stage 4). Grid cell (col,row) covers world x in [minX + col*rx, …), y in [minY + row*ry, …),
where rx = (maxX-minX)/sizeX. Row 0 is the *lowest* y, so when drawing on screen the rows
are flipped (screen_y = sizeY-1-row).
"""

from __future__ import annotations

import base64
import math
import zlib
from dataclasses import dataclass, field
from typing import Any

from vacuum_map_parser_ijai import RobotMap_pb2
from vacuum_map_parser_ijai import beautify_min as beautify
from vacuum_map_parser_ijai.aes_decryptor import decrypt as ijai_decrypt

PIXEL_OUTSIDE = 0
PIXEL_SCAN = 1
PIXEL_NEW_AREA = 2
PIXEL_WALL = 255
ROOM_MIN, ROOM_MAX = 10, 59
SELECTED_MIN, SELECTED_MAX = 60, 109

WALL_TYPE_VIRTUAL = 2
WALL_TYPE_NO_GO = 3
WALL_TYPE_NO_MOP = 6
POSITION_UNKNOWN = 1100.0


class MapDecodeError(Exception):
    pass


@dataclass
class MapKeyInputs:
    wifi_sn: str
    owner_uid: str
    did: str
    model: str
    mac: str


    # The id that worked last time (set by decrypt_map). On ijai.vacuum.v19 fw 4.3.3_0081 old maps
    # were encrypted with the real did, maps uploaded after a cleaning — with did "0" (verified).
    key_did: str | None = None

    def did_candidates(self) -> list[str]:
        out: list[str] = []
        for c in (self.key_did, self.did, "0"):
            if c is not None and c not in out:
                out.append(c)
        return out


def decrypt_map(raw: bytes, k: MapKeyInputs) -> bytes:
    """Return the raw protobuf bytes. Tries the known did variants and remembers the working one."""
    errors = []
    for did in k.did_candidates():
        try:
            data = zlib.decompress(ijai_decrypt(raw, k.wifi_sn, k.owner_uid, did, k.model, k.mac))
        except (ValueError, zlib.error) as exc:  # "Padding is incorrect" == wrong key inputs
            errors.append(f"did={'real' if did == k.did else did}: {exc}")
            continue
        k.key_did = did
        return data
    raise MapDecodeError("AES decryption failed (wrong wifi_sn/uid/mac?): " + "; ".join(errors))


def parse_robot_map(pb: bytes) -> RobotMap_pb2.RobotMap:
    rm = RobotMap_pb2.RobotMap()
    rm.ParseFromString(pb)
    if rm.mapHead.sizeX == 0 or rm.mapHead.sizeY == 0:
        raise MapDecodeError("map header is empty")
    # Some firmwares send an "unpainted" map (values 0/127/128 + room chains); the vendor app
    # colours rooms itself. Reproduce that.
    data = rm.mapData.mapData
    if set(data) <= {0, 127, 128} and len(rm.roomChain) > 0 and rm.mapType == 0:
        b = beautify.BeautifyMap(rm.mapHead)
        b.setMap(rm.mapData)
        b.transform()
        b.roomColorByChain(rm.roomChain)
        b.fillInternalObstacles()
        b.normalizeMap()
        rm.mapData.mapData = bytes(b.getMap())
    return rm


@dataclass
class MapModel:
    map_id: int
    map_name: str | None
    width: int
    height: int
    min_x: float
    min_y: float
    max_x: float
    max_y: float
    resolution: float
    grid: bytes  # width*height, row 0 = lowest y
    rooms: list[dict[str, Any]] = field(default_factory=list)
    robot: dict[str, float] | None = None
    charger: dict[str, float] | None = None
    path: list[list[float]] = field(default_factory=list)
    virtual_walls: list[list[list[float]]] = field(default_factory=list)
    no_go_zones: list[list[list[float]]] = field(default_factory=list)
    no_mop_zones: list[list[list[float]]] = field(default_factory=list)
    zones: list[list[list[float]]] = field(default_factory=list)
    goto_point: dict[str, float] | None = None
    unknown_pixels: list[int] = field(default_factory=list)
    maps: list[dict[str, Any]] = field(default_factory=list)
    map_type: int = 0
    upload_time: int | None = None

    # world <-> grid -------------------------------------------------------
    @property
    def sx(self) -> float:
        return self.width / (self.max_x - self.min_x)

    @property
    def sy(self) -> float:
        return self.height / (self.max_y - self.min_y)

    def world_to_grid(self, x: float, y: float) -> tuple[float, float]:
        """Grid coords (col,row) with row 0 = lowest y."""
        return (x - self.min_x) * self.sx, (y - self.min_y) * self.sy

    def world_to_screen(self, x: float, y: float) -> tuple[float, float]:
        c, r = self.world_to_grid(x, y)
        return c, self.height - r

    def room_at(self, x: float, y: float) -> int | None:
        c, r = self.world_to_grid(x, y)
        ci, ri = int(c), int(r)
        if not (0 <= ci < self.width and 0 <= ri < self.height):
            return None
        v = self.grid[ri * self.width + ci]
        if ROOM_MIN <= v <= ROOM_MAX:
            return v
        if SELECTED_MIN <= v <= SELECTED_MAX:
            return v - SELECTED_MIN + ROOM_MIN
        return None

    def to_json(self) -> dict[str, Any]:
        return {
            "map_id": self.map_id,
            "map_name": self.map_name,
            "map_type": self.map_type,
            "upload_time": self.upload_time,
            "maps": self.maps,
            "size": {"width": self.width, "height": self.height},
            "bounds": {"min_x": self.min_x, "min_y": self.min_y, "max_x": self.max_x, "max_y": self.max_y},
            "resolution": self.resolution,
            "grid_encoding": "zlib+base64, uint8, row-major, row 0 = min_y",
            "grid": base64.b64encode(zlib.compress(self.grid)).decode(),
            "rooms": self.rooms,
            "robot": self.robot,
            "charger": self.charger,
            "path": self.path,
            "virtual_walls": self.virtual_walls,
            "no_go_zones": self.no_go_zones,
            "no_mop_zones": self.no_mop_zones,
            "zones": self.zones,
            "goto_point": self.goto_point,
            "unknown_pixels": self.unknown_pixels,
        }


def _pose(x: float, y: float, phi: float) -> dict[str, float] | None:
    if x == POSITION_UNKNOWN and y == POSITION_UNKNOWN:
        return None
    return {"x": x, "y": y, "angle": phi * 180 / math.pi}


def build_model(rm: RobotMap_pb2.RobotMap) -> MapModel:
    h = rm.mapHead
    grid = bytes(rm.mapData.mapData)
    w, ht = h.sizeX, h.sizeY
    if len(grid) < w * ht:
        raise MapDecodeError(f"grid has {len(grid)} bytes, expected {w * ht}")

    # rooms from pixels
    stats: dict[int, dict[str, Any]] = {}
    unknown: set[int] = set()
    for idx, v in enumerate(grid[: w * ht]):
        if v in (PIXEL_OUTSIDE, PIXEL_SCAN, PIXEL_NEW_AREA, PIXEL_WALL):
            continue
        if ROOM_MIN <= v <= SELECTED_MAX:
            cleaned = v >= SELECTED_MIN
            rid = v - SELECTED_MIN + ROOM_MIN if cleaned else v
            col, row = idx % w, idx // w
            s = stats.setdefault(rid, {"min_c": col, "max_c": col, "min_r": row, "max_r": row, "cells": 0, "cleaned": 0})
            s["min_c"] = min(s["min_c"], col)
            s["max_c"] = max(s["max_c"], col)
            s["min_r"] = min(s["min_r"], row)
            s["max_r"] = max(s["max_r"], row)
            s["cells"] += 1
            s["cleaned"] += cleaned
        else:
            unknown.add(v)

    names = {r.roomId: r for r in rm.roomDataInfo}
    rx = (h.maxX - h.minX) / w
    ry = (h.maxY - h.minY) / ht
    rooms: list[dict[str, Any]] = []
    for rid in sorted(set(stats) | set(names)):
        s = stats.get(rid)
        info = names.get(rid)
        room: dict[str, Any] = {"id": rid, "name": info.roomName.strip() if info else None,
                                "cells": s["cells"] if s else 0}
        if s:
            room["bbox"] = {
                "min_x": h.minX + s["min_c"] * rx, "min_y": h.minY + s["min_r"] * ry,
                "max_x": h.minX + (s["max_c"] + 1) * rx, "max_y": h.minY + (s["max_r"] + 1) * ry,
            }
            room["area_m2"] = round(s["cells"] * rx * ry, 2)
            room["cleaned_ratio"] = round(s["cleaned"] / s["cells"], 3)
        if info and info.HasField("roomNamePost"):
            room["label"] = {"x": info.roomNamePost.x, "y": info.roomNamePost.y}
        if info:
            room["room_type_id"] = info.roomTypeId
            room["color_id"] = info.colorId
            if info.HasField("cleanPerfer"):
                cp = info.cleanPerfer
                room["preference"] = {"clean_mode": cp.cleanMode, "water_level": cp.waterLevel,
                                      "wind_power": cp.windPower, "twice_clean": cp.twiceClean}
        rooms.append(room)

    def pts(area: Any) -> list[list[float]]:
        return [[p.x, p.y] for p in area.points]

    walls, no_go, no_mop = [], [], []
    for vw in rm.virtualWalls:
        if vw.type == WALL_TYPE_VIRTUAL and len(vw.points) >= 3:
            walls.append([[vw.points[0].x, vw.points[0].y], [vw.points[2].x, vw.points[2].y]])
        elif vw.type == WALL_TYPE_NO_GO:
            no_go.append(pts(vw))
        elif vw.type == WALL_TYPE_NO_MOP:
            no_mop.append(pts(vw))

    goto = None
    for np_ in rm.navigationPoints:
        if np_.status == 0 and np_.pointType == 1 and np_.x != POSITION_UNKNOWN and np_.y != POSITION_UNKNOWN:
            goto = {"x": np_.x, "y": np_.y, "angle": np_.phi * 180 / math.pi}
            break

    map_name = None
    for mi in rm.mapInfo:
        if mi.mapHeadId == h.mapHeadId:
            map_name = mi.mapName

    return MapModel(
        map_id=h.mapHeadId, map_name=map_name, width=w, height=ht,
        min_x=h.minX, min_y=h.minY, max_x=h.maxX, max_y=h.maxY, resolution=h.resolution,
        grid=grid[: w * ht], rooms=rooms,
        robot=_pose(rm.currentPose.x, rm.currentPose.y, rm.currentPose.phi) if rm.HasField("currentPose") else None,
        charger=_pose(rm.chargeStation.x, rm.chargeStation.y, rm.chargeStation.phi) if rm.HasField("chargeStation") else None,
        path=[[p.x, p.y] for p in rm.historyPose.points],
        virtual_walls=walls, no_go_zones=no_go, no_mop_zones=no_mop,
        zones=[pts(a) for a in rm.areasInfo], goto_point=goto,
        unknown_pixels=sorted(unknown),
        maps=[{"id": m.mapHeadId, "name": m.mapName} for m in rm.mapInfo],
        map_type=rm.mapType,
        upload_time=rm.mapExtInfo.mapUploadDate if rm.HasField("mapExtInfo") else None,
    )


def decode(raw: bytes, k: MapKeyInputs) -> MapModel:
    return build_model(parse_robot_map(decrypt_map(raw, k)))


# ---- diagnostic rendering ----------------------------------------------------
_ROOM_COLORS = [
    (125, 167, 217), (148, 201, 160), (240, 196, 120), (221, 145, 145), (178, 154, 214),
    (120, 200, 200), (230, 170, 200), (190, 190, 120), (160, 180, 230), (200, 160, 130),
]


def render_png(m: MapModel, scale: int = 4) -> bytes:
    """Render the real grid plus overlays, for visual comparison with the Mi Home app."""
    import io

    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (m.width, m.height), (246, 246, 248))
    px = img.load()
    for idx, v in enumerate(m.grid):
        col, row = idx % m.width, idx // m.width
        y = m.height - 1 - row
        if v == PIXEL_WALL:
            px[col, y] = (70, 70, 80)
        elif v in (PIXEL_SCAN, PIXEL_NEW_AREA):
            px[col, y] = (205, 210, 220)
        elif ROOM_MIN <= v <= ROOM_MAX:
            px[col, y] = _ROOM_COLORS[v % len(_ROOM_COLORS)]
        elif SELECTED_MIN <= v <= SELECTED_MAX:
            c = _ROOM_COLORS[(v - 50) % len(_ROOM_COLORS)]
            px[col, y] = tuple(int(ch * 0.8) for ch in c)
        elif v != PIXEL_OUTSIDE:
            px[col, y] = (255, 0, 255)
    img = img.resize((m.width * scale, m.height * scale), Image.NEAREST)
    d = ImageDraw.Draw(img)

    def s(x: float, y: float) -> tuple[float, float]:
        c, r = m.world_to_screen(x, y)
        return c * scale, r * scale

    if len(m.path) > 1:
        d.line([s(x, y) for x, y in m.path], fill=(255, 255, 255), width=max(1, scale // 2))
    for a, b in m.virtual_walls:
        d.line([s(*a), s(*b)], fill=(230, 40, 40), width=scale)
    for poly in m.no_go_zones:
        d.polygon([s(x, y) for x, y in poly], outline=(230, 40, 40))
    for poly in m.no_mop_zones:
        d.polygon([s(x, y) for x, y in poly], outline=(40, 120, 230))
    font: Any = None
    for name in ("arial.ttf", "DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(name, 4 * scale)
            break
        except OSError:
            continue
    for room in m.rooms:
        if "label" in room and room.get("name"):
            d.text(s(room["label"]["x"], room["label"]["y"]), f'{room["name"]} ({room["id"]})',
                   fill=(20, 20, 20), font=font, anchor="mm" if font else None)
    if m.charger:
        cx, cy = s(m.charger["x"], m.charger["y"])
        d.rectangle([cx - 2 * scale, cy - 2 * scale, cx + 2 * scale, cy + 2 * scale], fill=(40, 170, 80))
    if m.robot:
        rx, ry = s(m.robot["x"], m.robot["y"])
        r = 3 * scale
        d.ellipse([rx - r, ry - r, rx + r, ry + r], fill=(20, 110, 230), outline=(255, 255, 255))
        a = math.radians(m.robot["angle"])
        d.line([rx, ry, rx + math.cos(a) * r * 1.8, ry - math.sin(a) * r * 1.8], fill=(255, 255, 255), width=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
