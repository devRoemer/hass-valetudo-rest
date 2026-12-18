"""Render a ValetudoMap to PNG and embed the raw map as zTXt 'ValetudoMap' chunk.

The embedded chunk uses the same format as Valetudo's MQTT map camera, so
lovelace-valetudo-map-card and the extract_map_data service keep working.
"""

from __future__ import annotations

import io
import json
import math
import struct
import zlib
from typing import Any

from PIL import Image, ImageDraw, ImageFont

MAX_SIDE = 1000
MARGIN = 4  # grid pixels

FLOOR = (220, 220, 220, 255)
WALL = (60, 60, 60, 255)
SEGMENT_COLORS = [
    (25, 161, 161, 255),
    (122, 192, 55, 255),
    (223, 86, 24, 255),
    (247, 200, 0, 255),
    (110, 110, 220, 255),
    (200, 90, 170, 255),
]
PATH = (255, 255, 255, 230)
PREDICTED_PATH = (255, 255, 255, 120)
NO_GO = (255, 0, 0, 70)
NO_MOP = (200, 0, 255, 70)
ZONE = (0, 120, 255, 60)
VIRTUAL_WALL = (255, 0, 0, 255)
ROBOT = (255, 255, 255, 255)
ROBOT_OUTLINE = (0, 0, 0, 255)
CHARGER = (0, 200, 0, 255)


def _runs(layer: dict[str, Any]):
    cp = layer.get("compressedPixels")
    if cp:
        for i in range(0, len(cp) - 2, 3):
            yield cp[i], cp[i + 1], cp[i + 2]
    else:
        px = layer.get("pixels") or []
        for i in range(0, len(px) - 1, 2):
            yield px[i], px[i + 1], 1


def _bounds(layers: list[dict[str, Any]]) -> tuple[int, int, int, int] | None:
    min_x = min_y = math.inf
    max_x = max_y = -math.inf
    for layer in layers:
        dim = layer.get("dimensions") or {}
        if "x" in dim and "y" in dim:
            min_x, max_x = min(min_x, dim["x"]["min"]), max(max_x, dim["x"]["max"])
            min_y, max_y = min(min_y, dim["y"]["min"]), max(max_y, dim["y"]["max"])
        else:
            for x, y, n in _runs(layer):
                min_x, max_x = min(min_x, x), max(max_x, x + n - 1)
                min_y, max_y = min(min_y, y), max(max_y, y)
    if min_x is math.inf:
        return None
    return int(min_x), int(min_y), int(max_x), int(max_y)


def _segment_colors(layers: list[dict[str, Any]]) -> dict[int, tuple]:
    # simple greedy colouring: neighbours (touching bounding boxes) get different colours
    segs = [(i, l.get("dimensions") or {}) for i, l in enumerate(layers) if l.get("type") == "segment"]
    colors: dict[int, tuple] = {}
    for idx, dim in segs:
        used = set()
        for jdx, other in segs:
            if jdx in colors and _touch(dim, other):
                used.add(colors[jdx])
        colors[idx] = next((c for c in SEGMENT_COLORS if c not in used), SEGMENT_COLORS[idx % len(SEGMENT_COLORS)])
    return colors


def _touch(a: dict, b: dict) -> bool:
    try:
        return not (
            a["x"]["max"] + 1 < b["x"]["min"]
            or b["x"]["max"] + 1 < a["x"]["min"]
            or a["y"]["max"] + 1 < b["y"]["min"]
            or b["y"]["max"] + 1 < a["y"]["min"]
        )
    except (KeyError, TypeError):
        return False


