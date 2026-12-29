# SPDX-License-Identifier: MIT
"""Original orbal-style fullscreen overview map renderer for pycairo."""

from __future__ import annotations

import math

import cairo

try:
    import map_ui
except ImportError:
    from . import map_ui

__all__ = ["draw_overview"]

_TAU = math.tau
_HALF_PI = math.pi * 0.5

_FLOOR_FILL = (0.31, 0.55, 0.69, 0.34)
_LINK_COLOR = (0.86, 0.75, 0.49, 0.48)
_WALL_CASING = (0.02, 0.04, 0.09, 0.80)
_WALL_CORE = (0.86, 0.83, 0.75, 0.84)
_PATH_GLOW_LIVE = (0.45, 0.78, 0.96, 0.25)
_PATH_CORE_LIVE = (0.76, 0.92, 1.00, 0.88)
_PATH_GLOW_SAVE = (0.76, 0.69, 0.56, 0.22)
_PATH_CORE_SAVE = (0.88, 0.81, 0.68, 0.78)


def _valid_pt(pt: object) -> tuple[float, float] | None:
    try:
        x = map_ui._finite(pt[0], math.nan)
        y = map_ui._finite(pt[1], math.nan)
    except (TypeError, IndexError):
        return None
    if math.isfinite(x) and math.isfinite(y):
        return x, y
    return None


def _compute_bounds(data: dict) -> tuple[float, float, float, float] | None:
    min_x = math.inf
    min_y = math.inf
    max_x = -math.inf
    max_y = -math.inf

    def include(x: float, y: float) -> None:
        nonlocal min_x, min_y, max_x, max_y
        if x < min_x:
            min_x = x
        if y < min_y:
            min_y = y
        if x > max_x:
            max_x = x
        if y > max_y:
            max_y = y

    bounds = data.get("bounds")
    has_bounds = False
    if bounds is not None:
        try:
            bx0 = map_ui._finite(bounds[0], math.nan)
            by0 = map_ui._finite(bounds[1], math.nan)
            bx1 = map_ui._finite(bounds[2], math.nan)
            by1 = map_ui._finite(bounds[3], math.nan)
            if all(math.isfinite(v) for v in (bx0, by0, bx1, by1)):
                include(min(bx0, bx1), min(by0, by1))
                include(max(bx0, bx1), max(by0, by1))
                has_bounds = True
        except (TypeError, IndexError):
            pass

    if not has_bounds:
        for key in ("floors", "walls", "paths", "links"):
            seq = data.get(key)
            if not seq:
                continue
            for item in seq:
                if not item:
                    continue
                for pt in item:
                    v = _valid_pt(pt)
                    if v is not None:
                        include(v[0], v[1])

    # Always expand bounds to keep player and all markers inside the frame.
    player = _valid_pt(data.get("player"))
    if player is not None:
        include(player[0], player[1])

    points = data.get("points")
    if points:
        for item in points:
            if not isinstance(item, dict):
                continue
            x = map_ui._finite(item.get("x"), math.nan)
            y = map_ui._finite(item.get("y"), math.nan)
            if math.isfinite(x) and math.isfinite(y):
                include(x, y)

    if not math.isfinite(min_x):
        return None
    return min_x, min_y, max_x, max_y


def _make_projector(
    bounds: tuple[float, float, float, float] | None,
    vx: float,
    vy: float,
    vw: float,
    vh: float,
) -> tuple[float, float, float, float, float]:
    if bounds is None:
        return 0.0, 0.0, 1.0, vx + vw * 0.5, vy + vh * 0.5
    min_x, min_y, max_x, max_y = bounds
    span_x = max_x - min_x
    span_y = max_y - min_y
    if span_x < 1e-3 and span_y < 1e-3:
        span_x = span_y = 10.0
    else:
        min_span = max(span_x, span_y) * 0.08
        span_x = max(span_x, min_span, 1.0)
        span_y = max(span_y, min_span, 1.0)
    scale = min(vw / span_x, vh / span_y)
    mid_x = (min_x + max_x) * 0.5
    mid_y = (min_y + max_y) * 0.5
    vcx = vx + vw * 0.5
    vcy = vy + vh * 0.5
    return mid_x, mid_y, scale, vcx, vcy


def _trace_chamfered_panel(
    ctx: cairo.Context, x: float, y: float, w: float, h: float, cut: float
) -> None:
    cut = min(cut, w * 0.2, h * 0.2)
    ctx.new_sub_path()
    ctx.move_to(x + cut, y)
    ctx.line_to(x + w - cut, y)
    ctx.line_to(x + w, y + cut)
    ctx.line_to(x + w, y + h - cut)
    ctx.line_to(x + w - cut, y + h)
    ctx.line_to(x + cut, y + h)
    ctx.line_to(x, y + h - cut)
    ctx.line_to(x, y + cut)
    ctx.close_path()


