# SPDX-License-Identifier: MIT
"""Original orbal-style minimap HUD renderer for pycairo."""

from __future__ import annotations

import math
import sys
import time

import cairo

if __package__:
    from .marker_layout import separate_chests
else:
    from marker_layout import separate_chests

__all__ = ["draw_map"]

_TAU = math.tau
_HALF_PI = math.pi * 0.5
_DESIGN_SIZE = 272.0

_PANGO_READY: bool | None = None
_PANGO = None
_PANGOCAIRO = None

_FONT_LATIN = "DejaVu Sans"
if sys.platform == "win32":
    _FONT_LATIN = "Segoe UI"
    _FONT_CJK = "Microsoft YaHei"
elif sys.platform == "darwin":
    _FONT_CJK = "PingFang SC"
else:
    _FONT_CJK = "Noto Sans CJK SC"

# Palette: Trails-inspired deep Prussian navy, antique orbal gold, warm ivory.
_NAVY_DEEP = (0.043, 0.082, 0.157)
_NAVY_MID = (0.075, 0.137, 0.247)
_NAVY_RIM = (0.055, 0.102, 0.192)
_GOLD_LIGHT = (0.933, 0.835, 0.600)
_GOLD_MID = (0.784, 0.643, 0.365)
_GOLD_DARK = (0.478, 0.365, 0.165)
_IVORY = (0.969, 0.945, 0.882)
_IVORY_SOFT = (0.855, 0.824, 0.741)

_LIVE_GEM = (0.322, 0.898, 0.722)
_SAVE_GEM = (0.910, 0.659, 0.275)

_KIND_ORDER = {"read": 0, "opened": 0, "npc": 1, "exit": 2, "chest": 3, "quest": 4}


