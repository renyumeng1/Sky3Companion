"""One frame of player-centred, camera-relative map data."""

import json
from collections import deque
from math import cos, hypot, isfinite, radians, sin

from runtime import ROOT, game_folder
from terrain import Floor, Terrain

AREAS = {
    210: "隐者庭园",
    220: "翡翠回廊",
    221: "第二星层",
    222: "第三星层",
    223: "第五星层",
    224: "第七星层",
    225: "幻影城",
}
PLACES = {
    "e1100": "飞行客船 · 甲板",
    "e1110": "飞行客船 · 舱内",
    "e1111": "飞行客船 · 前舱",
    "m7000": "翡翠回廊 · 入口",
}
SHIP = {"e1100", "e1110", "e1111"}


def title(scene, floor, room):
    name = scene["name"]
    if name == "e1110":
        for number, text in (
            (0, "宴会厅"),
            (1, "客房走廊"),
            (2, "楼梯间"),
            (6, "甲板入口"),
            (13, "客房"),
            (14, "客房"),
            (15, "客房"),
            (16, "客房"),
            (17, "客房"),
        ):
            if room and room == floor.by_door.get(number):
                return "飞行客船 · " + text
    if name == "e1111" and room and room == floor.by_door.get(2):
        return "飞行客船 · 办公室"
    if name in PLACES:
        return PLACES[name]
    return AREAS.get(scene["area"], "")


def objective(frame, scene):
    for x, y, z, needs, done in scene["events"]:
        if all(frame.flag(n) for n in needs) and not any(frame.flag(n) for n in done):
            yield x, y, z


def transform(origin, yaw, radius):
    x, _, z = origin
    c, s = cos(yaw) / radius, sin(yaw) / radius

    def xy(a, b):
        return ((a - x) * c - (b - z) * s, -(a - x) * s - (b - z) * c)

    return xy


def read(frame, done, story):
    return bool(
        done
        and frame.flag(done)
        and all(frame.flag(n) == frame.flag(memory) for n, memory in story)
    )


def progress_points(frame, scene, floor):
    """Both views consume exactly the same live speaker and treasure state."""
    for actor, done, story in scene["actors"]:
        if not done or not 0 <= actor < len(frame.actors):
            continue
        status, x, y, z = frame.actors[actor]
        if status & 0xC0 or not status or not (x or y or z):
            continue
        if not all(isfinite(v) and abs(v) < 5000 for v in (x, y, z)):
            continue
        if floor.cells and not floor.room(x, z):
            continue
        yield x, y, z, "read" if read(frame, done, story) else "npc"
    for x, y, z, flag in scene["chests"]:
        yield x, y, z, "opened" if frame.flag(flag) else "chest"