def _draw_panel_frame(
    ctx: cairo.Context,
    px: float,
    py: float,
    pw: float,
    ph: float,
    u: float,
    live: bool,
) -> None:
    cut = 16.0 * u

    # Soft drop shadow hugging the chamfered chart panel.
    ctx.save()
    ctx.translate(0.0, 5.0 * u)
    _trace_chamfered_panel(
        ctx, px - 2.0 * u, py - 2.0 * u, pw + 4.0 * u, ph + 4.0 * u, cut + 2.0 * u
    )
    ctx.set_source_rgba(0.01, 0.02, 0.05, 0.56)
    ctx.fill()
    ctx.restore()

    # Translucent deep Prussian navy glass backdrop (linear gradient for fast software rasterization).
    _trace_chamfered_panel(ctx, px, py, pw, ph, cut)
    bg = cairo.LinearGradient(px, py, px, py + ph)
    if live:
        bg.add_color_stop_rgba(0.0, 0.059, 0.118, 0.224, 0.80)
        bg.add_color_stop_rgba(0.45, 0.047, 0.094, 0.184, 0.83)
        bg.add_color_stop_rgba(1.0, 0.031, 0.063, 0.129, 0.88)
    else:
        bg.add_color_stop_rgba(0.0, 0.067, 0.106, 0.180, 0.82)
        bg.add_color_stop_rgba(0.45, 0.055, 0.086, 0.149, 0.85)
        bg.add_color_stop_rgba(1.0, 0.039, 0.059, 0.106, 0.89)
    ctx.set_source(bg)
    ctx.fill()

    # Subtle orbal cartography grid & hairline astrolabe arcs clipped inside panel.
    ctx.save()
    _trace_chamfered_panel(
        ctx, px + 2.0 * u, py + 2.0 * u, pw - 4.0 * u, ph - 4.0 * u, cut - 1.5 * u
    )
    ctx.clip()

    grid_step = 72.0 * u
    ctx.set_line_width(0.85 * u)
    ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.055 if live else 0.04)
    gx = px + (pw % grid_step) * 0.5
    while gx < px + pw:
        ctx.move_to(gx, py)
        ctx.line_to(gx, py + ph)
        gx += grid_step
    gy = py + (ph % grid_step) * 0.5
    while gy < py + ph:
        ctx.move_to(px, gy)
        ctx.line_to(px + pw, gy)
        gy += grid_step
    ctx.stroke()

    # Faint centered astrolabe rings echoing map_ui's orbal dial.
    cx, cy = px + pw * 0.5, py + ph * 0.5
    ctx.set_line_width(1.0 * u)
    ctx.set_source_rgba(*map_ui._GOLD_MID, 0.075)
    for frac in (0.28, 0.48):
        ctx.arc(cx, cy, min(pw, ph) * frac, 0.0, _TAU)
        ctx.stroke()

    # Inner dark vignette rim for lens depth.
    ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.35)
    ctx.set_line_width(10.0 * u)
    _trace_chamfered_panel(ctx, px, py, pw, ph, cut)
    ctx.stroke()
    ctx.restore()

    # Outer dark halo hairline + antique-gold metallic main trim + fine inner gold hairline.
    gold = map_ui._gold_gradient(px + pw * 0.5, py + ph * 0.5, max(pw, ph) * 0.52, live)
    _trace_chamfered_panel(
        ctx, px - 1.2 * u, py - 1.2 * u, pw + 2.4 * u, ph + 2.4 * u, cut + 0.8 * u
    )
    ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.94)
    ctx.set_line_width(1.8 * u)
    ctx.stroke()

    _trace_chamfered_panel(ctx, px, py, pw, ph, cut)
    ctx.set_source(gold)
    ctx.set_line_width(2.4 * u)
    ctx.stroke()

    inset = 6.5 * u
    _trace_chamfered_panel(
        ctx,
        px + inset,
        py + inset,
        pw - inset * 2.0,
        ph - inset * 2.0,
        max(2.0 * u, cut - inset * 0.65),
    )
    ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.34 if live else 0.24)
    ctx.set_line_width(0.95 * u)
    ctx.stroke()

    # Delicate corner antique-gold filigree rivets on the 4 chamfer diagonals.
    for cx_c, cy_c in (
        (px + cut * 0.68, py + cut * 0.68),
        (px + pw - cut * 0.68, py + cut * 0.68),
        (px + pw - cut * 0.68, py + ph - cut * 0.68),
        (px + cut * 0.68, py + ph - cut * 0.68),
    ):
        dr = 3.2 * u
        ctx.move_to(cx_c, cy_c - dr)
        ctx.line_to(cx_c + dr, cy_c)
        ctx.line_to(cx_c, cy_c + dr)
        ctx.line_to(cx_c - dr, cy_c)
        ctx.close_path()
        ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.95)
        ctx.set_line_width(1.6 * u)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.92 if live else 0.72)
        ctx.fill()