def gear(c, sprite):
    def rotor():
        c.scale(100 / sprite.get_width(), 100 / sprite.get_height())
        c.set_source_surface(sprite, -sprite.get_width() / 2, -sprite.get_height() * (130 / 256))
        c.get_source().set_filter(cairo.FILTER_GOOD)
        c.paint()

    c.save()
    c.rotate(time.monotonic() * math.tau / 6)
    rotor()
    c.restore()
    c.save()
    c.arc(0, 0, 10, 0, math.tau)
    c.clip()
    rotor()
    c.restore()
    c.move_to(-220, -14)
    c.line_to(-62, -14)
    c.line_to(-45, 14)
    c.line_to(-204, 14)
    c.close_path()
    c.set_line_width(2)
    c.set_source_rgba(0.09, 0.15, 0.23, 0.92)
    c.stroke_preserve()
    c.set_source_rgba(1, 0.99, 0.92, 0.98)
    c.fill()
    c.select_font_face(_FONT_LATIN, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_source_rgb(0.13, 0.25, 0.36)
    c.set_font_size(14)
    c.move_to(-204, 5)
    c.show_text("High-Speed Mode")


def _init_pango() -> bool:
    global _PANGO_READY, _PANGO, _PANGOCAIRO
    if _PANGO_READY is not None:
        return _PANGO_READY
    try:
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo

        _PANGO = Pango
        _PANGOCAIRO = PangoCairo
        _PANGO_READY = True
    except Exception:
        _PANGO_READY = False
    return _PANGO_READY


def _is_ascii(text: str) -> bool:
    return all(ord(ch) < 128 for ch in text)


def _finite(val: object, default: float = 0.0) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _truncate(text: str, max_units: float) -> str:
    units = 0.0
    out: list[str] = []
    for ch in text:
        w = 1.0 if ord(ch) > 127 else 0.56
        if units + w > max_units:
            if out:
                out.pop()
            return "".join(out) + "…"
        out.append(ch)
        units += w
    return text


def _make_pango_layout(ctx: cairo.Context, text: str, font_px: float, bold: bool):
    layout = _PANGOCAIRO.create_layout(ctx)
    family = _FONT_LATIN if _is_ascii(text) else f"{_FONT_CJK}, Sans"
    desc = _PANGO.FontDescription()
    desc.set_family(family)
    desc.set_weight(_PANGO.Weight.BOLD if bold else _PANGO.Weight.MEDIUM)
    desc.set_absolute_size(font_px * _PANGO.SCALE)
    layout.set_font_description(desc)
    layout.set_text(text, -1)
    return layout


def _measure_text(
    ctx: cairo.Context, text: str, font_px: float, bold: bool = False
) -> tuple[float, float]:
    if _init_pango():
        layout = _make_pango_layout(ctx, text, font_px, bold)
        _, logical = layout.get_pixel_extents()
        return float(logical.width), float(logical.height)
    family = _FONT_LATIN if _is_ascii(text) else _FONT_CJK
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    ctx.select_font_face(family, cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(font_px)
    ext = ctx.text_extents(text)
    return float(ext.x_advance), float(max(ext.height, font_px * 0.85))


def _draw_text_centered(
    ctx: cairo.Context,
    text: str,
    x: float,
    y: float,
    font_px: float,
    color: tuple[float, float, float, float],
    bold: bool = False,
    shadow: bool = True,
) -> None:
    if _init_pango():
        layout = _make_pango_layout(ctx, text, font_px, bold)
        _, logical = layout.get_pixel_extents()
        dx = x - logical.width * 0.5
        dy = y - logical.height * 0.5
        if shadow:
            ctx.set_source_rgba(0.02, 0.04, 0.08, color[3] * 0.85)
            ctx.move_to(dx, dy + max(0.8, font_px * 0.08))
            _PANGOCAIRO.show_layout(ctx, layout)
        ctx.set_source_rgba(*color)
        ctx.move_to(dx, dy)
        _PANGOCAIRO.show_layout(ctx, layout)
        return

    family = _FONT_LATIN if _is_ascii(text) else _FONT_CJK
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    ctx.select_font_face(family, cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(font_px)
    ext = ctx.text_extents(text)
    tx = x - ext.x_bearing - ext.width * 0.5
    ty = y - ext.y_bearing - ext.height * 0.5
    if shadow:
        ctx.set_source_rgba(0.02, 0.04, 0.08, color[3] * 0.85)
        ctx.move_to(tx, ty + max(0.8, font_px * 0.08))
        ctx.show_text(text)
    ctx.set_source_rgba(*color)
    ctx.move_to(tx, ty)
    ctx.show_text(text)


def _gold_gradient(cx: float, cy: float, r: float, live: bool) -> cairo.LinearGradient:
    grad = cairo.LinearGradient(cx - r * 0.72, cy - r * 0.82, cx + r * 0.72, cy + r * 0.82)
    if live:
        grad.add_color_stop_rgba(0.0, *_GOLD_LIGHT, 0.96)
        grad.add_color_stop_rgba(0.42, *_GOLD_MID, 0.95)
        grad.add_color_stop_rgba(0.75, *_GOLD_DARK, 0.95)
        grad.add_color_stop_rgba(1.0, *_GOLD_MID, 0.96)
    else:
        grad.add_color_stop_rgba(0.0, 0.80, 0.74, 0.60, 0.92)
        grad.add_color_stop_rgba(0.45, 0.62, 0.55, 0.42, 0.92)
        grad.add_color_stop_rgba(0.80, 0.39, 0.34, 0.25, 0.92)
        grad.add_color_stop_rgba(1.0, 0.65, 0.58, 0.45, 0.92)
    return grad


def _draw_backdrop(
    ctx: cairo.Context, cx: float, cy: float, r_map: float, r_outer: float, s: float, live: bool
) -> None:
    # Subtle soft exterior drop shadow for daylight scene separation.
    shadow = cairo.RadialGradient(
        cx, cy + 1.5 * s, r_outer * 0.94, cx, cy + 1.5 * s, r_outer + 5.5 * s
    )
    shadow.add_color_stop_rgba(0.0, 0.02, 0.04, 0.08, 0.48)
    shadow.add_color_stop_rgba(1.0, 0.02, 0.04, 0.08, 0.0)
    ctx.set_source(shadow)
    ctx.arc(cx, cy + 1.5 * s, r_outer + 5.5 * s, 0.0, _TAU)
    ctx.fill()

    # Translucent Prussian-blue glass dial (lightweight veil so game world stays visible).
    dial = cairo.RadialGradient(cx, cy - r_map * 0.14, r_map * 0.05, cx, cy, r_map)
    if live:
        dial.add_color_stop_rgba(0.0, 0.063, 0.125, 0.235, 0.58)
        dial.add_color_stop_rgba(0.72, 0.043, 0.086, 0.173, 0.66)
        dial.add_color_stop_rgba(1.0, 0.027, 0.055, 0.118, 0.78)
    else:
        dial.add_color_stop_rgba(0.0, 0.071, 0.110, 0.184, 0.62)
        dial.add_color_stop_rgba(0.72, 0.051, 0.078, 0.137, 0.70)
        dial.add_color_stop_rgba(1.0, 0.035, 0.055, 0.098, 0.80)
    ctx.set_source(dial)
    ctx.arc(cx, cy, r_map, 0.0, _TAU)
    ctx.fill()

    # Delicate upper-left glass specular crescent for recessed orbal lens depth.
    ctx.save()
    ctx.arc(cx, cy, r_map - 0.8 * s, 0.0, _TAU)
    ctx.clip()
    ctx.set_source_rgba(*_IVORY, 0.08 if live else 0.05)
    ctx.set_line_width(2.2 * s)
    ctx.arc(cx, cy, r_map - 1.6 * s, math.pi * 1.08, math.pi * 1.62)
    ctx.stroke()
    ctx.restore()


def _draw_reticle(
    ctx: cairo.Context, cx: float, cy: float, r_map: float, north: float, s: float, live: bool
) -> None:
    ctx.save()
    ctx.arc(cx, cy, r_map - 0.5 * s, 0.0, _TAU)
    ctx.clip()

    # Subtle orbal astrolabe concentric range rings.
    ctx.set_line_width(0.85 * s)
    ctx.set_source_rgba(*_GOLD_LIGHT, 0.12 if live else 0.09)
    ctx.arc(cx, cy, r_map * 0.52, 0.0, _TAU)
    ctx.stroke()

    # Delicate inner compass crosshairs aligned with north.
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate(north)
    ctx.set_line_width(0.75 * s)
    ctx.set_source_rgba(*_IVORY_SOFT, 0.10)
    inner_gap = r_map * 0.18
    outer_len = r_map * 0.90
    for angle in (0.0, _HALF_PI, math.pi, math.pi * 1.5):
        sin_a, cos_a = math.sin(angle), math.cos(angle)
        ctx.move_to(sin_a * inner_gap, -cos_a * inner_gap)
        ctx.line_to(sin_a * outer_len, -cos_a * outer_len)
    ctx.stroke()

    # Subtle partial orbal gear arc ornament in upper-left / lower-right quadrants.
    ctx.set_line_width(1.1 * s)
    ctx.set_source_rgba(*_GOLD_MID, 0.14)
    r_arc = r_map * 0.78
    ctx.arc(0.0, 0.0, r_arc, -math.pi * 0.86, -math.pi * 0.62)
    ctx.stroke()
    ctx.arc(0.0, 0.0, r_arc, math.pi * 0.14, math.pi * 0.38)
    ctx.stroke()
    ctx.restore()

    # Save-point snapshot subtle dashed inner perimeter cue.
    if not live:
        ctx.set_dash([4.0 * s, 3.5 * s])
        ctx.set_line_width(1.1 * s)
        ctx.set_source_rgba(*_SAVE_GEM, 0.36)
        ctx.arc(cx, cy, r_map - 2.2 * s, 0.0, _TAU)
        ctx.stroke()
        ctx.set_dash([])

    ctx.restore()


def _trace_polylines(ctx: cairo.Context, lines, cx: float, cy: float, r_map: float) -> bool:
    has_seg = False
    if not lines:
        return False
    for poly in lines:
        if not poly or len(poly) < 2:
            continue
        started = False
        for pt in poly:
            try:
                x = _finite(pt[0], math.nan)
                y = _finite(pt[1], math.nan)
            except (TypeError, IndexError):
                continue
            if not (math.isfinite(x) and math.isfinite(y)):
                started = False
                continue
            px = cx + x * r_map
            py = cy + y * r_map
            if not started:
                ctx.move_to(px, py)
                started = True
            else:
                ctx.line_to(px, py)
                has_seg = True
    return has_seg


def _draw_floor(ctx, faces, cx, cy, radius):
    if not faces:
        return
    ctx.save()
    ctx.arc(cx, cy, radius, 0.0, _TAU)
    ctx.clip()
    # Fill the projected mesh in a single pass so adjacent faces share a
    # seamless surface. Only walls get stroked.
    if _trace_polylines(ctx, faces, cx, cy, radius):
        ctx.set_source_rgba(0.36, 0.60, 0.72, 0.39)
        ctx.fill()
    ctx.restore()


def _draw_walls(ctx: cairo.Context, walls, cx: float, cy: float, r_map: float, s: float) -> None:
    if not walls:
        return
    ctx.save()
    ctx.arc(cx, cy, r_map - 0.6 * s, 0.0, _TAU)
    ctx.clip()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    if _trace_polylines(ctx, walls, cx, cy, r_map):
        # Dark casing for crisp separation over backdrop.
        ctx.set_source_rgba(0.02, 0.04, 0.09, 0.72)
        ctx.set_line_width(3.4 * s)
        ctx.stroke_preserve()
        # Refined architectural parchment-steel wall line.
        ctx.set_source_rgba(0.84, 0.81, 0.73, 0.72)
        ctx.set_line_width(1.65 * s)
        ctx.stroke()
    ctx.restore()


def _draw_paths(
    ctx: cairo.Context, paths, cx: float, cy: float, r_map: float, s: float, live: bool
) -> None:
    if not paths:
        return
    ctx.save()
    ctx.arc(cx, cy, r_map - 0.8 * s, 0.0, _TAU)
    ctx.clip()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    if _trace_polylines(ctx, paths, cx, cy, r_map):
        # Soft luminous aura.
        glow = (0.48, 0.78, 0.95, 0.24) if live else (0.76, 0.69, 0.56, 0.20)
        ctx.set_source_rgba(*glow)
        ctx.set_line_width(4.8 * s)
        ctx.stroke_preserve()
        # Crisp walked-trail ribbon.
        core = (0.76, 0.91, 0.99, 0.82) if live else (0.86, 0.80, 0.67, 0.72)
        ctx.set_source_rgba(*core)
        ctx.set_line_width(1.85 * s)
        ctx.stroke()
    ctx.restore()


def _draw_bezel(
    ctx: cairo.Context,
    cx: float,
    cy: float,
    r_map: float,
    r_outer: float,
    north: float,
    s: float,
    live: bool,
) -> None:
    r_mid = (r_map + r_outer) * 0.5
    band_w = r_outer - r_map

    # Deep navy bezel channel.
    ctx.set_source_rgba(*_NAVY_RIM, 0.94)
    ctx.set_line_width(band_w)
    ctx.arc(cx, cy, r_mid, 0.0, _TAU)
    ctx.stroke()

    # Subtle brushed highlight inside bezel channel.
    ctx.set_source_rgba(0.18, 0.28, 0.44, 0.35)
    ctx.set_line_width(1.2 * s)
    ctx.arc(cx, cy, r_mid + band_w * 0.14, 0.0, _TAU)
    ctx.stroke()

    # Compass degree ticks rotating with north (batched into 3 strokes for speed).
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate(north)
    tick_groups = (
        (
            tuple(i for i in range(36) if i % 3 != 0),
            r_map + 3.4 * s,
            r_outer - 2.4 * s,
            0.75 * s,
            (*_GOLD_MID, 0.28),
        ),
        (
            tuple(i for i in range(36) if i % 3 == 0 and i % 9 != 0),
            r_map + 2.2 * s,
            r_outer - 2.0 * s,
            1.0 * s,
            (*_GOLD_LIGHT, 0.48 if live else 0.38),
        ),
        (
            (0, 9, 18, 27),
            r_map + 1.0 * s,
            r_outer - 1.2 * s,
            1.5 * s,
            (*_GOLD_LIGHT, 0.84 if live else 0.65),
        ),
    )
    for indices, r0, r1, lw, rgba in tick_groups:
        ctx.set_line_width(lw)
        ctx.set_source_rgba(*rgba)
        for i in indices:
            ang = i * (_TAU / 36.0)
            sin_a, cos_a = math.sin(ang), math.cos(ang)
            ctx.move_to(sin_a * r0, -cos_a * r0)
            ctx.line_to(sin_a * r1, -cos_a * r1)
        ctx.stroke()
    ctx.restore()

    # Outer and inner antique-gold metallic rims.
    gold = _gold_gradient(cx, cy, r_outer, live)
    ctx.set_source(gold)
    ctx.set_line_width(2.1 * s)
    ctx.arc(cx, cy, r_outer - 0.5 * s, 0.0, _TAU)
    ctx.stroke()

    ctx.set_source_rgba(*_NAVY_DEEP, 0.92)
    ctx.set_line_width(0.9 * s)
    ctx.arc(cx, cy, r_outer + 0.7 * s, 0.0, _TAU)
    ctx.stroke()

    ctx.set_source(gold)
    ctx.set_line_width(1.35 * s)
    ctx.arc(cx, cy, r_map + 0.3 * s, 0.0, _TAU)
    ctx.stroke()

    # Four subtle fixed diagonal brass filigree diamonds for orbal craftsmanship.
    for deg in (45.0, 135.0, 225.0, 315.0):
        rad = math.radians(deg)
        rx = cx + math.sin(rad) * r_mid
        ry = cy - math.cos(rad) * r_mid
        dr = 2.4 * s
        ctx.save()
        ctx.translate(rx, ry)
        ctx.rotate(rad)
        ctx.move_to(0.0, -dr)
        ctx.line_to(dr * 0.85, 0.0)
        ctx.line_to(0.0, dr)
        ctx.line_to(-dr * 0.85, 0.0)
        ctx.close_path()
        ctx.set_source_rgba(*_NAVY_DEEP, 0.94)
        ctx.set_line_width(1.4 * s)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*_GOLD_LIGHT, 0.90 if live else 0.68)
        ctx.fill()
        ctx.restore()


def _draw_north_badge(
    ctx: cairo.Context, cx: float, cy: float, r_north: float, north: float, s: float, live: bool
) -> None:
    sin_n, cos_n = math.sin(north), math.cos(north)
    nx = cx + sin_n * r_north
    ny = cy - cos_n * r_north
    rad = 8.2 * s

    # Outward pointing golden finial tip.
    ctx.save()
    ctx.translate(nx, ny)
    ctx.rotate(north)
    ctx.move_to(0.0, -(rad + 3.0 * s))
    ctx.line_to(3.8 * s, -rad + 1.6 * s)
    ctx.line_to(-3.8 * s, -rad + 1.6 * s)
    ctx.close_path()
    ctx.set_source_rgba(0.88, 0.31, 0.23, 0.96) if live else ctx.set_source_rgba(*_GOLD_MID, 0.92)
    ctx.fill_preserve()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.92)
    ctx.set_line_width(0.9 * s)
    ctx.stroke()
    ctx.restore()

    # Circular deep-navy & antique-gold medallion.
    ctx.set_source_rgba(*_NAVY_DEEP, 0.96)
    ctx.arc(nx, ny, rad, 0.0, _TAU)
    ctx.fill_preserve()
    ctx.set_source(_gold_gradient(nx, ny, rad, live))
    ctx.set_line_width(1.6 * s)
    ctx.stroke()

    # Crisp upright 'N'.
    _draw_text_centered(
        ctx, "N", nx, ny + 0.2 * s, 9.6 * s, (*_IVORY, 0.98), bold=True, shadow=True
    )


def _draw_player(
    ctx: cairo.Context, cx: float, cy: float, r_map: float, heading: float, s: float, live: bool
) -> None:
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate(heading)

    # Subtle forward sight cone (low opacity, unobtrusive orientation cue).
    cone_r = r_map * 0.34
    cone_half = math.radians(27.0)
    cone = cairo.RadialGradient(0.0, 0.0, 2.0 * s, 0.0, 0.0, cone_r)
    if live:
        cone.add_color_stop_rgba(0.0, 0.95, 0.92, 0.80, 0.30)
        cone.add_color_stop_rgba(0.65, 0.72, 0.86, 0.96, 0.11)
        cone.add_color_stop_rgba(1.0, 0.72, 0.86, 0.96, 0.0)
    else:
        cone.add_color_stop_rgba(0.0, 0.90, 0.78, 0.56, 0.22)
        cone.add_color_stop_rgba(1.0, 0.90, 0.78, 0.56, 0.0)
    ctx.set_source(cone)
    ctx.move_to(0.0, 0.0)
    ctx.arc(0.0, 0.0, cone_r, -_HALF_PI - cone_half, -_HALF_PI + cone_half)
    ctx.close_path()
    ctx.fill()

    # Soft center halo so arrow stays readable over bright paths or icons.
    halo = cairo.RadialGradient(0.0, 0.0, 1.0 * s, 0.0, 0.0, 13.0 * s)
    halo.add_color_stop_rgba(0.0, 0.03, 0.06, 0.12, 0.60)
    halo.add_color_stop_rgba(1.0, 0.03, 0.06, 0.12, 0.0)
    ctx.set_source(halo)
    ctx.arc(0.0, 0.0, 13.0 * s, 0.0, _TAU)
    ctx.fill()

    # Crisp twin-facet beveled player chevron arrow pointing up (0 rad).
    tip_y = -11.5 * s
    wing_x = 7.4 * s
    wing_y = 7.2 * s
    notch_y = 3.2 * s

    # Outer dark outline.
    ctx.move_to(0.0, tip_y)
    ctx.line_to(wing_x, wing_y)
    ctx.line_to(0.0, notch_y)
    ctx.line_to(-wing_x, wing_y)
    ctx.close_path()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.98)
    ctx.set_line_width(3.0 * s)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke()

    # Left lit ivory facet.
    ctx.move_to(0.0, tip_y)
    ctx.line_to(0.0, notch_y)
    ctx.line_to(-wing_x, wing_y)
    ctx.close_path()
    ctx.set_source_rgba(*_IVORY, 0.99)
    ctx.fill()

    # Right warm champagne-gold facet.
    ctx.move_to(0.0, tip_y)
    ctx.line_to(wing_x, wing_y)
    ctx.line_to(0.0, notch_y)
    ctx.close_path()
    ctx.set_source_rgba(0.92, 0.82, 0.56, 0.98) if live else ctx.set_source_rgba(
        0.84, 0.75, 0.58, 0.95
    )
    ctx.fill()

    # Delicate center ridge glint.
    ctx.move_to(0.0, tip_y + 1.2 * s)
    ctx.line_to(0.0, notch_y - 0.4 * s)
    ctx.set_source_rgba(1.0, 0.99, 0.95, 0.90)
    ctx.set_line_width(0.85 * s)
    ctx.stroke()

    ctx.restore()


