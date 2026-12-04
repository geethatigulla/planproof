"""Deterministic raster renderer: scene graph -> PNG.

Rendering contract (the pixel witness relies on it):
  * walls are the ONLY pure-black pixels (all channels < 20)
  * walls are WALL_PX thick, centred on the wall line
  * door openings are white gaps in the wall; leaves/arcs are drawn in grey
  * windows are a thin blue line running along the wall centre
  * all annotations (labels, compass, scale bar, header) use non-black colours
"""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .geometry import ABBREV, OUTSIDE, Plan

PX_PER_M = 50
WALL_PX = 10
M_LEFT, M_TOP, M_RIGHT, M_BOTTOM = 70, 120, 70, 120

WHITE = (255, 255, 255)
WALL = (0, 0, 0)
INK = (30, 40, 110)         # labels
GREY = (150, 150, 150)      # door leaves and arcs
WINDOW = (90, 160, 230)
ANNOT = (70, 70, 70)        # compass, scale bar, header

_FONT_CACHE: dict[int, ImageFont.FreeTypeFont] = {}


def font(size: int):
    if size not in _FONT_CACHE:
        _FONT_CACHE[size] = ImageFont.load_default(size=size)
    return _FONT_CACHE[size]


def canvas_size(plan: Plan) -> tuple[int, int]:
    return (
        M_LEFT + round(plan.width * PX_PER_M) + M_RIGHT,
        M_TOP + round(plan.height * PX_PER_M) + M_BOTTOM,
    )


def px(v: float, axis: str) -> int:
    return round((M_LEFT if axis == "x" else M_TOP) + v * PX_PER_M)


def display_name(plan: Plan, rid: int) -> str:
    r = plan.rooms[rid]
    if not plan.knobs.abbrev:
        return r.name
    ab = ABBREV.get(r.kind, r.kind[:3].upper())
    suffix = r.name[len(r.kind):].strip()
    return f"{ab}{suffix}"


def _wall_rect(orient: str, line: float, s1: float, s2: float, extend: bool = True):
    h = WALL_PX // 2
    if orient == "v":
        x = px(line, "x")
        y1, y2 = px(s1, "y"), px(s2, "y")
        return (x - h, y1 - (h if extend else 0), x + h - 1, y2 + (h - 1 if extend else -1))
    y = px(line, "y")
    x1, x2 = px(s1, "x"), px(s2, "x")
    return (x1 - (h if extend else 0), y - h, x2 + (h - 1 if extend else -1), y + h - 1)