def _draw_compass_rose(ctx: cairo.Context, cx: float, cy: float, u: float, live: bool) -> None:
    r = 22.0 * u
    ctx.save()
    ctx.translate(cx, cy)

    # Recessed medallion disk.
    ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.82)
    ctx.arc(0.0, 0.0, r, 0.0, _TAU)
    ctx.fill_preserve()
    ctx.set_source(map_ui._gold_gradient(0.0, 0.0, r, live))
    ctx.set_line_width(1.45 * u)
    ctx.stroke()

    # Subtle inner ring + cardinal hairlines.
    ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.26)
    ctx.set_line_width(0.8 * u)
    ctx.arc(0.0, 0.0, r * 0.72, 0.0, _TAU)
    ctx.stroke()

    # 4-point compass needle (North points straight up).
    long_r = r * 0.62
    short_r = r * 0.22
    # East / South / West antique-gold needles.
    ctx.move_to(0.0, long_r)
    ctx.line_to(short_r * 0.75, 0.0)
    ctx.line_to(0.0, -long_r * 0.15)
    ctx.line_to(-short_r * 0.75, 0.0)
    ctx.close_path()
    ctx.set_source_rgba(*map_ui._GOLD_DARK, 0.88)
    ctx.fill()

    ctx.move_to(-long_r * 0.85, 0.0)
    ctx.line_to(0.0, short_r * 0.65)
    ctx.line_to(long_r * 0.85, 0.0)
    ctx.line_to(0.0, -short_r * 0.65)
    ctx.close_path()
    ctx.set_source_rgba(*map_ui._GOLD_MID, 0.78)
    ctx.fill()

    # Crimson-gold North spearhead.
    ctx.move_to(0.0, -long_r * 1.06)
    ctx.line_to(short_r * 0.85, 0.0)
    ctx.line_to(0.0, -short_r * 0.25)
    ctx.line_to(-short_r * 0.85, 0.0)
    ctx.close_path()
    ctx.set_source_rgba(0.90, 0.33, 0.24, 0.96) if live else ctx.set_source_rgba(
        *map_ui._GOLD_LIGHT, 0.92
    )
    ctx.fill()

    ctx.set_source_rgba(*map_ui._IVORY, 0.95)
    ctx.arc(0.0, 0.0, 1.8 * u, 0.0, _TAU)
    ctx.fill()

    # Crisp 'N' finial atop the compass rim.
    badge_y = -(r + 1.0 * u)
    badge_r = 8.6 * u
    ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.96)
    ctx.arc(0.0, badge_y, badge_r, 0.0, _TAU)
    ctx.fill_preserve()
    ctx.set_source(map_ui._gold_gradient(0.0, badge_y, badge_r, live))
    ctx.set_line_width(1.35 * u)
    ctx.stroke()
    map_ui._draw_text_centered(
        ctx, "N", 0.0, badge_y + 0.2 * u, 10.5 * u, (*map_ui._IVORY, 0.98), bold=True, shadow=True
    )
    ctx.restore()


def _draw_scale_bar(
    ctx: cairo.Context, x: float, y: float, scale_px_per_m: float, u: float
) -> None:
    if scale_px_per_m <= 1e-4:
        return
    target_px = 96.0 * u
    raw_m = target_px / scale_px_per_m
    exp = math.floor(math.log10(max(raw_m, 1e-3)))
    base = 10.0**exp
    best_m = base
    for mult in (1.0, 2.0, 5.0, 10.0):
        cand = base * mult
        if cand * scale_px_per_m >= 52.0 * u:
            best_m = cand
            break
    bar_w = best_m * scale_px_per_m
    if bar_w < 34.0 * u or bar_w > 180.0 * u:
        return

    tick_h = 5.0 * u
    ctx.save()
    ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.65)
    ctx.set_line_width(1.4 * u)
    ctx.move_to(x, y - tick_h)
    ctx.line_to(x, y)
    ctx.line_to(x + bar_w, y)
    ctx.line_to(x + bar_w, y - tick_h)
    ctx.stroke()

    label = f"{int(round(best_m))} m" if best_m >= 1.0 else f"{best_m:.1f} m"
    map_ui._draw_text_centered(
        ctx,
        label,
        x + bar_w * 0.5,
        y - 12.5 * u,
        12.5 * u,
        (*map_ui._IVORY_SOFT, 0.82),
        bold=False,
        shadow=True,
    )
    ctx.restore()


def _draw_floors(
    ctx: cairo.Context,
    floors,
    mid_x: float,
    mid_y: float,
    scale: float,
    vcx: float,
    vcy: float,
) -> None:
    if not floors:
        return
    ctx.save()
    ctx.set_fill_rule(cairo.FILL_RULE_WINDING)
    has_face = False
    for face in floors:
        if not face or len(face) < 3:
            continue
        pts = []
        ok = True
        for pt in face:
            v = _valid_pt(pt)
            if v is None:
                ok = False
                break
            pts.append(v)
        if not ok:
            continue
        x0, y0 = pts[0]
        ctx.move_to(vcx + (x0 - mid_x) * scale, vcy + (y0 - mid_y) * scale)
        for wx, wy in pts[1:]:
            ctx.line_to(vcx + (wx - mid_x) * scale, vcy + (wy - mid_y) * scale)
        ctx.close_path()
        has_face = True

    if has_face:
        ctx.set_source_rgba(*_FLOOR_FILL)
        ctx.fill()
    ctx.restore()


