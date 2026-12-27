# -*- coding: utf-8 -*-
"""Generate ExifFold icon concepts programmatically (1024 px PNG masters).

Designs:
  1a  folder + circuit-free clock, white folder on blue tile
  1b  blue folder with white clock badge on a light tile
  2a  aperture-blade folder, white/pale-blue blades on blue tile
  2b  aperture-blade folder, cyan/white blades on navy tile

Everything is drawn at 3x and downsampled with premultiplied alpha so the
shapes stay crisp at small sizes. Preview sheets are written next to the
masters to judge legibility at 16-64 px.

Run:  python assets/icons/generate_concepts.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

SIZE = 1024
SS = 3
W = SIZE * SS
HERE = Path(__file__).resolve().parent
OUT = HERE / "concepts"
OUT.mkdir(parents=True, exist_ok=True)

FONT_REGULAR = r"C:\Windows\Fonts\segoeui.ttf"
FONT_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"

# Shared palette (matches the app UI)
BLUE = "#2563eb"
BLUE_LIGHT = "#3b82f6"
BLUE_DEEP = "#1d4ed8"
NAVY = "#0f172a"
NAVY_DEEP = "#172554"
NAVY_BODY = "#1e3a8a"
AMBER = "#f59e0b"
CYAN = "#22d3ee"
WHITE = "#ffffff"


# --------------------------------------------------------------------------- helpers
def P(v: float) -> int:
    return int(round(v * SS))


def hx(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    c = color.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)


def rgb(color: str) -> tuple[int, int, int]:
    return hx(color)[:3]


def new_layer() -> Image.Image:
    return Image.new("RGBA", (W, W), (0, 0, 0, 0))


def new_mask() -> Image.Image:
    return Image.new("L", (W, W), 0)


def rounded_mask(box, radius) -> Image.Image:
    m = new_mask()
    ImageDraw.Draw(m).rounded_rectangle(
        [P(box[0]), P(box[1]), P(box[2]), P(box[3])], radius=P(radius), fill=255
    )
    return m


def ellipse_mask(cx, cy, rx, ry=None) -> Image.Image:
    ry = rx if ry is None else ry
    m = new_mask()
    ImageDraw.Draw(m).ellipse([P(cx - rx), P(cy - ry), P(cx + rx), P(cy + ry)], fill=255)
    return m


def poly_mask(points) -> Image.Image:
    m = new_mask()
    ImageDraw.Draw(m).polygon([(P(x), P(y)) for x, y in points], fill=255)
    return m


def paste_color(img: Image.Image, mask: Image.Image, color: str, alpha: float = 1.0) -> None:
    m = mask if alpha >= 1 else mask.point(lambda v: int(v * alpha))
    layer = Image.new("RGBA", (W, W), hx(color, 255))
    layer.putalpha(m)
    img.alpha_composite(layer)


def paste_gradient(
    img: Image.Image,
    mask: Image.Image,
    top: str,
    bottom: str,
    alpha: float = 1.0,
    horizontal: bool = False,
) -> None:
    grad = Image.linear_gradient("L")
    if horizontal:
        grad = grad.transpose(Image.Transpose.ROTATE_90)
    grad = ImageOps.colorize(grad.resize((W, W), Image.Resampling.BILINEAR), top, bottom)
    m = mask if alpha >= 1 else mask.point(lambda v: int(v * alpha))
    layer = grad.convert("RGBA")
    layer.putalpha(m)
    img.alpha_composite(layer)


def radial_mask(center, radius) -> Image.Image:
    """Soft white-at-centre blob fading to zero around *radius* (1024-space)."""
    size = max(2, int(radius * SS * 1.4142))
    g = ImageOps.invert(Image.radial_gradient("L")).resize((size, size), Image.Resampling.BILINEAR)
    m = new_mask()
    m.paste(g, (P(center[0]) - size // 2, P(center[1]) - size // 2))
    return m


def mask_layer(layer: Image.Image, mask: Image.Image) -> Image.Image:
    out = layer.copy()
    out.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return out


def add_shadow(
    img: Image.Image,
    mask: Image.Image,
    *,
    offset=(0, 24),
    blur=22,
    color="#081a44",
    alpha=0.40,
) -> None:
    a = mask.point(lambda v: int(v * alpha))
    solid = Image.new("RGBA", (W, W), rgb(color) + (0,))
    solid.putalpha(a)
    shifted = new_layer()
    shifted.paste(solid, (P(offset[0]), P(offset[1])))
    blurred = shifted.filter(ImageFilter.GaussianBlur(P(blur)))
    img.alpha_composite(blurred)


def cast_shadow_clipped(
    img: Image.Image,
    caster_mask: Image.Image,
    clip_mask: Image.Image,
    *,
    offset=(0, 12),
    blur=10,
    color="#0b1f4b",
    alpha=0.32,
) -> None:
    a = caster_mask.point(lambda v: int(v * alpha))
    solid = Image.new("RGBA", (W, W), rgb(color) + (0,))
    solid.putalpha(a)
    shifted = new_layer()
    shifted.paste(solid, (P(offset[0]), P(offset[1])))
    blurred = shifted.filter(ImageFilter.GaussianBlur(P(blur)))
    img.alpha_composite(mask_layer(blurred, clip_mask))


def make_tile(
    top: str,
    bottom: str,
    *,
    glow_color: str = WHITE,
    glow_alpha: float = 0.18,
    glow_center=(300, 230),
    glow_radius=820,
    radius=228,
    border_color: str | None = None,
    border_alpha: float = 0.16,
    border_width: float = 7,
):
    img = new_layer()
    tile_mask = rounded_mask((0, 0, SIZE, SIZE), radius)
    paste_gradient(img, tile_mask, top, bottom)
    if glow_alpha > 0:
        gm = ImageChops.multiply(radial_mask(glow_center, glow_radius), tile_mask)
        paste_color(img, gm, glow_color, glow_alpha)
    if border_color:
        layer = new_layer()
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle(
            [P(3.5), P(3.5), P(SIZE - 3.5), P(SIZE - 3.5)],
            radius=P(radius - 3.5),
            outline=hx(border_color, int(255 * border_alpha)),
            width=P(border_width),
        )
        img.alpha_composite(mask_layer(layer, tile_mask))
    return img, tile_mask


def thick_line(draw: ImageDraw.ImageDraw, x1, y1, x2, y2, width, fill) -> None:
    """Line with round caps; coords/width in 1024-space."""
    draw.line([(P(x1), P(y1)), (P(x2), P(y2))], fill=fill, width=max(1, P(width)))
    r = P(width) / 2
    for x, y in ((x1, y1), (x2, y2)):
        draw.ellipse([P(x) - r, P(y) - r, P(x) + r, P(y) + r], fill=fill)


def polar(cx, cy, radius, angle_deg):
    a = math.radians(angle_deg)
    return cx + math.cos(a) * radius, cy + math.sin(a) * radius


def clock_angles(hour: int, minute: int, second: int) -> tuple[float, float, float]:
    """Return (hour, minute, second) hand angles in degrees clockwise from 12."""
    hour_angle = ((hour % 12) + minute / 60.0 + second / 3600.0) * 30.0
    minute_angle = (minute + second / 60.0) * 6.0
    second_angle = second * 6.0
    return hour_angle, minute_angle, second_angle


# --------------------------------------------------------------------------- clock
def draw_clock(
    img: Image.Image,
    cx: float,
    cy: float,
    *,
    outer_r: float,
    rim: float = 0.0,
    ring_w: float = 26,
    ring_color: str = BLUE,
    hand_color: str = "#1e3a8a",
    minor_color: str = "#60a5fa",
    accent: str = AMBER,
    face: tuple[str, str] | None = None,
    face_r: float | None = None,
    hour_angle: float = 300.0,
    minute_angle: float = 60.0,
    second_angle: float = 240.0,
    hour_len: float = 70,
    minute_len: float = 98,
    second_len: float = 112,
    hour_w: float = 23,
    minute_w: float = 17,
    second_w: float = 8,
    hub_r: float = 17,
    tick_inset: float = 9,
    major_len: float = 30,
    minor_len: float = 14,
    major_w: float = 11,
    minor_w: float = 5,
) -> None:
    if face is not None:
        r_face = outer_r if face_r is None else face_r
        paste_gradient(img, ellipse_mask(cx, cy, r_face), face[0], face[1])

    ring_outer = outer_r - rim
    inner_r = ring_outer - ring_w

    # ring
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    d.ellipse(
        [P(cx - ring_outer), P(cy - ring_outer), P(cx + ring_outer), P(cy + ring_outer)],
        outline=hx(ring_color),
        width=P(ring_w),
    )
    img.alpha_composite(layer)

    # hour ticks
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    for h in range(12):
        ang = h * 30.0
        major = h % 3 == 0
        r_out = inner_r - tick_inset
        r_in = r_out - (major_len if major else minor_len)
        x1, y1 = polar(cx, cy, r_out, ang - 90)
        x2, y2 = polar(cx, cy, r_in, ang - 90)
        thick_line(
            d,
            x1,
            y1,
            x2,
            y2,
            major_w if major else minor_w,
            hx(hand_color if major else minor_color),
        )
    img.alpha_composite(layer)

    # second hand (amber, with a short tail)
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    sx, sy = polar(cx, cy, second_len, second_angle - 90)
    tx, ty = polar(cx, cy, -second_len * 0.24, second_angle - 90)
    thick_line(d, tx, ty, sx, sy, second_w, hx(accent))
    img.alpha_composite(layer)

    # hour + minute hands
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    hx1, hy1 = polar(cx, cy, hour_len, hour_angle - 90)
    thick_line(d, cx, cy, hx1, hy1, hour_w, hx(hand_color))
    mx1, my1 = polar(cx, cy, minute_len, minute_angle - 90)
    thick_line(d, cx, cy, mx1, my1, minute_w, hx(hand_color))
    # hub
    d.ellipse(
        [P(cx - hub_r), P(cy - hub_r), P(cx + hub_r), P(cy + hub_r)],
        fill=hx(hand_color),
    )
    d.ellipse(
        [P(cx - hub_r * 0.46), P(cy - hub_r * 0.46), P(cx + hub_r * 0.46), P(cy + hub_r * 0.46)],
        fill=hx(accent),
    )
    img.alpha_composite(layer)


# --------------------------------------------------------------------------- folders
def folder_back_mask(x0, x1, tab_x1, tab_top, back_top, bottom, radius, tab_radius) -> Image.Image:
    m = new_mask()
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([P(x0), P(back_top), P(x1), P(bottom)], radius=P(radius), fill=255)
    d.rounded_rectangle([P(x0), P(tab_top), P(tab_x1), P(back_top + 140)], radius=P(tab_radius), fill=255)
    return m


def draw_standard_folder(
    img: Image.Image,
    *,
    x0,
    x1,
    tab_x1,
    tab_top,
    back_top,
    front_top,
    bottom,
    radius=60,
    tab_radius=48,
    back_top_color="#eaf2ff",
    back_bottom_color="#cfe0ff",
    front_top_color="#ffffff",
    front_bottom_color="#f4f8ff",
    shadow_offset=(0, 26),
    shadow_blur=26,
    shadow_alpha=0.40,
) -> None:
    back_mask = folder_back_mask(x0, x1, tab_x1, tab_top, back_top, bottom, radius, tab_radius)
    front_mask = rounded_mask((x0, front_top, x1, bottom), radius)
    full = ImageChops.lighter(back_mask, front_mask)
    add_shadow(img, full, offset=shadow_offset, blur=shadow_blur, color="#081a44", alpha=shadow_alpha)
    paste_gradient(img, back_mask, back_top_color, back_bottom_color)
    clip = ImageChops.multiply(back_mask, ImageChops.invert(front_mask))
    cast_shadow_clipped(img, front_mask, clip, offset=(0, 12), blur=11, alpha=0.30)
    paste_gradient(img, front_mask, front_top_color, front_bottom_color)


# --------------------------------------------------------------------------- pinwheel aperture folder
def blade_polygons(cx, cy, outer_r, hex_r, *, delta_deg=26.0, start_deg=0.0, n=6, arc_steps=14):
    blades = []
    step = 360.0 / n
    for k in range(n):
        a0 = start_deg + k * step
        a1 = a0 + step
        h0 = polar(cx, cy, hex_r, a0)
        h1 = polar(cx, cy, hex_r, a1)
        q0 = polar(cx, cy, outer_r, a0 + delta_deg)
        q1 = polar(cx, cy, outer_r, a1 + delta_deg)
        pts = [h0, q0]
        for i in range(1, arc_steps):
            t = i / arc_steps
            pts.append(polar(cx, cy, outer_r, a0 + delta_deg + step * t))
        pts += [q1, h1]
        blades.append(pts)
    hexagon = [polar(cx, cy, hex_r, start_deg + k * step) for k in range(n)]
    seams = [
        (polar(cx, cy, hex_r, start_deg + k * step), polar(cx, cy, outer_r, start_deg + k * step + delta_deg))
        for k in range(n)
    ]
    return blades, hexagon, seams


def draw_aperture_folder(
    img: Image.Image,
    *,
    x0,
    x1,
    tab_x1,
    tab_top,
    body_top,
    bottom,
    radius=62,
    tab_radius=46,
    center=(512, 566),
    hex_r=112,
    outer_r=660,
    delta_deg=26.0,
    start_deg=0.0,
    blade_colors: list[str],
    seam_color: str,
    seam_alpha: float = 0.55,
    seam_width: float = 8.0,
    hole_colors=("#1e3a8a", "#172554"),
    rim_color: str | None = None,
    rim_alpha: float = 0.5,
    rim_width: float = 6,
    tab_colors=("#ffffff", "#eaf2ff"),
    shadow_alpha: float = 0.42,
) -> None:
    body = rounded_mask((x0, body_top, x1, bottom), radius)
    tab_full = rounded_mask((x0, tab_top, tab_x1, body_top + 120), tab_radius)
    tab_above = ImageChops.subtract(tab_full, body)
    silhouette = ImageChops.lighter(body, tab_above)

    add_shadow(img, silhouette, offset=(0, 28), blur=28, color="#071233", alpha=shadow_alpha)

    cx, cy = center
    blades, hexagon, seams = blade_polygons(
        cx, cy, outer_r, hex_r, delta_deg=delta_deg, start_deg=start_deg
    )

    # blades
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    for k, pts in enumerate(blades):
        color = blade_colors[k % len(blade_colors)]
        d.polygon([(P(px), P(py)) for px, py in pts], fill=hx(color))
    img.alpha_composite(mask_layer(layer, body))

    # seams between blades
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    for (a, b) in seams:
        thick_line(d, a[0], a[1], b[0], b[1], seam_width, hx(seam_color, int(255 * seam_alpha)))
    img.alpha_composite(mask_layer(layer, body))

    # central hexagonal opening
    hex_mask = poly_mask(hexagon)
    paste_gradient(img, hex_mask, hole_colors[0], hole_colors[1])

    if rim_color:
        layer = new_layer()
        d = ImageDraw.Draw(layer)
        pts = [(P(px), P(py)) for px, py in hexagon]
        d.line(pts + [pts[0]], fill=hx(rim_color, int(255 * rim_alpha)), width=P(rim_width), joint="curve")
        img.alpha_composite(layer)

    # folder tab on top (only the part above the body silhouette)
    paste_gradient(img, tab_above, tab_colors[0], tab_colors[1])

    # subtle inner highlight along the top edge of the tab / body
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(
        [P(x0 + 26), P(tab_top + 18), P(tab_x1 - 22), P(tab_top + 34)],
        radius=P(8),
        fill=hx("#ffffff", 60),
    )
    img.alpha_composite(mask_layer(layer, tab_above))


# --------------------------------------------------------------------------- concepts
def icon_1a(hour: int = 21, minute: int = 37, second: int = 13) -> Image.Image:
    hour_angle, minute_angle, second_angle = clock_angles(hour, minute, second)
    img, _tile = make_tile(BLUE_LIGHT, BLUE_DEEP, glow_alpha=0.22, glow_center=(290, 235), glow_radius=820)

    x0, x1 = 156, 868
    tab_x1, tab_top = 456, 232
    back_top, front_top, bottom = 302, 388, 808

    back_mask = folder_back_mask(x0, x1, tab_x1, tab_top, back_top, bottom, 60, 48)
    front_mask = rounded_mask((x0, front_top, x1, bottom), 60)
    full = ImageChops.lighter(back_mask, front_mask)
    add_shadow(img, full, offset=(0, 28), blur=28, color="#081a44", alpha=0.44)

    # back panel: pale blue-white so the pure-white front separates from it
    paste_gradient(img, back_mask, "#eaf2ff", "#c5dbff")
    clip = ImageChops.multiply(back_mask, ImageChops.invert(front_mask))
    cast_shadow_clipped(img, front_mask, clip, offset=(0, 14), blur=13, alpha=0.34)
    paste_gradient(img, front_mask, "#ffffff", "#f1f6ff")

    draw_clock(
        img,
        512,
        596,
        outer_r=150,
        rim=0,
        ring_w=28,
        ring_color=BLUE,
        hand_color="#1e3a8a",
        face=None,
        hour_angle=hour_angle,
        minute_angle=minute_angle,
        second_angle=second_angle,
        hour_len=70,
        minute_len=97,
        second_len=112,
        hub_r=17,
    )
    return img


def icon_1b() -> Image.Image:
    img, _tile = make_tile(
        "#f2f6fc",
        "#c6d7f0",
        glow_color=WHITE,
        glow_alpha=0.55,
        glow_center=(310, 240),
        glow_radius=780,
        border_color="#ffffff",
        border_alpha=0.65,
        border_width=8,
    )

    x0, x1 = 118, 804
    tab_x1, tab_top = 408, 232
    back_top, front_top, bottom = 300, 384, 762

    back_mask = folder_back_mask(x0, x1, tab_x1, tab_top, back_top, bottom, 60, 48)
    front_mask = rounded_mask((x0, front_top, x1, bottom), 60)
    full = ImageChops.lighter(back_mask, front_mask)
    add_shadow(img, full, offset=(0, 28), blur=28, color="#0b1d4a", alpha=0.36)

    paste_gradient(img, back_mask, "#2f6fe8", "#1a44b8")
    clip = ImageChops.multiply(back_mask, ImageChops.invert(front_mask))
    cast_shadow_clipped(img, front_mask, clip, offset=(0, 14), blur=13, color="#081a44", alpha=0.42)
    paste_gradient(img, front_mask, "#5b9bff", "#2563eb")

    # glossy top edge on the front panel
    layer = new_layer()
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(
        [P(x0 + 40), P(front_top + 20), P(x1 - 40), P(front_top + 40)],
        radius=P(10),
        fill=hx("#ffffff", 70),
    )
    img.alpha_composite(mask_layer(layer, front_mask))

    # clock badge
    bx, by, br = 716, 678, 164
    add_shadow(img, ellipse_mask(bx, by, br), offset=(0, 16), blur=20, color="#081a44", alpha=0.36)
    paste_gradient(img, ellipse_mask(bx, by, br), "#ffffff", "#eef4ff")
    draw_clock(
        img,
        bx,
        by,
        outer_r=br,
        rim=14,
        ring_w=23,
        ring_color=BLUE,
        hand_color="#1e3a8a",
        face=None,
        face_r=br,
        hour_len=72,
        minute_len=99,
        second_len=112,
        hour_w=24,
        minute_w=18,
        second_w=8,
        hub_r=18,
        tick_inset=9,
        major_len=31,
        minor_len=15,
        major_w=11,
        minor_w=5,
    )
    return img


def icon_2a() -> Image.Image:
    img, _tile = make_tile(BLUE_LIGHT, BLUE_DEEP, glow_alpha=0.22, glow_center=(290, 235), glow_radius=820)
    draw_aperture_folder(
        img,
        x0=156,
        x1=868,
        tab_x1=470,
        tab_top=226,
        body_top=318,
        bottom=808,
        radius=62,
        tab_radius=46,
        center=(512, 570),
        hex_r=124,
        outer_r=680,
        delta_deg=26.0,
        start_deg=0.0,
        blade_colors=["#ffffff", "#bfdbfe"],
        seam_color="#2563eb",
        seam_alpha=0.62,
        seam_width=10,
        hole_colors=("#1e3a8a", "#141f5c"),
        rim_color="#172554",
        rim_alpha=0.55,
        rim_width=7,
        tab_colors=("#ffffff", "#e8f1ff"),
        shadow_alpha=0.42,
    )
    return img


def icon_2b() -> Image.Image:
    img, _tile = make_tile(
        "#1b2c5c",
        "#0a1230",
        glow_color="#38bdf8",
        glow_alpha=0.22,
        glow_center=(300, 220),
        glow_radius=860,
        border_color="#7dd3fc",
        border_alpha=0.20,
        border_width=7,
    )
    draw_aperture_folder(
        img,
        x0=156,
        x1=868,
        tab_x1=470,
        tab_top=226,
        body_top=318,
        bottom=808,
        radius=62,
        tab_radius=46,
        center=(512, 570),
        hex_r=124,
        outer_r=680,
        delta_deg=26.0,
        start_deg=0.0,
        blade_colors=["#f0f9ff", "#22d3ee", "#a5e9fb", "#67e8f9", "#e0f7ff", "#38bdf8"],
        seam_color="#071230",
        seam_alpha=0.92,
        seam_width=10,
        hole_colors=("#0b1a44", "#05102a"),
        rim_color="#22d3ee",
        rim_alpha=0.55,
        rim_width=7,
        tab_colors=("#a5f3fc", "#22d3ee"),
        shadow_alpha=0.55,
    )
    return img


# --------------------------------------------------------------------------- output
def finish(img: Image.Image) -> Image.Image:
    final = img.convert("RGBa").resize((SIZE, SIZE), Image.Resampling.LANCZOS).convert("RGBA")
    return final


def paste_icon(canvas: Image.Image, icon: Image.Image, x: int, y: int, size: int) -> None:
    small = icon.resize((size, size), Image.Resampling.LANCZOS)
    canvas.alpha_composite(small, (x, y))


def make_contact_sheet(icons: list[tuple[str, str, Image.Image]]) -> Image.Image:
    row_h = 264
    pad = 14
    width = 1640
    height = pad + len(icons) * (row_h + pad) + 72
    sheet = Image.new("RGBA", (width, height), hx("#e5e7eb"))
    d = ImageDraw.Draw(sheet)
    try:
        title = ImageFont.truetype(FONT_BOLD, 34)
        label = ImageFont.truetype(FONT_BOLD, 30)
        sub = ImageFont.truetype(FONT_REGULAR, 20)
        tiny = ImageFont.truetype(FONT_REGULAR, 16)
    except OSError:
        title = label = sub = tiny = ImageFont.load_default()
    d.text((pad + 8, 14), "ExifFold — icon concepts", font=title, fill=hx("#111827"))
    y0 = 72
    for i, (code, subtitle, icon) in enumerate(icons):
        y = y0 + i * (row_h + pad)
        d.rounded_rectangle([pad, y, width - pad, y + row_h], radius=22, fill=hx("#ffffff"))
        # big preview on a light card
        paste_icon(sheet, icon, pad + 22, y + (row_h - 212) // 2, 212)
        tx = pad + 252
        d.text((tx, y + 54), code, font=label, fill=hx("#111827"))
        # wrap subtitle roughly
        words = subtitle.split()
        lines, line = [], ""
        for w in words:
            cand = (line + " " + w).strip()
            if len(cand) > 26:
                lines.append(line)
                line = w
            else:
                line = cand
        if line:
            lines.append(line)
        for j, ln in enumerate(lines[:3]):
            d.text((tx, y + 100 + j * 27), ln, font=sub, fill=hx("#4b5563"))

        # 1:1 sizes on dark strip
        sx, sy = 900, y + 26
        strip_h = row_h - 52
        d.rounded_rectangle([sx, sy, width - pad - 22, sy + strip_h], radius=18, fill=hx("#111827"))
        d.text((sx + 18, sy + 10), "1:1 on dark", font=tiny, fill=hx("#9ca3af"))
        x = sx + 22
        for size in (128, 96, 64, 48, 32, 24, 16):
            top = sy + 36 + (strip_h - 42 - size) // 2
            paste_icon(sheet, icon, x, top, size)
            d.text((x, sy + strip_h - 18), str(size), font=tiny, fill=hx("#6b7280"))
            x += size + 20

        # 1:1 sizes on light strip
        lx = 1214  # overlaps? strip ends at width-pad-22=1604, sx=900 => 704 wide; we'll instead put light strip below? keep dark only + big on white
    # second block: light strip appended to the right of text? width limited; keep sheet as is plus a light strip on a second row per icon is overkill.
    return sheet.convert("RGB")


def make_small_preview(icons: list[tuple[str, str, Image.Image]]) -> Image.Image:
    """Each icon at 32, 24, 16 px, upscaled 4x (nearest) on dark and light bars."""
    zoom = 4
    sizes = (32, 24, 16)
    cell_w = sum(s * zoom for s in sizes) + 24 * (len(sizes) + 1)
    row_h = 160
    pad = 14
    width = pad + len(icons) * (cell_w + pad)
    height = 70 + 2 * (row_h + pad) + pad
    sheet = Image.new("RGBA", (width, height), hx("#e5e7eb"))
    d = ImageDraw.Draw(sheet)
    try:
        title = ImageFont.truetype(FONT_BOLD, 28)
        lab = ImageFont.truetype(FONT_BOLD, 20)
        tiny = ImageFont.truetype(FONT_REGULAR, 15)
    except OSError:
        title = lab = tiny = ImageFont.load_default()
    d.text((pad + 4, 14), "Small sizes, 4x zoom (32 / 24 / 16 px)", font=title, fill=hx("#111827"))
    for i, (code, _subtitle, icon) in enumerate(icons):
        x0 = pad + i * (cell_w + pad)
        d.text((x0 + 6, 54), code, font=lab, fill=hx("#111827"))
        for row, (bg, fg) in enumerate((("#111827", "#9ca3af"), ("#ffffff", "#6b7280"))):
            y = 86 + row * (row_h + pad)
            d.rounded_rectangle([x0, y, x0 + cell_w, y + row_h], radius=16, fill=hx(bg))
            x = x0 + 24
            for s in sizes:
                small = icon.resize((s, s), Image.Resampling.LANCZOS)
                big = small.resize((s * zoom, s * zoom), Image.Resampling.NEAREST)
                yy = y + (row_h - s * zoom) // 2
                sheet.alpha_composite(big, (x, yy))
                d.text((x, y + row_h - 22), f"{s}px", font=tiny, fill=hx(fg))
                x += s * zoom + 24
    return sheet.convert("RGB")


def make_1a_preview(icon: Image.Image, time_label: str = "21:37:13") -> Image.Image:
    width, height = 1360, 760
    sheet = Image.new("RGBA", (width, height), hx("#e5e7eb"))
    d = ImageDraw.Draw(sheet)
    title = ImageFont.truetype(FONT_BOLD, 34)
    sub = ImageFont.truetype(FONT_REGULAR, 20)
    tiny = ImageFont.truetype(FONT_REGULAR, 16)
    d.text((30, 18), f"1a — folder + clock · {time_label}", font=title, fill=hx("#111827"))

    d.rounded_rectangle([30, 80, 690, 730], radius=26, fill=hx("#111827"))
    paste_icon(sheet, icon, 90, 125, 540)

    d.rounded_rectangle([720, 80, 1330, 430], radius=26, fill=hx("#ffffff"))
    paste_icon(sheet, icon, 760, 127, 256)
    d.text((1050, 152), "1a at 256 px", font=sub, fill=hx("#374151"))
    d.text((1050, 186), f"clock {time_label}", font=sub, fill=hx("#6b7280"))

    d.rounded_rectangle([720, 452, 1330, 730], radius=26, fill=hx("#111827"))
    d.text((750, 470), "1:1 sizes", font=tiny, fill=hx("#9ca3af"))
    x = 758
    for size in (128, 96, 64, 48, 32, 24, 16):
        top = 488 + (200 - size) // 2
        paste_icon(sheet, icon, x, top, size)
        d.text((x, 692), str(size), font=tiny, fill=hx("#6b7280"))
        x += size + 22
    return sheet.convert("RGB")


def main() -> None:
    icons = [
        ("1a", "Folder + clock · 21:37:13 · white folder on blue tile", icon_1a()),
        ("1b", "Folder + clock badge · blue folder on light tile", icon_1b()),
        ("2a", "Aperture-blade folder · pale blades on blue tile", icon_2a()),
        ("2b", "Aperture-blade folder · cyan blades on navy tile", icon_2b()),
    ]
    masters = {}
    for code, _sub, hi in icons:
        final = finish(hi)
        masters[code] = final
        out = OUT / f"{code}.png"
        final.save(out)
        print("saved", out, final.size)

    contact = make_contact_sheet([(c, s, masters[c]) for c, s, _ in icons])
    contact.save(OUT / "contact_sheet.png")
    print("saved", OUT / "contact_sheet.png", contact.size)
    small = make_small_preview([(c, s, masters[c]) for c, s, _ in icons])
    small.save(OUT / "small_zoom.png")
    print("saved", OUT / "small_zoom.png", small.size)
    preview_1a = make_1a_preview(masters["1a"])
    preview_1a.save(OUT / "1a_213713_preview.png")
    print("saved", OUT / "1a_213713_preview.png", preview_1a.size)


if __name__ == "__main__":
    main()