def _draw_icon_read(ctx: cairo.Context, x: float, y: float, s: float) -> None:
    r = 3.2 * s
    ctx.set_source_rgba(*_NAVY_DEEP, 0.82)
    ctx.arc(x, y, r + 1.0 * s, 0.0, _TAU)
    ctx.fill()
    ctx.set_source_rgba(0.55, 0.65, 0.78, 0.72)
    ctx.arc(x, y, r, 0.0, _TAU)
    ctx.fill()
    ctx.set_source_rgba(0.82, 0.88, 0.95, 0.55)
    ctx.arc(x, y, r * 0.42, 0.0, _TAU)
    ctx.fill()


def _draw_icon_npc(ctx: cairo.Context, x: float, y: float, s: float) -> None:
    r = 4.6 * s
    # Subtle glow + dark rim for instant figure-ground contrast.
    ctx.set_source_rgba(0.32, 0.88, 0.64, 0.28)
    ctx.arc(x, y, r + 2.4 * s, 0.0, _TAU)
    ctx.fill()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.96)
    ctx.arc(x, y, r + 1.2 * s, 0.0, _TAU)
    ctx.fill()
    # Fresh orbal jade-emerald body with bright ivory core.
    ctx.set_source_rgba(0.34, 0.87, 0.60, 0.98)
    ctx.arc(x, y, r, 0.0, _TAU)
    ctx.fill()
    ctx.set_source_rgba(*_IVORY, 0.96)
    ctx.arc(x - 0.3 * s, y - 0.3 * s, r * 0.46, 0.0, _TAU)
    ctx.fill()