def _trace_world_polylines(
    ctx: cairo.Context,
    lines,
    mid_x: float,
    mid_y: float,
    scale: float,
    vcx: float,
    vcy: float,
) -> bool:
    if not lines:
        return False
    has_seg = False
    for poly in lines:
        if not poly or len(poly) < 2:
            continue
        started = False
        for pt in poly:
            v = _valid_pt(pt)
            if v is None:
                started = False
                continue
            sx = vcx + (v[0] - mid_x) * scale
            sy = vcy + (v[1] - mid_y) * scale
            if not started:
                ctx.move_to(sx, sy)
                started = True
            else:
                ctx.line_to(sx, sy)
                has_seg = True
    return has_seg


def _draw_links(
    ctx: cairo.Context,
    links,
    mid_x: float,
    mid_y: float,
    scale: float,
    vcx: float,
    vcy: float,
    u: float,
) -> None:
    if not links:
        return
    endpoints: list[tuple[float, float]] = []
    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_dash([6.0 * u, 6.0 * u])
    has_seg = False
    for seg in links:
        if not seg or len(seg) < 2:
            continue
        p0 = _valid_pt(seg[0])
        p1 = _valid_pt(seg[1])
        if p0 is None or p1 is None:
            continue
        sx0 = vcx + (p0[0] - mid_x) * scale
        sy0 = vcy + (p0[1] - mid_y) * scale
        sx1 = vcx + (p1[0] - mid_x) * scale
        sy1 = vcy + (p1[1] - mid_y) * scale
        ctx.move_to(sx0, sy0)
        ctx.line_to(sx1, sy1)
        endpoints.append((sx0, sy0))
        endpoints.append((sx1, sy1))
        has_seg = True

    if has_seg:
        ctx.set_source_rgba(0.02, 0.04, 0.08, 0.45)
        ctx.set_line_width(2.6 * u)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*_LINK_COLOR)
        ctx.set_line_width(1.35 * u)
        ctx.stroke()

    ctx.set_dash([])
    if endpoints:
        ctx.set_line_width(1.1 * u)
        for ex, ey in endpoints:
            ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.85)
            ctx.arc(ex, ey, 3.0 * u, 0.0, _TAU)
            ctx.fill()
            ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.65)
            ctx.arc(ex, ey, 2.4 * u, 0.0, _TAU)
            ctx.stroke()
    ctx.restore()


def _draw_walls(
    ctx: cairo.Context,
    walls,
    mid_x: float,
    mid_y: float,
    scale: float,
    vcx: float,
    vcy: float,
    u: float,
) -> None:
    if not walls:
        return
    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    if _trace_world_polylines(ctx, walls, mid_x, mid_y, scale, vcx, vcy):
        ctx.set_source_rgba(*_WALL_CASING)
        ctx.set_line_width(3.8 * u)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*_WALL_CORE)
        ctx.set_line_width(1.85 * u)
        ctx.stroke()
    ctx.restore()


def _draw_paths(
    ctx: cairo.Context,
    paths,
    mid_x: float,
    mid_y: float,
    scale: float,
    vcx: float,
    vcy: float,
    u: float,
    live: bool,
) -> None:
    if not paths:
        return
    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    if _trace_world_polylines(ctx, paths, mid_x, mid_y, scale, vcx, vcy):
        ctx.set_source_rgba(*(_PATH_GLOW_LIVE if live else _PATH_GLOW_SAVE))
        ctx.set_line_width(5.8 * u)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*(_PATH_CORE_LIVE if live else _PATH_CORE_SAVE))
        ctx.set_line_width(2.2 * u)
        ctx.stroke()
    ctx.restore()


def _draw_overview_player(
    ctx: cairo.Context,
    px: float,
    py: float,
    heading: float,
    u: float,
    live: bool,
) -> None:
    # Prominent orbal locator beacon ring so the player stands out immediately.
    pulse_r = 25.0 * u
    beacon = cairo.RadialGradient(px, py, 3.0 * u, px, py, pulse_r)
    if live:
        beacon.add_color_stop_rgba(0.0, *map_ui._GOLD_LIGHT, 0.36)
        beacon.add_color_stop_rgba(0.65, *map_ui._GOLD_MID, 0.16)
        beacon.add_color_stop_rgba(1.0, *map_ui._GOLD_MID, 0.0)
    else:
        beacon.add_color_stop_rgba(0.0, *map_ui._SAVE_GEM, 0.30)
        beacon.add_color_stop_rgba(1.0, *map_ui._SAVE_GEM, 0.0)
    ctx.set_source(beacon)
    ctx.arc(px, py, pulse_r, 0.0, _TAU)
    ctx.fill()

    ring_r = 18.5 * u
    ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.85)
    ctx.set_line_width(3.2 * u)
    ctx.arc(px, py, ring_r, 0.0, _TAU)
    ctx.stroke()

    ctx.set_source_rgba(*(map_ui._GOLD_LIGHT if live else map_ui._SAVE_GEM), 0.88)
    ctx.set_line_width(1.4 * u)
    ctx.arc(px, py, ring_r, 0.0, _TAU)
    ctx.stroke()

    # Reuse map_ui's original twin-facet player arrow & sight cone.
    map_ui._draw_player(ctx, px, py, 130.0 * u, heading, 1.42 * u, live)