def _text_center(draw, cx, cy, lines, size):
    f = font(size)
    heights = []
    widths = []
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=f)
        widths.append(bb[2] - bb[0])
        heights.append(bb[3] - bb[1])
    gap = max(2, size // 4)
    total_h = sum(heights) + gap * (len(lines) - 1)
    return widths, heights, total_h, gap


def render(plan: Plan) -> tuple[Image.Image, dict]:
    """Return the clean image and render metadata."""
    W, H = canvas_size(plan)
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    # 1. walls
    for r in plan.rooms:
        for orient, line, s1, s2 in (
            ("h", r.y1, r.x1, r.x2), ("h", r.y2, r.x1, r.x2),
            ("v", r.x1, r.y1, r.y2), ("v", r.x2, r.y1, r.y2),
        ):
            d.rectangle(_wall_rect(orient, line, s1, s2), fill=WALL)

    # 2. door openings (white gaps through the full wall thickness)
    for door in plan.doors:
        d.rectangle(_wall_rect(door.orient, door.line, door.s1, door.s2, extend=False), fill=WHITE)

    # 3. windows: thin blue line along the wall centre
    for w in plan.windows:
        if w.orient == "v":
            x = px(w.line, "x")
            d.line([(x, px(w.s1, "y")), (x, px(w.s2, "y"))], fill=WINDOW, width=2)
        else:
            y = px(w.line, "y")
            d.line([(px(w.s1, "x"), y), (px(w.s2, "x"), y)], fill=WINDOW, width=2)

    # 4. door leaves and swing arcs, drawn strictly inside the room interior
    h = WALL_PX // 2
    for door in plan.doors:
        room = plan.rooms[door.swing_into]
        rad = round((door.s2 - door.s1) * PX_PER_M)
        if door.orient == "v":
            x = px(door.line, "x")
            sign = 1 if room.cx > door.line else -1
            fx = x + sign * (h + 2)
            hy = px(door.s1, "y")
            d.line([(fx, hy), (fx + sign * rad, hy)], fill=GREY, width=2)
            box = (fx - rad, hy - rad, fx + rad, hy + rad)
            start, end = (0, 90) if sign > 0 else (90, 180)
            d.arc(box, start, end, fill=GREY, width=1)
        else:
            y = px(door.line, "y")
            sign = 1 if room.cy > door.line else -1
            fy = y + sign * (h + 2)
            hx = px(door.s1, "x")
            d.line([(hx, fy), (hx, fy + sign * rad)], fill=GREY, width=2)
            box = (hx - rad, fy - rad, hx + rad, fy + rad)
            start, end = (0, 90) if sign > 0 else (270, 360)
            d.arc(box, start, end, fill=GREY, width=1)

    # 5. room labels
    label_boxes = {}
    for r in plan.rooms:
        lines = [display_name(plan, r.id)]
        if plan.knobs.show_dims:
            lines.append(f"{r.w:g} x {r.h:g} m")
        inner_w = r.w * PX_PER_M - WALL_PX - 10
        inner_h = r.h * PX_PER_M - WALL_PX - 10
        size = 18
        while size >= 10:
            widths, heights, total_h, gap = _text_center(d, 0, 0, lines, size)
            if max(widths) <= inner_w and total_h <= inner_h:
                break
            size -= 1
        else:
            from .geometry import Reject
            raise Reject("label_overflow")
        cx, cy = px(r.cx, "x"), px(r.cy, "y")
        y = cy - total_h / 2
        f = font(size)
        for ln, wdt, hgt in zip(lines, widths, heights):
            bb = d.textbbox((0, 0), ln, font=f)
            d.text((cx - wdt / 2 - bb[0], y - bb[1]), ln, font=f, fill=INK)
            y += hgt + gap
        label_boxes[r.id] = size

    # 6. header: title + stated total
    d.text((M_LEFT, 22), f"FLOOR PLAN  {plan.plan_id.upper()}", font=font(20), fill=ANNOT)
    d.text((M_LEFT, 54), f"Sum of room areas (centre-line): {plan.stated_total:.1f} sq m",
           font=font(16), fill=ANNOT)
    d.text((M_LEFT, 78), "All dimensions in metres, measured to wall centre-lines.",
           font=font(13), fill=ANNOT)

    # 7. compass (north arrow rotated clockwise by compass_rot)
    ccx, ccy, cr = W - M_RIGHT - 30, 60, 34
    d.ellipse((ccx - cr, ccy - cr, ccx + cr, ccy + cr), outline=ANNOT, width=2)
    ang = math.radians(plan.knobs.compass_rot)
    ux, uy = math.sin(ang), -math.cos(ang)          # unit vector toward north
    vx, vy = -uy, ux                                  # perpendicular
    tip = (ccx + ux * (cr - 6), ccy + uy * (cr - 6))
    tail = (ccx - ux * (cr - 10), ccy - uy * (cr - 10))
    left = (ccx + vx * 8, ccy + vy * 8)
    right = (ccx - vx * 8, ccy - vy * 8)
    d.polygon([tip, left, tail, right], outline=ANNOT, fill=(200, 200, 200))
    d.polygon([tip, left, (ccx, ccy), right], fill=ANNOT)
    nx_, ny_ = ccx + ux * (cr + 12), ccy + uy * (cr + 12)
    nb = d.textbbox((0, 0), "N", font=font(16))
    d.text((nx_ - (nb[2] - nb[0]) / 2 - nb[0], ny_ - (nb[3] - nb[1]) / 2 - nb[1]), "N",
           font=font(16), fill=ANNOT)

    # 8. scale bar (4 m, alternating 1 m blocks), well below the plan
    sx, sy = M_LEFT, H - 55
    for i in range(4):
        fill = ANNOT if i % 2 == 0 else WHITE
        d.rectangle((sx + i * PX_PER_M, sy, sx + (i + 1) * PX_PER_M - 1, sy + 8), fill=fill, outline=ANNOT)
    for i in range(5):
        lbl = f"{i}"
        bb = d.textbbox((0, 0), lbl, font=font(13))
        d.text((sx + i * PX_PER_M - (bb[2] - bb[0]) / 2, sy + 12), lbl, font=font(13), fill=ANNOT)
    d.text((sx + 4 * PX_PER_M + 12, sy - 3), "metres", font=font(13), fill=ANNOT)

    # 9. legend for abbreviations
    if plan.knobs.abbrev:
        kinds = sorted({r.kind for r in plan.rooms})
        txt = "  ".join(f"{ABBREV.get(k, k[:3].upper())}={k}" for k in kinds)
        d.text((M_LEFT + 4 * PX_PER_M + 90, sy - 2), txt, font=font(12), fill=ANNOT)

    meta = {
        "px_per_m": PX_PER_M,
        "wall_px": WALL_PX,
        "origin": [M_LEFT, M_TOP],
        "size": [W, H],
        "seeds": {r.id: [px(r.cx, "x"), px(r.cy, "y")] for r in plan.rooms},
        "label_font": label_boxes,
    }
    return img, meta


def degrade(img: Image.Image, level: int, rng: random.Random) -> Image.Image:
    """Semantics-preserving degradation of the copy shown to models."""
    if level <= 0:
        return img
    angle = {1: 0.0, 2: 2.0, 3: 4.0}[level] * rng.choice([-1, 1])
    blur = {1: 0.6, 2: 1.0, 3: 1.4}[level]
    noise = {1: 0, 2: 6, 3: 10}[level]
    quality = {1: 80, 2: 60, 3: 45}[level]
    out = img
    if angle:
        out = out.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=WHITE)
    out = out.filter(ImageFilter.GaussianBlur(blur))
    if noise:
        arr = np.asarray(out).astype(np.int16)
        nrng = np.random.default_rng(rng.randrange(2**32))
        arr = arr + nrng.normal(0, noise, arr.shape).astype(np.int16)
        out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    import io

    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    return Image.open(buf).convert("RGB")