def _draw_icon_exit(
    ctx: cairo.Context, x: float, y: float, s: float, clamped_angle: float | None
) -> None:
    r = 6.0 * s
    ctx.save()
    ctx.translate(x, y)

    # Outer cyan aura.
    ctx.set_source_rgba(0.28, 0.86, 0.95, 0.28)
    ctx.arc(0.0, 0.0, r + 2.2 * s, 0.0, _TAU)
    ctx.fill()

    # Classic Trails cyan-aqua portal diamond.
    ctx.move_to(0.0, -r)
    ctx.line_to(r, 0.0)
    ctx.line_to(0.0, r)
    ctx.line_to(-r, 0.0)
    ctx.close_path()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.96)
    ctx.set_line_width(2.6 * s)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()
    ctx.set_source_rgba(0.30, 0.88, 0.95, 0.98)
    ctx.fill()

    # Inner bright diamond portal core.
    ri = r * 0.48
    ctx.move_to(0.0, -ri)
    ctx.line_to(ri, 0.0)
    ctx.line_to(0.0, ri)
    ctx.line_to(-ri, 0.0)
    ctx.close_path()
    ctx.set_source_rgba(0.92, 0.99, 1.0, 0.96)
    ctx.fill()

    if clamped_angle is not None:
        ctx.rotate(clamped_angle)
        ctx.move_to(0.0, -(r + 4.2 * s))
        ctx.line_to(2.8 * s, -(r + 0.6 * s))
        ctx.line_to(-2.8 * s, -(r + 0.6 * s))
        ctx.close_path()
        ctx.set_source_rgba(*_NAVY_DEEP, 0.94)
        ctx.set_line_width(1.4 * s)
        ctx.stroke_preserve()
        ctx.set_source_rgba(0.65, 0.96, 1.0, 0.98)
        ctx.fill()
    ctx.restore()