class Navigator:
    def __init__(self, game=None, index=None):
        self.atlas = {
            int(k): v for k, v in json.loads((index or ROOT / "atlas.json").read_bytes()).items()
        }
        self.terrain = Terrain(game or game_folder())
        self.trace = deque(maxlen=120)
        self.place = None
        self.failure = set()

    def floor(self, scene):
        key = self.atlas[scene]["model"]
        if key not in self.failure:
            try:
                return self.terrain.load(key)
            except (ValueError, OSError) as exc:
                print("Terrain:", key, exc, flush=True)
                self.failure.add(key)
        return Floor()

    def guide(self, frame, room):
        # Avoid spoilers. Route only to an active event in the same scene,
        # or another cabin of the ship. Each door carries its destination
        # scene AND entrance number; use both to choose the correct room.
        sid = frame.scene
        ship = self.atlas[sid]["name"] in SHIP
        goals = {}
        for key, scene in self.atlas.items():
            if key != sid and not (ship and scene["name"] in SHIP):
                continue
            for x, y, z in objective(frame, scene):
                goal = (key, self.floor(key).room(x, z))
                goals.setdefault(goal, []).append((x, y, z))
        if not goals or (sid, room) in goals:
            return
        q = deque([((sid, room), None)])
        seen = {(sid, room)}
        while q:
            (src, area), first = q.popleft()
            if (src, area) in goals:
                return first
            terrain = self.floor(src)
            doors = sorted(
                terrain.doors, key=lambda d: hypot(d.x - frame.player[0], d.z - frame.player[2])
            )
            for d in doors:
                if terrain.by_door[d.number] != area or d.target not in self.atlas:
                    continue
                if d.target != sid and not (ship and self.atlas[d.target]["name"] in SHIP):
                    continue
                landing = self.floor(d.target).by_door.get(d.entry)
                if not landing or (d.target, landing) in seen:
                    continue
                seen.add((d.target, landing))
                q.append(((d.target, landing), first or d))

    def draw_state(self, frame, radius=18, north_up=False):
        if not frame or not frame.field or frame.scene not in self.atlas:
            return None
        scene = self.atlas[frame.scene]
        x, y, z = frame.player
        floor = self.floor(frame.scene)
        room = floor.room(x, z)
        place = (frame.scene, room)
        if self.place != place or (
            self.trace and hypot(self.trace[-1][0] - x, self.trace[-1][1] - z) > 4
        ):
            self.trace.clear()
            self.place = place
        if not self.trace or hypot(self.trace[-1][0] - x, self.trace[-1][1] - z) >= 0.45:
            self.trace.append((x, z))
        angle = 0 if north_up else radians(scene.get("angle", 45))
        project = transform(frame.player, angle, max(8, min(radius, 65)))
        floors, walls = floor.nearby(frame.player, radius, project)
        points = []

        def add(a, h, b, kind, label="", force=False):
            if not all(isfinite(v) and abs(v) < 5000 for v in (a, h, b)):
                return
            if not force:
                if abs(h - y) > 5.5 or room and floor.room(a, b) not in (0, room):
                    return
            dx, dy = project(a, b)
            dist = hypot(dx, dy)
            if dist > 1.04 and kind not in ("exit", "quest"):
                return
            if kind == "exit" and (not room and dist > 1.2 or dist > 3.6):
                return
            points.append(dict(x=dx, y=dy, kind=kind, label=label))

        for point in progress_points(frame, scene, floor):
            add(*point)
        for a, h, b in objective(frame, scene):
            if floor.room(a, b) == room:
                add(a, h, b, "quest", "", True)
        guide = self.guide(frame, room)
        for door in floor.doors:
            if room and floor.by_door[door.number] != room:
                continue
            dest = self.atlas.get(door.target, {})
            label = ""
            if scene["name"] in SHIP and door.target != frame.scene:
                label = {"e1100": "甲板", "e1110": "客舱", "e1111": "前舱"}.get(
                    dest.get("name"), ""
                )
            target = door == guide
            add(door.x, door.y, door.z, "quest" if target else "exit", label, True)
        # Prevent near-collinear exits at the rim from producing a solid ring.
        filtered = []
        for p in sorted(points, key=lambda p: (p["kind"] != "quest", hypot(p["x"], p["y"]))):
            length = max(1, hypot(p["x"], p["y"]))
            if p["kind"] == "exit" and any(
                q["kind"] in ("exit", "quest")
                and hypot(
                    q["x"] / max(1, hypot(q["x"], q["y"])) - p["x"] / length,
                    q["y"] / max(1, hypot(q["x"], q["y"])) - p["y"] / length,
                )
                < 0.13
                for q in filtered
            ):
                continue
            filtered.append(p)
        return dict(
            points=filtered,
            paths=[[project(a, b) for a, b in self.trace]],
            walls=walls,
            floors=floors,
            title=title(scene, floor, room),
            live=True,
            north=-angle,
            heading=radians(frame.facing) - angle,
        )

    def overview(self, frame, hint="轻按 RB 收起"):
        if not frame or not frame.field or frame.scene not in self.atlas:
            return
        scene = self.atlas[frame.scene]
        floor = self.floor(frame.scene)
        px, _, pz = frame.player
        room = floor.room(px, pz)
        if self.place != (frame.scene, room) or (
            self.trace and hypot(self.trace[-1][0] - px, self.trace[-1][1] - pz) > 4
        ):
            self.trace.clear()
            self.place = (frame.scene, room)
        if not self.trace or hypot(self.trace[-1][0] - px, self.trace[-1][1] - pz) >= 0.45:
            self.trace.append((px, pz))

        def at(x, z):
            return (x, -z)

        points = []

        def add(x, z, kind, label=""):
            if all(isfinite(k) and abs(k) < 5000 for k in (x, z)):
                points.append({"kind": kind, "x": x, "y": -z, "label": label})

        for x, _, z, kind in progress_points(frame, scene, floor):
            add(x, z, kind)
        for x, y, z in objective(frame, scene):
            add(x, z, "quest")
        guide = self.guide(frame, room)
        links = []
        seen = set()
        for d in floor.doors:
            label = ""
            if d.target == frame.scene:
                dest = floor.landings.get(d.entry)
                key = tuple(sorted((d.entry, d.number)))
                if dest and key not in seen and d.number != d.entry:
                    link = [at(d.x, d.z), at(dest.x, dest.z)]
                    if hypot(d.x - dest.x, d.z - dest.z) > 2:
                        links.append(link)
                    seen.add(key)
            else:
                dest = self.atlas.get(d.target, {})
                label = {"e1100": "甲板", "e1110": "客舱", "e1111": "前舱"}.get(
                    dest.get("name"), ""
                )
            add(d.x, d.z, "quest" if d == guide else "exit", label)
        floors = [tuple(at(x, z) for x, y, z in tri) for tri in floor.surfaces]
        walls = [(at(*a), at(*b)) for a, b, _, _ in floor.walls]
        all_xy = (
            [at(px, pz)] + [p for tri in floors for p in tri] + [p for edge in walls for p in edge]
        )
        all_xy.extend((p["x"], p["y"]) for p in points)
        xs, ys = zip(*all_xy)
        bounds = (min(xs), min(ys), max(xs), max(ys))
        return dict(
            player=at(px, pz),
            heading=radians(frame.facing),
            points=points,
            floors=floors,
            walls=walls,
            paths=[[at(x, z) for x, z in self.trace]],
            links=links,
            bounds=bounds,
            live=True,
            hint=hint,
            title=title(scene, floor, room),
        )
