"""Build an index locally, from the same scripts that generated the bubbles."""

import json
import re
from pathlib import Path
from struct import unpack_from

from archive import entries
from install import PATCH_DIR, replace
from npc import READ, functions, prepare_scenes, scene_data, u16, word

# Treasure handlers test their own unopened flag, play the opening sound,
# animate an object and then set the same scenario flag when loot is granted.
OPEN = b"\x22\x2b\0\0\x64\x70"
PREFIX = b"\x09\0\0\0\x08"
START = re.compile(rb"^\x02\x1e(..)(\x08?)\x01..\x01", re.S)


def chest_flag(fn):
    if not fn.startswith(PREFIX):
        return None
    condition = READ.search(fn, 5, 26)
    if not condition or not fn.startswith(OPEN, condition.end()):
        return None
    flag = u16(condition[1], 0)
    if 0x2000 <= flag < 0x3000 and b"\xa2" + word(flag) in fn[condition.end() + len(OPEN) :]:
        return flag
    return None


def trigger(fn):
    # Simple early returns only: never label a generic cutscene, lock or
    # boundary as a quest. Stop tracking a completed one-time event.
    m = START.match(fn)
    if not m or m[2]:
        return
    mark = u16(m[1], 0)
    if not 0x2500 <= mark < 0x3000 or b"\xa2" + m[1] not in fn[m.end() :]:
        return
    yes, no = [], [mark]
    tail = fn[m.end() :]
    while gate := START.match(tail):
        test = u16(gate[1], 0)
        if test >= 0x3000:
            return
        (yes if gate[2] else no).append(test)
        tail = tail[gate.end() :]
    if not tail.startswith(b"\x19\x00"):
        return
    return yes, no


# Interactions which advance a known local objective. Conditions use the
# original game's scenario bits; no progress is stored outside each save.
INTERACTIONS = {
    "e1111": {
        6: ([0x25E2], [0x25E5, 0x25EE]),
        7: ([0x25E2], [0x25E5, 0x25EF]),
        8: ([0x25E2], [0x25E5, 0x25F0]),
        9: ([0x25E2], [0x25E5, 0x25F1]),
        13: ([0x25F2], [0x25E5]),
    },
    "u7000": {2: ([0x2605], [0x2606])},
    "u7002": {9: ([0x2606], [0x2607])},
    "u7003": {7: ([0x2606], [0x2609])},
}


def describe(name, raw, talks):
    code = functions(raw)
    model = raw[10:24].split(b".")[0].split(b"\0")[0].decode("ascii", "replace").lower()
    if not re.fullmatch(r"[a-z0-9_]{1,8}", model):
        model = name
    # Only index callbacks actually patched for this installation. Debug
    # actors with dialogue-like byte strings have no completion bit.
    actors = sorted((a, t.done, t.story) for t in talks if t.done for a in t.actors)
    chests = []
    events = []
    for i in range(u16(raw, 88)):
        start = u16(raw, 86) + 36 * i
        page, index = unpack_from("<HH", raw, start + 30)
        if page or not 2 <= index < len(code):
            continue
        xyz = [v / 1000 for v in unpack_from("<3i", raw, start)]
        flag = chest_flag(code[index])
        if flag:
            chests.append([*xyz, flag])
        elif rule := INTERACTIONS.get(name, {}).get(index):
            events.append([*xyz, *rule])
    for i in range(u16(raw, 84)):
        start = u16(raw, 82) + 32 * i
        page, index = unpack_from("<HH", raw, start + 26)
        if page or not 2 <= index < len(code):
            continue
        if rule := trigger(code[index]):
            bounds = unpack_from("<6i", raw, start)
            if u16(raw, start + 24) & 0x40:
                xyz = [v / 1000 for v in bounds[:3]]
            else:
                xyz = [(v + w) / 2000 for v, w in zip(bounds[:3], bounds[3:])]
            events.append([*xyz, *rule])
    return dict(
        name=name,
        model=model,
        area=u16(raw, 26),
        angle=(u16(raw, 148) % 360 if u16(raw, 66) >= 168 else 0),
        actors=actors,
        chests=chests,
        events=events,
    )


def build_index(game, output):
    index_path = game / PATCH_DIR / "ED6_DT21.dir"
    vanilla = index_path.is_file()
    idx = (index_path if vanilla else game / index_path.name).read_bytes()
    data = (game / "ED6_DT21.dat").read_bytes()
    markers = {}
    if vanilla:
        prepare_scenes(idx, data, markers=markers)
    return write_index(idx, data, markers, output)


def write_index(idx, data, markers, output, overrides=None):
    atlas = {}
    for e in entries(idx):
        if not re.fullmatch(r"[a-z]\d{4}\._sn", e.name):
            continue
        raw = scene_data(e, data, overrides)
        if len(raw) < 100:
            continue
        try:
            atlas[0x210000 + e.index] = describe(e.name[:5], raw, markers.get(e.index, ()))
        except ValueError:
            continue
    if not atlas:
        raise ValueError("No compatible ED6 scenes found")
    replace(output, json.dumps(atlas, separators=(",", ":")).encode())
    return {
        "scenes": len(atlas),
        **{key: sum(len(m[key]) for m in atlas.values()) for key in ("actors", "chests", "events")},
    }


if __name__ == "__main__":
    import sys

    print(build_index(Path(sys.argv[1]), Path(__file__).with_name("atlas.json")))