def render_map_png(map_data: dict[str, Any] | None) -> bytes:
    if not map_data:
        return _embed(_empty_png(), None)

    pixel_size = map_data.get("pixelSize") or 5
    layers = map_data.get("layers") or []
    bounds = _bounds(layers)
    if bounds is None:
        return _embed(_empty_png(), map_data)
    min_x, min_y, max_x, max_y = bounds
    min_x -= MARGIN
    min_y -= MARGIN
    w = max_x - min_x + 1 + MARGIN
    h = max_y - min_y + 1 + MARGIN
    scale = max(1, min(8, MAX_SIDE // max(w, h)))

    # 1. raster layers at grid resolution
    grid = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid)
    colors = _segment_colors(layers)
    order = {"floor": 0, "segment": 1, "wall": 2}
    for idx, layer in sorted(enumerate(layers), key=lambda il: order.get(il[1].get("type"), 1)):
        ltype = layer.get("type")
        color = WALL if ltype == "wall" else colors.get(idx, FLOOR) if ltype == "segment" else FLOOR
        for x, y, n in _runs(layer):
            gdraw.line((x - min_x, y - min_y, x - min_x + n - 1, y - min_y), fill=color)

    img = grid.resize((w * scale, h * scale), Image.NEAREST)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    def pt(x: float, y: float) -> tuple[float, float]:
        return ((x / pixel_size - min_x) * scale, (y / pixel_size - min_y) * scale)

    def pts(flat: list[float]) -> list[tuple[float, float]]:
        return [pt(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)]

    robot = charger = None
    for ent in map_data.get("entities") or []:
        etype = ent.get("type")
        points = ent.get("points") or []
        cls = ent.get("__class")
        if cls == "PolygonMapEntity" and len(points) >= 6:
            fill = {"no_go_area": NO_GO, "no_mop_area": NO_MOP}.get(etype, ZONE)
            draw.polygon(pts(points), fill=fill, outline=fill[:3] + (200,))
        elif cls == "LineMapEntity" and len(points) >= 4:
            draw.line(pts(points), fill=VIRTUAL_WALL, width=max(2, scale // 2))
        elif cls == "PathMapEntity" and len(points) >= 4:
            draw.line(
                pts(points),
                fill=PATH if etype == "path" else PREDICTED_PATH,
                width=max(1, scale // 3),
                joint="curve",
            )
        elif cls == "PointMapEntity" and len(points) >= 2:
            if etype == "robot_position":
                robot = (pt(points[0], points[1]), (ent.get("metaData") or {}).get("angle", 0))
            elif etype == "charger_location":
                charger = pt(points[0], points[1])

    r = max(4, int(scale * 3.5))
    if charger:
        cx, cy = charger
        draw.rounded_rectangle((cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8), radius=r // 3, fill=CHARGER)
    if robot:
        (rx, ry), angle = robot
        draw.ellipse((rx - r, ry - r, rx + r, ry + r), fill=ROBOT, outline=ROBOT_OUTLINE, width=max(1, r // 4))
        a = math.radians((angle or 0) - 90)
        draw.line((rx, ry, rx + math.cos(a) * r, ry + math.sin(a) * r), fill=ROBOT_OUTLINE, width=max(1, r // 4))

    # segment labels
    try:
        font = ImageFont.load_default(size=max(10, scale * 4))
    except TypeError:  # very old Pillow
        font = ImageFont.load_default()
    for layer in layers:
        meta = layer.get("metaData") or {}
        dim = layer.get("dimensions") or {}
        if layer.get("type") != "segment" or "x" not in dim:
            continue
        label = meta.get("name") or f"#{meta.get('segmentId')}"
        cx = ((dim["x"]["mid"] if "mid" in dim["x"] else (dim["x"]["min"] + dim["x"]["max"]) / 2) - min_x) * scale
        cy = ((dim["y"]["mid"] if "mid" in dim["y"] else (dim["y"]["min"] + dim["y"]["max"]) / 2) - min_y) * scale
        try:
            draw.text((cx, cy), label, fill=(0, 0, 0, 255), font=font, anchor="mm",
                      stroke_width=2, stroke_fill=(255, 255, 255, 255))
        except (ValueError, TypeError):  # bitmap fallback font: no anchor/stroke support
            draw.text((cx, cy), label, fill=(0, 0, 0, 255), font=font)

    img = Image.alpha_composite(img, overlay)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False, compress_level=6)
    return _embed(buf.getvalue(), map_data)


def _empty_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def _embed(png: bytes, map_data: dict[str, Any] | None) -> bytes:
    """Insert zTXt 'ValetudoMap' (UTF-8 JSON, zlib) right before IEND, like Valetudo does."""
    if map_data is None:
        return png
    payload = b"ValetudoMap\x00\x00" + zlib.compress(
        json.dumps(map_data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    chunk = struct.pack(">I", len(payload)) + b"zTXt" + payload
    chunk += struct.pack(">I", zlib.crc32(b"zTXt" + payload) & 0xFFFFFFFF)
    iend = png.rfind(b"IEND") - 4
    return png[:iend] + chunk + png[iend:]
