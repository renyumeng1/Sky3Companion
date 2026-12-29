"""Run on the handheld. Render each indexed scene using locally installed terrain."""

import math
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

import cairo

from map_ui import draw_map
from navigation import Navigator
from overview_ui import draw_overview
from runtime import Frame


def pose(floor):
    if floor.surfaces:

        def area(tri):
            a, b, c = tri
            return abs((a[0] - c[0]) * (b[2] - c[2]) - (b[0] - c[0]) * (a[2] - c[2]))

        return tuple(sum(v) / 3 for v in zip(*max(floor.surfaces, key=area)))
    if floor.landings:
        d = next(iter(floor.landings.values()))
        return d.x, d.y, d.z
    return 0.0, 0.0, 0.0


def render(nav, scene, entry, stats):
    floor = nav.terrain.load(entry["model"])
    pos = pose(floor)
    frame = Frame(
        1,
        scene,
        0,
        0x3008151,
        0,
        0.0,
        0.0,
        (0,) * 24,
        ((0x4501, *pos),) + ((128, 0, 0, 0),) * 127,
        bytes(1536),
    )
    if not frame.field:
        raise AssertionError("invalid test pose")
    for opened in (False, True):
        bits = bytearray(1536)
        if opened:
            for x, y, z, flag in entry["chests"]:
                bits[flag // 8] |= 1 << (flag % 8)
        f = replace(frame, flags=bytes(bits))
        local = nav.draw_state(f)
        overview = nav.overview(f)
        if (
            not local
            or not overview
            or not all(math.isfinite(v) and abs(v) < 10000 for v in overview["bounds"])
        ):
            raise AssertionError("invalid geometry")
        actual = [p["kind"] for p in overview["points"] if p["kind"] in ("opened", "chest")]
        if actual != ["opened" if opened else "chest"] * len(entry["chests"]):
            raise AssertionError("inconsistent treasure state")
        if not opened or actual:
            draw_overview(
                cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1280, 800)),
                1280,
                800,
                overview,
            )
            draw_map(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 290, 290)), 290, local)
    if not all(done for _, done, _ in entry["actors"]):
        raise AssertionError("untracked speaker")
    for x, y, z, flag in entry["chests"]:
        player = ((0x4501, x, y, z),) + frame.actors[1:]
        at_box = replace(frame, actors=player, flags=bytes(bits))
        if not any(
            p["kind"] == "opened" and math.hypot(p["x"], p["y"]) < 0.01
            for p in nav.draw_state(at_box)["points"]
        ):
            raise AssertionError(f"missing local chest {flag}")
    stats["scenes"] += 1
    stats["terrain" if entry["model"] + "._ct" in nav.terrain.ct.items else "fallback"] += 1
    for name in ("actors", "chests", "events"):
        stats[name] += len(entry[name])


def main():
    nav = Navigator(index=Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    stats = Counter()
    failed = []
    for key, entry in nav.atlas.items():
        try:
            render(nav, key, entry, stats)
        except Exception as exc:
            failed.append(entry["name"])
            print(entry["name"], type(exc).__name__, exc, flush=True)
        if stats["scenes"] % 100 == 0:
            print(stats["scenes"], flush=True)
    print(dict(stats), "errors", len(failed))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