def _draw_overview_labels(
    ctx: cairo.Context,
    labels: list[tuple[float, float, str, str]],
    icon_boxes: list[tuple[float, float, float, float]],
    player_box: tuple[float, float, float, float] | None,
    bounds_rect: tuple[float, float, float, float],
    u: float,
) -> None:
    if not labels:
        return
    bx0, by0, bx1, by1 = bounds_rect
    font_px = 15.2 * u
    placed: list[tuple[float, float, float, float]] = []

    labels.sort(key=lambda item: map_ui._KIND_ORDER.get(item[3], 1), reverse=True)

    for px, py, raw_text, kind in labels:
        text = map_ui._truncate(raw_text.strip(), 10.0)
        if not text:
            continue
        tw, th = map_ui._measure_text(ctx, text, font_px, bold=(kind == "quest"))
        pad_x = 7.5 * u
        pad_y = 3.5 * u
        bw = tw + pad_x * 2.0
        bh = max(th + pad_y * 2.0, 23.0 * u)

        gap_y = bh * 0.5 + 12.5 * u
        gap_x = bw * 0.5 + 13.5 * u
        prefer_below = py < by0 + 48.0 * u
        prefer_left = px > bx1 - 90.0 * u
        candidates = [
            (px, py + gap_y) if prefer_below else (px, py - gap_y),
            (px, py - gap_y) if prefer_below else (px, py + gap_y),
            (px - gap_x, py) if prefer_left else (px + gap_x, py),
            (px + gap_x, py) if prefer_left else (px - gap_x, py),
            (px - gap_x, py + gap_y * 0.7),
            (px + gap_x, py + gap_y * 0.7),
            (px - gap_x, py - gap_y * 0.7),
            (px + gap_x, py - gap_y * 0.7),
        ]

        chosen: tuple[float, float, tuple[float, float, float, float]] | None = None
        for cand_x, cand_y in candidates:
            lx = max(bx0 + bw * 0.5, min(bx1 - bw * 0.5, cand_x))
            ly = max(by0 + bh * 0.5, min(by1 - bh * 0.5, cand_y))
            rect = (lx - bw * 0.5, ly - bh * 0.5, lx + bw * 0.5, ly + bh * 0.5)
            if player_box is not None and map_ui._rects_overlap(rect, player_box):
                continue
            if any(map_ui._rects_overlap(rect, other) for other in placed):
                continue
            if any(map_ui._rects_overlap(rect, ibox) for ibox in icon_boxes):
                continue
            chosen = (lx, ly, rect)
            break

        if chosen is None:
            continue
        lx, ly, rect = chosen
        placed.append(rect)

        rx, ry = lx - bw * 0.5, ly - bh * 0.5
        map_ui._rounded_rect(ctx, rx, ry, bw, bh, 4.2 * u)
        ctx.set_source_rgba(*map_ui._NAVY_DEEP, 0.88)
        ctx.fill_preserve()
        border = (
            (*map_ui._GOLD_LIGHT, 0.78) if kind in ("quest", "chest") else (*map_ui._GOLD_MID, 0.52)
        )
        ctx.set_source_rgba(*border)
        ctx.set_line_width(1.1 * u)
        ctx.stroke()

        map_ui._draw_text_centered(
            ctx,
            text,
            lx,
            ly,
            font_px,
            (*map_ui._IVORY, 0.97),
            bold=(kind == "quest"),
            shadow=False,
        )


def _draw_overview_points(
    ctx: cairo.Context,
    points,
    mid_x: float,
    mid_y: float,
    scale: float,
    vcx: float,
    vcy: float,
    u: float,
    player_xy=None,
) -> tuple[list[tuple[float, float, str, str]], list[tuple[float, float, float, float]]]:
    if not points:
        return [], []

    normalized: list[tuple[int, float, float, str, str]] = []
    for item in points:
        if not isinstance(item, dict):
            continue
        x = map_ui._finite(item.get("x"), math.nan)
        y = map_ui._finite(item.get("y"), math.nan)
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        kind = str(item.get("kind") or "npc").lower()
        label = item.get("label")
        label_str = str(label) if isinstance(label, str) and label.strip() else ""
        sx = vcx + (x - mid_x) * scale
        sy = vcy + (y - mid_y) * scale
        normalized.append((map_ui._KIND_ORDER.get(kind, 1), sx, sy, kind, label_str))

    # Slightly compact icons on very dense maps to prevent clustering.
    icon_s = (1.18 if len(normalized) > 28 else 1.36) * u
    loot_s = 1.55 * u
    map_ui.separate_chests(normalized, loot_s, player_xy, 20 * u)
    normalized.sort(key=lambda row: row[0])

    label_queue: list[tuple[float, float, str, str]] = []
    icon_boxes: list[tuple[float, float, float, float]] = []

    for _, sx, sy, kind, label_str in normalized:
        if kind == "read":
            map_ui._draw_icon_read(ctx, sx, sy, icon_s)
            pad = 5.0 * icon_s
        elif kind == "opened":
            map_ui._draw_icon_opened(ctx, sx, sy, loot_s)
            pad = 7.4 * loot_s
        elif kind == "npc":
            map_ui._draw_icon_npc(ctx, sx, sy, icon_s)
            pad = 6.8 * icon_s
        elif kind == "exit":
            map_ui._draw_icon_exit(ctx, sx, sy, icon_s, None)
            pad = 8.2 * icon_s
        elif kind == "chest":
            map_ui._draw_icon_chest(ctx, sx, sy, loot_s)
            pad = 7.8 * loot_s
        elif kind == "quest":
            map_ui._draw_icon_quest(ctx, sx, sy, icon_s, None)
            pad = 9.2 * icon_s
        else:
            map_ui._draw_icon_npc(ctx, sx, sy, icon_s)
            pad = 6.8 * icon_s

        icon_boxes.append((sx - pad, sy - pad, sx + pad, sy + pad))
        if label_str:
            label_queue.append((sx, sy, label_str, kind))

    return label_queue, icon_boxes


