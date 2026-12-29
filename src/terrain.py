"""Project the player's installed ED6 collision mesh and real transfer zones."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, isfinite
from struct import unpack_from

from archive import entries, unpack

# Each CT node has an AABB and 12 bounding faces. Only leaf polygons
# describe real surfaces. Shared leaves often store the same face twice.
NODE = 4 + 24 + 12 * 104
GRID = 1.25


def triangles(raw):
    pos = 0
    left = 1
    seen = set()
    while left:
        if pos + NODE > len(raw):
            raise ValueError("Truncated CT tree")
        kind = unpack_from("<I", raw, pos)[0]
        pos += NODE
        left -= 1
        if kind == 0:
            continue
        if kind == 1:
            left += 8
            continue
        if kind != 2 or pos + 4 > len(raw):
            raise ValueError("Unsupported CT node")
        count = unpack_from("<I", raw, pos)[0]
        pos += 4
        if count > (len(raw) - pos) // 104:
            raise ValueError("Invalid CT leaf size")
        for _ in range(count):
            face = unpack_from("<12f", raw, pos)
            pos += 104
            if face in seen:
                continue
            seen.add(face)
            if all(isfinite(v) and abs(v) < 5000 for v in face):
                yield face[0:3], face[3:6], face[6:9], face[9:]
    if pos != len(raw):
        raise ValueError("Unexpected CT trailer")


def grid_cells(triangle, grid=GRID):
    # Scan a coarse grid for connectivity only. Use the actual vectors for
    # display so the map does not look pixelated, even when zoomed in.
    pts = [(x * grid, z * grid) for x, _, z in triangle]
    edges = tuple(zip(pts, pts[1:] + pts[:1]))
    za, zb = min(z for _, z in pts), max(z for _, z in pts)
    if zb - za > 1200 or max(x for x, _ in pts) - min(x for x, _ in pts) > 1200:
        return
    for row in range(ceil(za), ceil(zb)):
        xs = [
            a + (row - b) * (c - a) / (d - b)
            for (a, b), (c, d) in edges
            if min(b, d) <= row < max(b, d)
        ]
        if len(xs) == 2:
            for column in range(ceil(min(xs)), ceil(max(xs))):
                yield column, row


def regions(cells):
    ids = {}
    area = 0
    while cells:
        area += 1
        root = cells.pop()
        ids[root] = area
        q = [root]
        while q:
            x, z = q.pop()
            for t in ((x - 1, z), (x + 1, z), (x, z + 1), (x, z - 1)):
                if t in cells:
                    cells.remove(t)
                    ids[t] = area
                    q.append(t)
    return ids


@dataclass(frozen=True)
class Door:
    x: float
    y: float
    z: float
    target: int
    entry: int
    number: int


def doors(raw):
    if len(raw) < 2 or (len(raw) - 2) % 144 or len(raw) < 2 + 144 * unpack_from("<H", raw)[0]:
        raise ValueError("Invalid EN file")
    # Some towns retain unused entries past their declared exit count.
    for n in range(unpack_from("<H", raw)[0]):
        offset = 2 + n * 144
        dest, index = unpack_from("<IH", raw, offset + 92)
        x, y, z = unpack_from("<3f", raw, offset + 40)
        if all(isfinite(v) and abs(v) < 5000 for v in (x, y, z)):
            yield Door(x, y, z, dest, index, n)


class Floor:
    def __init__(self, ct=None, en=None):
        cells = set()
        self.surfaces = []
        self.walls = []
        landings = list(doors(en)) if en else []
        self.landings = {p.number: p for p in landings}
        self.doors = [p for p in landings if p.target >> 16 == 0x21]
        walls = set()
        self.grid = GRID
        if ct and len(ct) >= 28:
            x0, _, z0, x1, _, z1 = unpack_from("<6f", ct, 4)
            # Bound raster work on wide backgrounds. Vectors stay full size.
            self.grid = min(GRID, 450 / max(1, x1 - x0, z1 - z0))
        for a, b, c, normal in triangles(ct) if ct else ():
            if normal[1] >= 0.55:
                cells.update(grid_cells((a, b, c), self.grid))
                if len(cells) > 450000:
                    raise ValueError("Floor too large")
                self.surfaces.append((a, b, c))
            elif abs(normal[1]) < 0.18:
                # Collapse the two triangles of each vertical surface.
                v = (a, b, c)
                low, high = min(x[1] for x in v), max(x[1] for x in v)
                if high - low < 0.3:
                    continue
                ends = [(x, z) for x, _, z in v]
                p, q = max(
                    ((ends[i - 1], ends[i]) for i in range(3)),
                    key=lambda t: (t[0][0] - t[1][0]) ** 2 + (t[0][1] - t[1][1]) ** 2,
                )
                if (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 < 0.01:
                    continue
                key = tuple(round(n, 2) for n in (*min(p, q), *max(p, q), low, high))
                if key not in walls:
                    walls.add(key)
                    self.walls.append((p, q, low, high))
        self.cells = regions(cells)
        self.floor_parts = defaultdict(list)
        self.wall_parts = defaultdict(list)
        for v in self.surfaces:
            x, y, z = (sum(k) / 3 for k in zip(*v))
            self.floor_parts[self.room(x, z)].append((x, y, z, tuple((a, c) for a, _, c in v)))
        for p, q, lo, hi in self.walls:
            x, z = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
            self.wall_parts[self.room(x, z)].append((x, z, lo, hi, p, q))
        self.by_door = {d.number: self.room(d.x, d.z) for d in landings}

    def room(self, x, z):
        if not self.cells:
            return 0
        a, b = round(x * self.grid), round(z * self.grid)
        if (a, b) in self.cells:
            return self.cells[a, b]
        for u, v in NEAR:
            part = self.cells.get((a + u, b + v))
            if part:
                return part
        return 0

    def nearby(self, player, radius, project):
        x, y, z = player
        part = self.room(x, z)
        floors = []
        walls = []
        # Restrict to this room. Large maps can have several physically
        # disconnected interiors sitting very close in world space.
        for group, items in self.floor_parts.items():
            if part and group not in (part, 0):
                continue
            for a, h, b, pts in items:
                if abs(h - y) > 5:
                    continue
                if (abs(a - x) > radius + 8 or abs(b - z) > radius + 8) and (
                    min(p[0] for p in pts) > x + radius
                    or max(p[0] for p in pts) < x - radius
                    or min(p[1] for p in pts) > z + radius
                    or max(p[1] for p in pts) < z - radius
                ):
                    continue
                floors.append(tuple(project(*p) for p in pts))
        for group, items in self.wall_parts.items():
            if part and group not in (part, 0):
                continue
            for a, b, low, high, p, q in items:
                if high < y + 0.12 or low > y + 3.8:
                    continue
                if (
                    min(p[0], q[0]) > x + radius
                    or max(p[0], q[0]) < x - radius
                    or min(p[1], q[1]) > z + radius
                    or max(p[1], q[1]) < z - radius
                ):
                    continue
                walls.append((project(*p), project(*q)))
        return floors, walls


NEAR = sorted(
    ((i, j) for i in range(-4, 5) for j in range(-4, 5) if 0 < i * i + j * j <= 16),
    key=lambda p: p[0] ** 2 + p[1] ** 2,
)


class Archive:
    def __init__(self, game, number):
        base = game / ("ED6_DT" + number)
        self.items = {e.name: e for e in entries(base.with_suffix(".dir").read_bytes())}
        self.path = base.with_suffix(".dat")

    def extract(self, key):
        item = self.items.get(key)
        if not item:
            return None
        if item.size > 24 * 1024 * 1024:
            raise ValueError("Excessive item size")
        with self.path.open("rb") as f:
            f.seek(item.offset)
            return unpack(f.read(item.size), 32 * 1024 * 1024)


class Terrain:
    def __init__(self, game):
        self.ct = Archive(game, "2B")
        self.en = Archive(game, "32")

    @lru_cache(maxsize=3)
    def load(self, name):
        en = self.en.extract(name + "._en")
        ct = self.ct.extract(name + "._ct")
        return Floor(ct, en)