def _draw_icon_chest(ctx: cairo.Context, x: float, y: float, s: float) -> None:
    w = 11.4 * s
    h = 9.0 * s
    hw, hh = w * 0.5, h * 0.5
    lid_y = y - hh * 0.14

    # Warm subtle gold glow behind chest.
    ctx.set_source_rgba(0.96, 0.76, 0.28, 0.26)
    ctx.arc(x, y, 8.2 * s, 0.0, _TAU)
    ctx.fill()

    # Outer dark casing (rounded chest silhouette).
    pad = 1.3 * s
    ctx.rectangle(x - hw - pad, y - hh - pad, w + pad * 2.0, h + pad * 2.0)
    ctx.set_source_rgba(*_NAVY_DEEP, 0.96)
    ctx.fill()

    # Lower chest body (rich burnished bronze-amber).
    ctx.rectangle(x - hw, lid_y, w, (y + hh) - lid_y)
    ctx.set_source_rgba(0.75, 0.45, 0.14, 0.98)
    ctx.fill()

    # Upper arched/bright gold lid.
    ctx.rectangle(x - hw, y - hh, w, lid_y - (y - hh))
    ctx.set_source_rgba(0.97, 0.79, 0.32, 0.99)
    ctx.fill()

    # Metallic brass vertical bands & lid seam.
    ctx.set_source_rgba(*_NAVY_DEEP, 0.88)
    ctx.set_line_width(1.0 * s)
    ctx.move_to(x - hw, lid_y)
    ctx.line_to(x + hw, lid_y)
    ctx.stroke()

    # Crisp ivory-gold center lock clasp.
    cw, ch = 2.8 * s, 3.4 * s
    ctx.rectangle(x - cw * 0.5, lid_y - ch * 0.42, cw, ch)
    ctx.set_source_rgba(*_IVORY, 0.98)
    ctx.fill_preserve()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.92)
    ctx.set_line_width(0.7 * s)
    ctx.stroke()


def _draw_icon_opened(ctx: cairo.Context, x: float, y: float, s: float) -> None:
    w = 10.6 * s
    h = 7.6 * s
    hw = w * 0.5
    box_top = y - 0.8 * s
    box_bot = y + h * 0.5
    lid_top = y - h * 0.5 - 1.5 * s
    lid_bot = box_top - 0.3 * s

    ctx.save()
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)

    # Open hinged lid tilted slightly back (trapezoid silhouette).
    ctx.move_to(x - hw * 0.78, lid_top)
    ctx.line_to(x + hw * 0.78, lid_top)
    ctx.line_to(x + hw, lid_bot)
    ctx.line_to(x - hw, lid_bot)
    ctx.close_path()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.74)
    ctx.set_line_width(2.0 * s)
    ctx.stroke_preserve()
    ctx.set_source_rgba(0.54, 0.65, 0.77, 0.72)
    ctx.fill()

    # Lower chest body with dark hollow interior rim.
    ctx.rectangle(x - hw, box_top, w, box_bot - box_top)
    ctx.set_source_rgba(*_NAVY_DEEP, 0.76)
    ctx.set_line_width(2.0 * s)
    ctx.stroke_preserve()
    ctx.set_source_rgba(0.37, 0.48, 0.61, 0.70)
    ctx.fill()

    ctx.rectangle(x - hw + 0.8 * s, box_top, w - 1.6 * s, 1.45 * s)
    ctx.set_source_rgba(0.08, 0.14, 0.24, 0.76)
    ctx.fill()

    # Clear checkmark across the opened chest.
    ctx.move_to(x - 2.6 * s, y + 0.8 * s)
    ctx.line_to(x - 0.5 * s, y + 2.9 * s)
    ctx.line_to(x + 3.4 * s, y - 1.6 * s)
    ctx.set_source_rgba(*_NAVY_DEEP, 0.86)
    ctx.set_line_width(2.6 * s)
    ctx.stroke_preserve()
    ctx.set_source_rgba(0.86, 0.94, 0.99, 0.94)
    ctx.set_line_width(1.35 * s)
    ctx.stroke()

    ctx.restore()