def _draw_header(
    ctx: cairo.Context,
    title: str,
    x: float,
    y: float,
    max_w: float,
    h: float,
    u: float,
    live: bool,
) -> None:
    display = map_ui._truncate(title.strip(), 22.0) if title.strip() else "区域全景图"
    font_px = 24.0 * u
    tw, _ = map_ui._measure_text(ctx, display, font_px, bold=True)

    tag_text = "" if live else "存档点"
    tag_font = 13.5 * u
    tag_w = (
        (map_ui._measure_text(ctx, tag_text, tag_font, bold=True)[0] + 18.0 * u)
        if tag_text
        else 0.0
    )

    gem_r = 7.8 * u
    wing = 15.0 * u
    need_w = (
        wing
        + 14.0 * u
        + gem_r * 2.0
        + 14.0 * u
        + tw
        + (tag_w + 14.0 * u if tag_text else 0.0)
        + wing
        + 16.0 * u
    )
    bw = min(max_w, max(260.0 * u, need_w))
    mid_y = y + h * 0.5

    # Delicate tapered antique-gold filigree extension accent to the right of the header plaque.
    tail_len = min(140.0 * u, max(0.0, max_w - bw - 12.0 * u))
    if tail_len > 24.0 * u:
        grad = cairo.LinearGradient(x + bw, mid_y, x + bw + tail_len, mid_y)
        grad.add_color_stop_rgba(0.0, *map_ui._GOLD_LIGHT, 0.72 if live else 0.50)
        grad.add_color_stop_rgba(1.0, *map_ui._GOLD_MID, 0.0)
        ctx.set_source(grad)
        ctx.set_line_width(1.6 * u)
        ctx.move_to(x + bw + 4.0 * u, mid_y)
        ctx.line_to(x + bw + tail_len, mid_y)
        ctx.stroke()

    map_ui._draw_chamfered_bar(ctx, x, y, bw, h, wing, 1.4 * u, live)
    gem_x = x + wing + 13.0 * u
    map_ui._draw_status_gem(ctx, gem_x, mid_y, gem_r, live)

    left_edge = gem_x + gem_r + 12.0 * u
    right_edge = (x + bw - wing - tag_w - 14.0 * u) if tag_text else (x + bw - wing - 12.0 * u)
    title_cx = (left_edge + right_edge) * 0.5
    map_ui._draw_text_centered(
        ctx, display, title_cx, mid_y, font_px, (*map_ui._IVORY, 0.99), bold=True, shadow=True
    )

    if tag_text:
        pill_h = 23.0 * u
        pill_x = x + bw - wing - tag_w - 4.0 * u
        pill_y = mid_y - pill_h * 0.5
        map_ui._rounded_rect(ctx, pill_x, pill_y, tag_w, pill_h, 4.0 * u)
        ctx.set_source_rgba(*map_ui._SAVE_GEM, 0.24)
        ctx.fill_preserve()
        ctx.set_source_rgba(*map_ui._SAVE_GEM, 0.78)
        ctx.set_line_width(1.1 * u)
        ctx.stroke()
        map_ui._draw_text_centered(
            ctx,
            tag_text,
            pill_x + tag_w * 0.5,
            mid_y,
            tag_font,
            (*map_ui._GOLD_LIGHT, 0.98),
            bold=True,
            shadow=False,
        )


