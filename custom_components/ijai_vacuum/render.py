"""Static PNG of the map for the image entity (any dashboard card can show it)."""

from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .lib.map.ijai_map import MapModel

ROOM_MIN, ROOM_MAX, SEL_MIN, SEL_MAX = 10, 59, 60, 109
PIXEL_SCAN, PIXEL_NEW, PIXEL_WALL = 1, 2, 255

ROOM_COLORS = [
    (156, 195, 230), (168, 213, 181), (242, 205, 143), (233, 169, 164), (196, 178, 227),
    (147, 210, 207), (239, 185, 212), (207, 213, 154), (181, 196, 238), (220, 183, 155),
]
WALL = (60, 64, 72)
SCAN = (217, 216, 210)
ACCENT = (16, 150, 128)
DANGER = (220, 60, 60)
MOP = (59, 130, 246)
PAD = 8
SCALE = 3

# bundled: DejaVu Sans, Latin + Cyrillic subset (license in fonts/LICENSE_DEJAVU)
_FONT_PATHS = (str(Path(__file__).parent / "fonts" / "DejaVuSans.ttf"), "DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf")


def _font(size: int) -> ImageFont.FreeTypeFont | None:
    for name in _FONT_PATHS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return None


def render_map(m: MapModel) -> bytes:
    w, h = m.width, m.height
    grid = m.grid
    # occupied bounding box
    c0, c1, r0, r1 = w, -1, h, -1
    for idx, v in enumerate(grid):
        if v:
            c, r = idx % w, idx // w
            c0, c1, r0, r1 = min(c0, c), max(c1, c), min(r0, r), max(r1, r)
    if c1 < 0:
        c0, c1, r0, r1 = 0, w - 1, 0, h - 1
    c0, r0 = max(0, c0 - PAD), max(0, r0 - PAD)
    c1, r1 = min(w - 1, c1 + PAD), min(h - 1, r1 + PAD)
    cw, ch = c1 - c0 + 1, r1 - r0 + 1

    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    px = img.load()
    for row in range(r0, r1 + 1):
        y = r1 - row
        base = row * w
        for col in range(c0, c1 + 1):
            v = grid[base + col]
            if not v:
                continue
            if v == PIXEL_WALL:
                color = WALL
            elif v in (PIXEL_SCAN, PIXEL_NEW):
                color = SCAN
            elif ROOM_MIN <= v <= ROOM_MAX:
                color = ROOM_COLORS[v % len(ROOM_COLORS)]
            elif SEL_MIN <= v <= SEL_MAX:
                color = ROOM_COLORS[(v - SEL_MIN + ROOM_MIN) % len(ROOM_COLORS)]
            else:
                color = SCAN
            px[col - c0, y] = (*color, 255)
    img = img.resize((cw * SCALE, ch * SCALE), Image.NEAREST)
    d = ImageDraw.Draw(img, "RGBA")

    def s(x: float, y: float) -> tuple[float, float]:
        gc, gr = m.world_to_grid(x, y)
        return (gc - c0) * SCALE, (r1 + 1 - gr) * SCALE

    cpm = m.sx  # cells per metre
    if len(m.path) > 1:
        pts = [s(x, y) for x, y in m.path]
        d.line(pts, fill=(255, 255, 255, 110), width=max(1, int(0.25 * cpm * SCALE)), joint="curve")
        d.line(pts, fill=(*ACCENT, 230), width=2)
    for poly in m.no_go_zones:
        d.polygon([s(x, y) for x, y in poly], fill=(*DANGER, 40), outline=DANGER)
    for poly in m.no_mop_zones:
        d.polygon([s(x, y) for x, y in poly], fill=(*MOP, 35), outline=MOP)
    for a, b in m.virtual_walls:
        d.line([s(*a), s(*b)], fill=DANGER, width=SCALE + 1)

    font = _font(5 * SCALE)
    if font:
        for room in m.rooms:
            label = room.get("label")
            if not (room.get("cells") and room.get("name") and label):
                continue
            x, y = s(label["x"], label["y"])
            box = d.textbbox((x, y), room["name"], font=font, anchor="mm")
            d.rounded_rectangle((box[0] - 6, box[1] - 4, box[2] + 6, box[3] + 4), radius=10, fill=(255, 255, 255, 220))
            d.text((x, y), room["name"], font=font, anchor="mm", fill=(30, 32, 36))

    if m.charger:
        x, y = s(m.charger["x"], m.charger["y"])
        r = 3.2 * SCALE
        d.rounded_rectangle((x - r, y - r, x + r, y + r), radius=SCALE * 1.2, fill=(255, 255, 255), outline=(200, 200, 200))
        d.polygon([(x + 0.4 * r, y - 0.7 * r), (x - 0.4 * r, y + 0.1 * r), (x, y + 0.1 * r),
                   (x - 0.3 * r, y + 0.7 * r), (x + 0.45 * r, y - 0.15 * r), (x + 0.05 * r, y - 0.15 * r)], fill=ACCENT)
    if m.robot:
        x, y = s(m.robot["x"], m.robot["y"])
        r = 0.17 * cpm * SCALE
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255), outline=ACCENT, width=max(2, SCALE))
        a = math.radians(m.robot["angle"])
        tip = (x + math.cos(a) * r * 0.95, y - math.sin(a) * r * 0.95)
        left = (x + math.cos(a + 0.6) * r * 0.5, y - math.sin(a + 0.6) * r * 0.5)
        right = (x + math.cos(a - 0.6) * r * 0.5, y - math.sin(a - 0.6) * r * 0.5)
        d.polygon([tip, left, right], fill=ACCENT)

    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