def _draw_icon_quest(
    ctx: cairo.Context, x: float, y: float, s: float, clamped_angle: float | None
) -> None:
    r = 7.4 * s
    ctx.save()
    ctx.translate(x, y)

    # Radiant vermilion-gold halo (highest priority objective).
    halo = cairo.RadialGradient(0.0, 0.0, r * 0.3, 0.0, 0.0, r + 4.2 * s)
    halo.add_color_stop_rgba(0.0, 1.0, 0.45, 0.24, 0.55)
    halo.add_color_stop_rgba(1.0, 1.0, 0.45, 0.24, 0.0)
    ctx.set_source(halo)
    ctx.arc(0.0, 0.0, r + 4.2 * s, 0.0, _TAU)
    ctx.fill()

    # Diamond crest with dark outline & gold-rimmed vermilion fill.
    ctx.move_to(0.0, -r)
    ctx.line_to(r, 0.0)
    ctx.line_to(0.0, r)
    ctx.line_to(-r, 0.0)
    ctx.close_path()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.98)
    ctx.set_line_width(2.8 * s)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()

    fill = cairo.LinearGradient(0.0, -r, 0.0, r)
    fill.add_color_stop_rgba(0.0, 1.0, 0.58, 0.24, 0.99)
    fill.add_color_stop_rgba(1.0, 0.87, 0.22, 0.18, 0.99)
    ctx.set_source(fill)
    ctx.fill_preserve()

    ctx.set_source_rgba(*_GOLD_LIGHT, 0.95)
    ctx.set_line_width(1.1 * s)
    ctx.stroke()

    # Crisp ivory exclamation mark inside the quest crest.
    ctx.set_source_rgba(*_IVORY, 0.99)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_width(1.8 * s)
    ctx.move_to(0.0, -3.5 * s)
    ctx.line_to(0.0, 0.5 * s)
    ctx.stroke()
    ctx.arc(0.0, 3.2 * s, 1.05 * s, 0.0, _TAU)
    ctx.fill()

    if clamped_angle is not None:
        ctx.rotate(clamped_angle)
        ctx.move_to(0.0, -(r + 4.4 * s))
        ctx.line_to(3.0 * s, -(r + 0.8 * s))
        ctx.line_to(-3.0 * s, -(r + 0.8 * s))
        ctx.close_path()
        ctx.set_source_rgba(*_NAVY_DEEP, 0.96)
        ctx.set_line_width(1.5 * s)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*_GOLD_LIGHT, 0.99)
        ctx.fill()

    ctx.restore()


def _label_inside_dial(
    rect: tuple[float, float, float, float],
    cx: float,
    cy: float,
    r_limit: float,
) -> bool:
    x0, y0, x1, y1 = rect
    r2 = r_limit * r_limit
    for corner_x, corner_y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
        dx = corner_x - cx
        dy = corner_y - cy
        if dx * dx + dy * dy > r2:
            return False
    return True


def _draw_point_labels(
    ctx: cairo.Context,
    labels: list[tuple[float, float, str, str]],
    icon_boxes: list[tuple[float, float, float, float]],
    cx: float,
    cy: float,
    r_map: float,
    s: float,
) -> None:
    if not labels:
        return
    font_px = 9.2 * s
    placed: list[tuple[float, float, float, float]] = []
    player_box = (cx - 11.5 * s, cy - 12.5 * s, cx + 11.5 * s, cy + 10.5 * s)
    r_limit = r_map - 2.0 * s

    # Higher-priority points claim label space first.
    labels.sort(key=lambda item: _KIND_ORDER.get(item[3], 1), reverse=True)

    for px, py, raw_text, kind in labels:
        text = _truncate(raw_text.strip(), 7.0)
        if not text:
            continue
        tw, th = _measure_text(ctx, text, font_px, bold=(kind == "quest"))
        pad_x = 4.2 * s
        pad_y = 2.0 * s
        bw = tw + pad_x * 2.0
        bh = max(th + pad_y * 2.0, 13.0 * s)

        # Candidate offsets: prefer inward / above / below / sides, strictly inside the radar dial.
        gap_y = bh * 0.5 + 8.6 * s
        gap_x = bw * 0.5 + 9.2 * s
        prefer_below = py < cy - r_map * 0.45
        prefer_left = px > cx + r_map * 0.25
        candidates = [
            (px, py + gap_y) if prefer_below else (px, py - gap_y),
            (px, py - gap_y) if prefer_below else (px, py + gap_y),
            (px - gap_x, py) if prefer_left else (px + gap_x, py),
            (px + gap_x, py) if prefer_left else (px - gap_x, py),
            (px - gap_x, py + gap_y * 0.65) if prefer_below else (px - gap_x, py - gap_y * 0.65),
            (px + gap_x, py + gap_y * 0.65) if prefer_below else (px + gap_x, py - gap_y * 0.65),
        ]

        chosen: tuple[float, float, tuple[float, float, float, float]] | None = None
        for cand_x, cand_y in candidates:
            # Nudge horizontally into chord bounds if close to left/right arc.
            dy_c = cand_y - cy
            if abs(dy_c) + bh * 0.5 >= r_limit:
                continue
            half_chord = math.sqrt(max(0.0, r_limit * r_limit - (abs(dy_c) + bh * 0.5) ** 2))
            if half_chord < bw * 0.5:
                continue
            lx = max(cx - half_chord + bw * 0.5, min(cx + half_chord - bw * 0.5, cand_x))
            ly = cand_y
            rect = (lx - bw * 0.5, ly - bh * 0.5, lx + bw * 0.5, ly + bh * 0.5)
            if not _label_inside_dial(rect, cx, cy, r_limit + 1.5 * s):
                continue
            if _rects_overlap(rect, player_box):
                continue
            if any(_rects_overlap(rect, other) for other in placed):
                continue
            if any(_rects_overlap(rect, ibox) for ibox in icon_boxes):
                continue
            chosen = (lx, ly, rect)
            break

        if chosen is None:
            continue
        lx, ly, rect = chosen
        placed.append(rect)

        rx, ry = lx - bw * 0.5, ly - bh * 0.5
        _rounded_rect(ctx, rx, ry, bw, bh, 3.0 * s)
        ctx.set_source_rgba(*_NAVY_DEEP, 0.88)
        ctx.fill_preserve()
        border = (*_GOLD_LIGHT, 0.74) if kind in ("quest", "chest") else (*_GOLD_MID, 0.48)
        ctx.set_source_rgba(*border)
        ctx.set_line_width(0.85 * s)
        ctx.stroke()

        _draw_text_centered(
            ctx, text, lx, ly, font_px, (*_IVORY, 0.96), bold=(kind == "quest"), shadow=False
        )