def _draw_legend_item_icon(
    ctx: cairo.Context, kind: str, x: float, y: float, u: float, live: bool
) -> None:
    if kind == "player":
        ctx.set_source_rgba(*(map_ui._GOLD_LIGHT if live else map_ui._SAVE_GEM), 0.78)
        ctx.set_line_width(1.1 * u)
        ctx.arc(x, y, 10.5 * u, 0.0, _TAU)
        ctx.stroke()
        map_ui._draw_player(ctx, x, y + 1.0 * u, 0.0, 0.0, 0.82 * u, live)
    elif kind == "npc":
        map_ui._draw_icon_npc(ctx, x, y, 1.22 * u)
    elif kind == "read":
        map_ui._draw_icon_read(ctx, x, y, 1.36 * u)
    elif kind == "chest":
        map_ui._draw_icon_chest(ctx, x, y, 1.18 * u)
    elif kind == "opened":
        map_ui._draw_icon_opened(ctx, x, y, 1.18 * u)
    elif kind == "quest":
        map_ui._draw_icon_quest(ctx, x, y, 1.10 * u, None)
    elif kind == "exit":
        map_ui._draw_icon_exit(ctx, x, y, 1.18 * u, None)
    elif kind == "link":
        ctx.save()
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_dash([4.5 * u, 3.8 * u])
        ctx.set_source_rgba(*_LINK_COLOR)
        ctx.set_line_width(2.0 * u)
        ctx.move_to(x - 10.0 * u, y)
        ctx.line_to(x + 10.0 * u, y)
        ctx.stroke()
        ctx.restore()


def _draw_footer(
    ctx: cairo.Context,
    x: float,
    y: float,
    w: float,
    h: float,
    hint: str,
    has_links: bool,
    u: float,
    live: bool,
) -> None:
    mid_y = y + h * 0.5
    wing = 12.0 * u

    # Optional right-aligned return key hint pill (never hardcoded).
    hint_clean = hint.strip()
    hint_w = 0.0
    hint_font = 16.5 * u
    if hint_clean:
        hint_disp = map_ui._truncate(hint_clean, 18.0)
        htw, _ = map_ui._measure_text(ctx, hint_disp, hint_font, bold=True)
        hint_w = htw + wing * 2.0 + 40.0 * u
        hx = x + w - hint_w
        map_ui._draw_chamfered_bar(ctx, hx, y, hint_w, h, wing, 1.25 * u, live)
        # Small antique-gold diamond accent on left of hint text.
        dx = hx + wing + 11.0 * u
        dr = 4.2 * u
        ctx.move_to(dx, mid_y - dr)
        ctx.line_to(dx + dr, mid_y)
        ctx.line_to(dx, mid_y + dr)
        ctx.line_to(dx - dr, mid_y)
        ctx.close_path()
        ctx.set_source_rgba(*map_ui._GOLD_LIGHT, 0.92)
        ctx.fill()
        map_ui._draw_text_centered(
            ctx,
            hint_disp,
            dx + dr + 11.0 * u + htw * 0.5,
            mid_y,
            hint_font,
            (*map_ui._IVORY, 0.97),
            bold=True,
            shadow=True,
        )

    # Compact horizontal legend bar on the left.
    items: list[tuple[str, str]] = [
        ("player", "玩家"),
        ("npc", "对话"),
        ("read", "已读"),
        ("chest", "未开"),
        ("opened", "已开"),
        ("quest", "事件"),
        ("exit", "出口"),
    ]
    if has_links:
        items.append(("link", "连通"))

    font_px = 16.0 * u
    measured: list[tuple[str, str, float]] = []
    icon_slot = 24.0 * u
    gap_icon_text = 6.0 * u
    for kind, text in items:
        tw, _ = map_ui._measure_text(ctx, text, font_px, bold=False)
        measured.append((kind, text, tw))

    avail_w = w - (hint_w + 18.0 * u if hint_w > 0.0 else 0.0)
    item_gap = 20.0 * u
    content_w = sum(icon_slot + gap_icon_text + tw for _, _, tw in measured) + item_gap * (
        len(measured) - 1
    )
    pad_x = wing + 14.0 * u
    if content_w + pad_x * 2.0 > avail_w and len(measured) > 1:
        item_gap = max(
            8.0 * u,
            (avail_w - pad_x * 2.0 - sum(icon_slot + gap_icon_text + tw for _, _, tw in measured))
            / (len(measured) - 1),
        )
        content_w = sum(icon_slot + gap_icon_text + tw for _, _, tw in measured) + item_gap * (
            len(measured) - 1
        )

    legend_w = min(avail_w, content_w + pad_x * 2.0)
    map_ui._draw_chamfered_bar(ctx, x, y, legend_w, h, wing, 1.2 * u, live)

    cursor = x + (legend_w - content_w) * 0.5
    for idx, (kind, text, tw) in enumerate(measured):
        ix = cursor + icon_slot * 0.5
        _draw_legend_item_icon(ctx, kind, ix, mid_y, u, live)
        tx = cursor + icon_slot + gap_icon_text + tw * 0.5
        map_ui._draw_text_centered(
            ctx, text, tx, mid_y, font_px, (*map_ui._IVORY, 0.94), bold=False, shadow=True
        )
        cursor += icon_slot + gap_icon_text + tw + item_gap
        if idx < len(measured) - 1 and item_gap >= 14.0 * u:
            sep_x = cursor - item_gap * 0.5
            ctx.set_source_rgba(*map_ui._GOLD_MID, 0.25)
            ctx.set_line_width(1.0 * u)
            ctx.move_to(sep_x, mid_y - 7.0 * u)
            ctx.line_to(sep_x, mid_y + 7.0 * u)
            ctx.stroke()


def draw_overview(
    ctx: cairo.Context, width: float, height: float, state: dict | None = None
) -> None:
    """Render the Trails-inspired fullscreen orbal overview map into (0, 0, width, height)."""
    w = map_ui._finite(width, 0.0)
    h = map_ui._finite(height, 0.0)
    if w <= 0.0 or h <= 0.0:
        return
    data = state if isinstance(state, dict) else {}

    z = w / 1920.0
    u = min(w / 1920.0, h / 1080.0)
    live = bool(data.get("live", True))
    title = str(data.get("title") or "")
    hint = str(data.get("hint") or "")

    # Reserve ~300x135 (scaled by width/1920) in the top-right corner for the turbo icon.
    turbo_w = 310.0 * z
    turbo_h = 138.0 * z

    margin_x = 52.0 * u
    panel_y = max(turbo_h + 6.0 * u, 118.0 * u)
    footer_h = 52.0 * u
    footer_gap = 16.0 * u
    bottom_margin = 24.0 * u

    panel_x = margin_x
    panel_w = max(120.0 * u, w - margin_x * 2.0)
    panel_h = max(120.0 * u, h - panel_y - footer_gap - footer_h - bottom_margin)

    header_h = 56.0 * u
    header_y = max(16.0 * u, panel_y - header_h - 18.0 * u)
    header_max_w = max(180.0 * u, w - margin_x - turbo_w - 24.0 * u)

    # Inner aspect-preserving viewport with generous padding so edge icons/labels stay unclipped.
    pad_x = min(panel_w * 0.14, 78.0 * u)
    pad_y = min(panel_h * 0.14, 62.0 * u)
    vp_x = panel_x + pad_x
    vp_y = panel_y + pad_y
    vp_w = max(32.0, panel_w - pad_x * 2.0)
    vp_h = max(32.0, panel_h - pad_y * 2.0)

    bounds = _compute_bounds(data)
    mid_x, mid_y, scale, vcx, vcy = _make_projector(bounds, vp_x, vp_y, vp_w, vp_h)

    floors = data.get("floors")
    walls = data.get("walls")
    links = data.get("links")
    paths = data.get("paths")
    points = data.get("points")
    player = _valid_pt(data.get("player"))
    heading = map_ui._finite(data.get("heading"), 0.0)

    ctx.save()
    ctx.set_operator(cairo.OPERATOR_OVER)

    _draw_header(ctx, title, panel_x, header_y, header_max_w, header_h, u, live)
    _draw_panel_frame(ctx, panel_x, panel_y, panel_w, panel_h, u, live)

    # Clip map geometry cleanly inside the inner antique-gold border.
    ctx.save()
    inset = 8.0 * u
    _trace_chamfered_panel(
        ctx,
        panel_x + inset,
        panel_y + inset,
        panel_w - inset * 2.0,
        panel_h - inset * 2.0,
        max(2.0 * u, 16.0 * u - inset * 0.65),
    )
    ctx.clip()

    _draw_floors(ctx, floors, mid_x, mid_y, scale, vcx, vcy)
    _draw_links(ctx, links, mid_x, mid_y, scale, vcx, vcy, u)
    _draw_walls(ctx, walls, mid_x, mid_y, scale, vcx, vcy, u)
    _draw_paths(ctx, paths, mid_x, mid_y, scale, vcx, vcy, u, live)

    player_xy = (
        None
        if player is None
        else (vcx + (player[0] - mid_x) * scale, vcy + (player[1] - mid_y) * scale)
    )
    label_queue, icon_boxes = _draw_overview_points(
        ctx, points, mid_x, mid_y, scale, vcx, vcy, u, player_xy
    )

    player_box: tuple[float, float, float, float] | None = None
    if player is not None:
        psx = vcx + (player[0] - mid_x) * scale
        psy = vcy + (player[1] - mid_y) * scale
        _draw_overview_player(ctx, psx, psy, heading, u, live)
        p_pad = 24.0 * u
        player_box = (psx - p_pad, psy - p_pad, psx + p_pad, psy + p_pad)

    # Compass rose & scale bar sit cleanly in panel corners (away from top-right turbo reserve).
    compass_x = panel_x + panel_w - 42.0 * u
    compass_y = panel_y + 44.0 * u
    _draw_compass_rose(ctx, compass_x, compass_y, u, live)
    icon_boxes.append(
        (compass_x - 28.0 * u, compass_y - 34.0 * u, compass_x + 28.0 * u, compass_y + 28.0 * u)
    )

    if bounds is not None:
        _draw_scale_bar(ctx, panel_x + 26.0 * u, panel_y + panel_h - 22.0 * u, scale, u)

    label_bounds = (
        panel_x + 18.0 * u,
        panel_y + 18.0 * u,
        panel_x + panel_w - 18.0 * u,
        panel_y + panel_h - 18.0 * u,
    )
    _draw_overview_labels(ctx, label_queue, icon_boxes, player_box, label_bounds, u)
    ctx.restore()

    has_links = bool(links) and any(seg and len(seg) >= 2 for seg in links)
    footer_y = panel_y + panel_h + footer_gap
    _draw_footer(ctx, panel_x, footer_y, panel_w, footer_h, hint, has_links, u, live)

    ctx.restore()