def _rects_overlap(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _rounded_rect(ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w * 0.5, h * 0.5)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -_HALF_PI, 0.0)
    ctx.arc(x + w - r, y + h - r, r, 0.0, _HALF_PI)
    ctx.arc(x + r, y + h - r, r, _HALF_PI, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    ctx.close_path()


def _draw_points(ctx: cairo.Context, points, cx: float, cy: float, r_map: float, s: float) -> None:
    if not points:
        return
    normalized: list[tuple[int, float, float, str, str, float | None]] = []
    for item in points:
        if not isinstance(item, dict):
            continue
        x = _finite(item.get("x"), math.nan)
        y = _finite(item.get("y"), math.nan)
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        kind = str(item.get("kind") or "npc").lower()
        label = item.get("label")
        label_str = str(label) if isinstance(label, str) and label.strip() else ""

        dist = math.hypot(x, y)
        clamped_angle: float | None = None
        if dist > 1.0:
            if kind in ("quest", "exit"):
                scale = 0.96 / dist
                x *= scale
                y *= scale
                clamped_angle = math.atan2(x, -y)
            elif dist <= 1.04:
                scale = 0.95 / dist
                x *= scale
                y *= scale
            else:
                continue
        elif dist > 0.95:
            scale = 0.95 / dist
            x *= scale
            y *= scale

        px = cx + x * r_map
        py = cy + y * r_map
        normalized.append((_KIND_ORDER.get(kind, 1), px, py, kind, label_str, clamped_angle))

    separate_chests(normalized, s, (cx, cy), 12 * s)
    normalized.sort(key=lambda row: row[0])
    label_queue: list[tuple[float, float, str, str]] = []
    icon_boxes: list[tuple[float, float, float, float]] = []

    for _, px, py, kind, label_str, clamped_angle in normalized:
        if kind == "read":
            _draw_icon_read(ctx, px, py, s)
            pad = 4.5 * s
        elif kind == "opened":
            _draw_icon_opened(ctx, px, py, s)
            pad = 6.8 * s
        elif kind == "npc":
            _draw_icon_npc(ctx, px, py, s)
            pad = 6.2 * s
        elif kind == "exit":
            _draw_icon_exit(ctx, px, py, s, clamped_angle)
            pad = 7.4 * s
        elif kind == "chest":
            _draw_icon_chest(ctx, px, py, s)
            pad = 7.2 * s
        elif kind == "quest":
            _draw_icon_quest(ctx, px, py, s, clamped_angle)
            pad = 8.4 * s
        else:
            _draw_icon_npc(ctx, px, py, s)
            pad = 6.2 * s

        icon_boxes.append((px - pad, py - pad, px + pad, py + pad))
        if label_str:
            label_queue.append((px, py, label_str, kind))

    _draw_point_labels(ctx, label_queue, icon_boxes, cx, cy, r_map, s)


def _draw_status_gem(ctx: cairo.Context, x: float, y: float, r: float, live: bool) -> None:
    color = _LIVE_GEM if live else _SAVE_GEM
    glow = cairo.RadialGradient(x, y, r * 0.2, x, y, r * 2.2)
    glow.add_color_stop_rgba(0.0, *color, 0.55)
    glow.add_color_stop_rgba(1.0, *color, 0.0)
    ctx.set_source(glow)
    ctx.arc(x, y, r * 2.2, 0.0, _TAU)
    ctx.fill()

    # Faceted diamond orbal quartz.
    ctx.move_to(x, y - r)
    ctx.line_to(x + r, y)
    ctx.line_to(x, y + r)
    ctx.line_to(x - r, y)
    ctx.close_path()
    ctx.set_source_rgba(*color, 0.98)
    ctx.fill_preserve()
    ctx.set_source_rgba(*_NAVY_DEEP, 0.90)
    ctx.set_line_width(max(0.7, r * 0.24))
    ctx.stroke()

    # Specular glint.
    ctx.set_source_rgba(1.0, 1.0, 0.96, 0.85)
    ctx.arc(x - r * 0.22, y - r * 0.26, r * 0.26, 0.0, _TAU)
    ctx.fill()


def _draw_title_plate(ctx: cairo.Context, title: str, size: float, s: float, live: bool) -> None:
    clean_title = title.strip()
    plate_y = 244.5 * s
    plate_h = 24.5 * s
    mid_y = plate_y + plate_h * 0.5
    cx = size * 0.5

    if not clean_title:
        # Compact bottom orbal status clasp when no area title is supplied.
        badge_text = "实时" if live else "存档点"
        font_px = 9.5 * s
        tw, _ = _measure_text(ctx, badge_text, font_px, bold=True)
        gem_r = 3.4 * s
        bw = tw + gem_r * 2.0 + 22.0 * s
        bh = 19.0 * s
        by = plate_y + (plate_h - bh) * 0.5
        bx = cx - bw * 0.5
        _draw_chamfered_bar(ctx, bx, by, bw, bh, 5.5 * s, s, live)
        _draw_status_gem(ctx, bx + 11.0 * s, by + bh * 0.5, gem_r, live)
        _draw_text_centered(
            ctx,
            badge_text,
            bx + 15.5 * s + tw * 0.5,
            by + bh * 0.5,
            font_px,
            (*(_IVORY if live else _GOLD_LIGHT), 0.94),
            bold=True,
            shadow=True,
        )
        return

    max_w = size - 14.0 * s
    font_px = 11.8 * s
    save_tag = "" if live else "存档"
    tag_font = 8.8 * s
    tag_w = (_measure_text(ctx, save_tag, tag_font, bold=True)[0] + 9.0 * s) if save_tag else 0.0

    # Fit Chinese title cleanly within the bottom plate.
    display = _truncate(clean_title, 11.0 if live else 8.5)
    tw, _ = _measure_text(ctx, display, font_px, bold=True)
    gem_r = 3.8 * s
    inner_need = (
        14.0 * s + gem_r * 2.0 + 7.0 * s + tw + (tag_w + 8.0 * s if save_tag else 0.0) + 14.0 * s
    )
    bw = min(max_w, max(124.0 * s, inner_need))
    bx = cx - bw * 0.5

    _draw_chamfered_bar(ctx, bx, plate_y, bw, plate_h, 7.5 * s, s, live)

    # Left status orbal gem.
    gem_x = bx + 14.0 * s
    _draw_status_gem(ctx, gem_x, mid_y, gem_r, live)

    # Title text centered in remaining bar span.
    left_edge = gem_x + gem_r + 5.0 * s
    right_edge = (bx + bw - tag_w - 11.0 * s) if save_tag else (bx + bw - 13.0 * s)
    title_cx = (left_edge + right_edge) * 0.5
    _draw_text_centered(
        ctx, display, title_cx, mid_y, font_px, (*_IVORY, 0.98), bold=True, shadow=True
    )

    # Subtle save-point tag on right wing when live=False.
    if save_tag:
        pill_w = tag_w
        pill_h = 14.5 * s
        pill_x = bx + bw - pill_w - 9.0 * s
        pill_y = mid_y - pill_h * 0.5
        _rounded_rect(ctx, pill_x, pill_y, pill_w, pill_h, 2.8 * s)
        ctx.set_source_rgba(*_SAVE_GEM, 0.22)
        ctx.fill_preserve()
        ctx.set_source_rgba(*_SAVE_GEM, 0.72)
        ctx.set_line_width(0.85 * s)
        ctx.stroke()
        _draw_text_centered(
            ctx,
            save_tag,
            pill_x + pill_w * 0.5,
            mid_y,
            tag_font,
            (*_GOLD_LIGHT, 0.96),
            bold=True,
            shadow=False,
        )


def _draw_chamfered_bar(
    ctx: cairo.Context,
    x: float,
    y: float,
    w: float,
    h: float,
    wing: float,
    s: float,
    live: bool,
) -> None:
    mid_y = y + h * 0.5

    def trace() -> None:
        ctx.move_to(x + wing, y)
        ctx.line_to(x + w - wing, y)
        ctx.line_to(x + w, mid_y)
        ctx.line_to(x + w - wing, y + h)
        ctx.line_to(x + wing, y + h)
        ctx.line_to(x, mid_y)
        ctx.close_path()

    # Soft drop shadow.
    ctx.save()
    ctx.translate(0.0, 1.4 * s)
    trace()
    ctx.set_source_rgba(0.01, 0.03, 0.07, 0.52)
    ctx.fill()
    ctx.restore()

    # Deep navy gradient fill.
    trace()
    bg = cairo.LinearGradient(x, y, x, y + h)
    bg.add_color_stop_rgba(0.0, *_NAVY_MID, 0.92)
    bg.add_color_stop_rgba(1.0, *_NAVY_DEEP, 0.95)
    ctx.set_source(bg)
    ctx.fill_preserve()

    # Antique-gold outer bevel trim.
    ctx.set_source(_gold_gradient(x + w * 0.5, mid_y, w * 0.5, live))
    ctx.set_line_width(1.35 * s)
    ctx.stroke()

    # Fine ivory inner top highlight.
    ctx.move_to(x + wing + 2.0 * s, y + 1.8 * s)
    ctx.line_to(x + w - wing - 2.0 * s, y + 1.8 * s)
    ctx.set_source_rgba(*_GOLD_LIGHT, 0.28 if live else 0.18)
    ctx.set_line_width(0.75 * s)
    ctx.stroke()


def draw_map(ctx: cairo.Context, size: float = 272, state: dict | None = None) -> None:
    """Render the Trails-inspired orbal minimap HUD into a size x size square at (0, 0)."""
    size_f = _finite(size, _DESIGN_SIZE)
    if size_f <= 0.0:
        return
    data = state if isinstance(state, dict) else {}

    s = size_f / _DESIGN_SIZE
    cx = 136.0 * s
    cy = 123.0 * s
    r_map = 97.5 * s
    r_outer = 108.5 * s
    r_north = 109.0 * s

    heading = _finite(data.get("heading"), 0.0)
    north = _finite(data.get("north"), 0.0)
    live = bool(data.get("live", True))
    title = str(data.get("title") or "")
    walls = data.get("walls")
    paths = data.get("paths")
    points = data.get("points")

    ctx.save()
    ctx.set_operator(cairo.OPERATOR_OVER)

    _draw_backdrop(ctx, cx, cy, r_map, r_outer, s, live)
    _draw_floor(ctx, data.get("floors"), cx, cy, r_map)
    _draw_reticle(ctx, cx, cy, r_map, north, s, live)
    _draw_walls(ctx, walls, cx, cy, r_map, s)
    _draw_paths(ctx, paths, cx, cy, r_map, s, live)
    _draw_bezel(ctx, cx, cy, r_map, r_outer, north, s, live)
    _draw_points(ctx, points, cx, cy, r_map, s)
    _draw_player(ctx, cx, cy, r_map, heading, s, live)
    _draw_north_badge(ctx, cx, cy, r_north, north, s, live)
    _draw_title_plate(ctx, title, size_f, s, live)

    ctx.restore()
