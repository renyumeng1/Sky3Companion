"""Emit native scene events for the PC version of Trails in the Sky the 3rd.

A save can remember an NPC's original talk function number. Keep those numbers
stable and wrap each one via the scene's function directory. No story flags,
save bytes, or original dialogue instructions are changed.
"""

import re
import struct
from collections import Counter
from dataclasses import dataclass, replace

from archive import encode, entries, unpack
from art import BUBBLE

END = b"\x01"
FIRST_NPC = 16
TALK_START = 0x52
TALK_END = 0x53


def word(value):
    if not 0 <= value <= 65535:
        raise ValueError("Scene offset out of range")
    return struct.pack("<H", value)


def u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def call(page, index):
    return b"\x05" + bytes([page]) + word(index)


def mark(actor):
    # Zero repeat count is the native loop mode. A long timed effect does not
    # respond to a close request promptly in all versions.
    return struct.pack("<BHiiBBIB", 0x62, actor, 0, 2100, BUBBLE, BUBBLE, 180, 0)


def clear(actor):
    return b"\x63" + word(actor)


@dataclass(frozen=True)
class Talk:
    actor: int
    page: int
    index: int
    flags: tuple[int, ...]
    done: int = 0
    story: tuple[tuple[int, int], ...] = ()
    peers: tuple[int, ...] = ()
    samples: tuple[int, ...] = ()
    migration: int = 0
    visibility: tuple[bytes, ...] = ()

    @property
    def actors(self):
        return (self.actor, *self.peers)

    def show(self, address):
        data = b""
        for actor, gate in zip(
            self.actors, self.visibility or (b"",) * len(self.actors), strict=True
        ):
            if gate:
                data += conditional(address + len(data), gate, mark(actor), b"")
            else:
                data += mark(actor)
        return data

    def hide(self):
        return b"".join(clear(actor) for actor in self.actors)


def flag_test(n):
    return b"\x1e" + word(n)


def conditional(address, expr, yes, no):
    jump = b"\x02" + expr + END
    return jump + word(address + len(jump) + 2 + len(yes)) + yes + no


# Read only the story and chapter tests around an actor's visibility changes
# in the original scene setup. Emote does not check CharFlags: showing one
# on an invisible actor leaves it floating in front of the scenery.
CHAPTER = re.compile(rb"\x02\x20\x42\x00....\x02\x01..", re.S)
VISIBILITY = re.compile(rb"([\x9a\x9b])(.\x00)([\x40\x80\xc0])\x00", re.S)


def combine(terms, op):
    parts = iter(terms)
    result = next(parts, b"")
    for part in parts:
        result += part + op
    return result


def visibility_tests(raw, setup, actors):
    base = u16(raw, 92)
    scopes = []
    for pattern in (READ, CHAPTER):
        for m in pattern.finditer(setup):
            end = u16(setup, m.end() - 2) - base
            if not m.end() < end <= len(setup):
                continue
            expr = m[0][1:-3]
            if pattern is READ and u16(expr, 1) >= 0x3000:
                continue
            scopes.append((m.end(), end, expr))
            if setup[end - 3] == 3:
                after = u16(setup, end - 2) - base
                if end < after <= len(setup):
                    scopes.append((end, after, expr + b"\x08"))

    controls = {}
    true = b"\0\x01\0\0\0"
    for m in VISIBILITY.finditer(setup):
        actor = u16(m[2], 0)
        if actor not in actors:
            continue
        gate = combine((test for a, b, test in scopes if a <= m.start() < b), b"\x09")
        controls.setdefault(actor, []).append((m[1] == b"\x9b", gate or true))

    tests = {}
    for actor, effects in controls.items():
        row = u16(raw, 74) + (actor - FIRST_NPC) * 32
        hidden = bool(u16(raw, row + 22) & 0xC0)
        visible = b""
        for show, condition in effects:
            if show:
                if hidden:
                    visible = visible + condition + b"\x0b" if visible else condition
            else:
                visible = visible + condition + b"\x08\x09" if visible else condition + b"\x08"
        if visible and visible != true:
            tests[actor] = visible
    return tests


def set_flag(flag, value):
    return (b"\xa2" if value else b"\xa3") + word(flag)


def finish(talk, address):
    # Store completion and the story conditions that selected this dialogue.
    # No extra save slots or machine-wide progress file.
    data = set_flag(talk.done, True)
    for story, memory in talk.story:
        test = b"\x02" + flag_test(story) + END
        data += set_flag(memory, False)
        data += test + word(address + len(data) + len(test) + 5) + set_flag(memory, True)
    return data + END


def initialize(talk, address):
    prefix = b""
    if talk.migration:
        # An existing save can already be in the deck conversation's
        # repeat branch. Adopt it once; later rounds follow wrap().
        test = flag_test(talk.migration) + b"\x08" + flag_test(talk.flags[0]) + b"\x09"
        adopted = finish(talk, address + len(test) + 4)[:-1]
        prefix = conditional(address, test, adopted, b"") + set_flag(talk.migration, True)
        address += len(prefix)
    # Revisit the NPC if a story condition has changed since the final line.
    # Keep the expression stack shallow even in the multi-chapter scenes.
    need = flag_test(talk.done) + b"\x08"
    for story, memory in talk.story:
        need += flag_test(story) + flag_test(memory) + b"\x03\x0b"
    test = b"\x02" + need + END
    payload = talk.show(address + len(test) + 2)
    return prefix + test + word(address + len(test) + 2 + len(payload)) + payload


def wrap(talk, address):
    # Execute the original callback exactly once. Restore an unread bubble
    # only when a selector changed, unlocking the next conversation.
    hide = talk.hide()
    action = call(talk.page, talk.index) + hide
    if not talk.flags:
        return hide + action + finish(talk, address + len(hide) + len(action))

    if talk.samples:
        # For longer branches, sample the selectors once instead of
        # duplicating the whole callback for all 2**n possible inputs.
        part = hide
        changed = b""
        for bit, sample in zip(talk.flags, talk.samples, strict=True):
            part += set_flag(sample, False)
            part += conditional(address + len(part), flag_test(bit), set_flag(sample, True), b"")
            changed += flag_test(bit) + flag_test(sample) + b"\x03"
            if bit != talk.flags[0]:
                changed += b"\x0b"
        part += action
        check = address + len(part)
        lit = set_flag(talk.done, False) + talk.show(check + len(changed) + 7) + END
        return part + conditional(
            check, changed, lit, finish(talk, check + len(changed) + 4 + len(lit))
        )

    def visit(pos, remaining, before):
        if not remaining:
            expr = b""
            for i, (flag, value) in enumerate(zip(talk.flags, before)):
                expr += flag_test(flag) + (b"\x08" if value else b"")
                if i:
                    expr += b"\x0b"
            check = pos + len(action)
            lit = set_flag(talk.done, False) + talk.show(check + len(expr) + 7) + END
            next_address = check + len(expr) + 4 + len(lit)
            return action + conditional(check, expr, lit, finish(talk, next_address))
        test = flag_test(remaining[0])
        start = pos + len(test) + 4
        yes = visit(start, remaining[1:], before + (True,))
        no = visit(start + len(yes), remaining[1:], before + (False,))
        return conditional(pos, test, yes, no)

    return hide + visit(address + len(hide), talk.flags, ())


def functions(raw):
    if len(raw) < 100 or len(raw) > 65535:
        raise ValueError("Unsupported scene length")
    table = u16(raw, 96)
    strings = u16(raw, 90)
    size = u16(raw, 98)
    if (
        size % 2
        or table + size != strings
        or raw[strings : strings + 10] != b"@FileName\0"
        or u16(raw, 74) + 32 * u16(raw, 76) > u16(raw, 92)
        or not 100 <= u16(raw, 66) <= u16(raw, 74)
        or (u16(raw, 66) - 100) % 68
    ):
        raise ValueError("Invalid scene header")
    ids = [u16(raw, i) for i in range(table, strings, 2)] + [table]
    if ids[0] != u16(raw, 92) or ids != sorted(ids):
        raise ValueError("Unexpected function table")
    return [raw[x:y] for x, y in zip(ids, ids[1:])]


# We only care about branches selected by scenario flags, not the number of
# text boxes in one event. Calls are followed for shared conversations.
READ = re.compile(rb"\x02\x1e(..)\x08?\x01..", re.S)
WRITE = re.compile(rb"\xa2(..)", re.S)
CALL = re.compile(rb"\x05\x00(..)", re.S)


def selectors(code, index):
    visited = set()
    pending = [index]
    flags = set()
    writes = set()
    while pending and len(visited) < 24:
        j = pending.pop()
        if j in visited or j >= len(code):
            continue
        visited.add(j)
        fn = code[j]
        flags.update(int.from_bytes(s, "little") for s in READ.findall(fn))
        writes.update(int.from_bytes(s, "little") for s in WRITE.findall(fn))
        pending.extend(int.from_bytes(s, "little") for s in CALL.findall(fn))
    return tuple(sorted(flags & writes))


def candidates(raw):
    code = functions(raw)
    found = []
    for slot in range(u16(raw, 76)):
        row = u16(raw, 74) + 32 * slot
        page, index = struct.unpack_from("<HH", raw, row + 28)
        if page or not 2 <= index < len(code):
            continue
        fn = code[index]
        if (
            len(fn) <= 7
            or fn[0] != TALK_START
            or fn[-4] != TALK_END
            or fn[-1:] != END
            or not (b"\x5b" in fn or b"\x5c" in fn or CALL.search(fn))
        ):
            continue
        flags = selectors(code, index)
        if len(flags) > 3:
            continue
        found.append(Talk(FIRST_NPC + slot, page, index, flags))
    counts = Counter(t.index for t in found)
    return [t for t in found if counts[t.index] == 1]


def patch_scene(raw, talks):
    if not talks:
        return raw
    fn = functions(raw)
    gates = visibility_tests(raw, fn[0], {actor for talk in talks for actor in talk.actors})
    talks = [replace(t, visibility=tuple(gates.get(a, b"") for a in t.actors)) for t in talks]
    buf = bytearray(raw)
    start = u16(raw, 96)
    strings = u16(raw, 90)
    table = bytearray(raw[start:strings])
    code = bytearray()

    def append(payload):
        ident = len(table) // 2
        table.extend(word(start + len(code)))
        code.extend(payload)
        return ident

    originals = {}
    for talk in talks:
        row = u16(raw, 74) + 32 * (talk.actor - FIRST_NPC)
        if (
            talk.page != 0
            or not FIRST_NPC <= talk.actor < FIRST_NPC + u16(raw, 76)
            or not 2 <= talk.index < len(fn)
            or struct.unpack_from("<HH", raw, row + 28) != (talk.page, talk.index)
        ):
            raise ValueError("NPC callback changed")
        if talk.index not in originals:
            original = len(table) // 2
            originals[talk.index] = original
            table.extend(word(u16(raw, start + 2 * talk.index)))
            table[talk.index * 2 : talk.index * 2 + 2] = word(start + len(code))
            code.extend(wrap(replace(talk, index=original), start + len(code)))
        else:
            # Different speakers sharing one handler need separate callbacks.
            origin = originals[talk.index]
            ident = append(wrap(replace(talk, index=origin), start + len(code)))
            buf[row + 30 : row + 32] = word(ident)
    markers = bytearray()
    for t in talks:
        markers += initialize(t, start + len(code) + len(markers))
    common = append(markers + END)
    for p in range(100, u16(raw, 66), 68):
        page, index = struct.unpack_from("<HH", raw, p + 64)
        if page or index >= len(fn):
            raise ValueError("Unsupported initializer")
        replacement = append(call(page, index) + call(0, common) + END)
        buf[p + 66 : p + 68] = word(replacement)
    buf[96:98] = word(start + len(code))
    buf[98:100] = word(len(table))
    buf[90:92] = word(start + len(code) + len(table))
    out = bytes(buf[:start] + code + table + raw[strings:])
    if len(out) > 65535 or len(table) // 2 >= 255:
        raise ValueError("Patched scene too large")
    return out


def scene_data(entry, archive, overrides):
    if overrides and entry.name in overrides:
        return overrides[entry.name]
    return unpack(entry.payload(archive))


def reserve_flags(directory, archive, overrides=None):
    # The original scripts use 0x0000-0x00ff for temporary event state.
    # Allocate outside it, avoiding every flag operand (including those in
    # functions not selected for patching). No engine or monster flags.
    used = set()
    for entry in entries(directory):
        if not entry.name.endswith("._sn"):
            continue
        script = scene_data(entry, archive, overrides)
        for match in re.finditer(rb"(?=[\x1e\xa2-\xa5](..))", script, re.S):
            used.add(int.from_bytes(match[1], "little"))
        if len(script) >= 100:
            for j in range(u16(script, 80)):
                used.add(u16(script, u16(script, 78) + 28 * j + 24))
    return iter(n for n in range(0x1300, 0x2000) if n not in used)


def allocate(raw, talks, available):
    code = functions(raw)
    assigned = []
    for t in talks:
        done = next(available, None)
        branches = sorted({int.from_bytes(v, "little") for v in READ.findall(code[t.index])})
        story = tuple((f, next(available, None)) for f in branches if 0x2000 <= f < 0x3000)
        if not done or any(n is None for f, n in story):
            raise ValueError("Not enough unused scenario flags")
        assigned.append(replace(t, done=done, story=story))
    return assigned


def extended(raw, previous, available):
    fs = functions(raw)
    found = {t.actor for t in previous}
    selected = {}
    for i in range(u16(raw, 76)):
        actor = FIRST_NPC + i
        off = u16(raw, 74) + 32 * i
        page, fn = struct.unpack_from("<HH", raw, off + 28)
        if actor in found or page or not 2 <= fn < len(fs):
            continue
        f = fs[fn]
        if (
            len(f) <= 7
            or f[0] != TALK_START
            or f[-1:] != END
            or b"\x53" not in f
            or not (b"\x5b" in f or b"\x5c" in f or CALL.search(f))
        ):
            continue
        flags = selectors(fs, fn)
        if len(flags) > 6:
            continue
        # Same coordinates, same script: alternate models of the same
        # speaker. Distinct positions must keep independent completion bits.
        key = (fn, raw[off : off + 12])
        if key in selected:
            t = selected[key]
            selected[key] = replace(t, peers=(*t.peers, actor))
        else:
            selected[key] = Talk(actor, page, fn, flags)
    new = allocate(raw, list(selected.values()), available)
    result = []
    for t in new:
        if len(t.flags) > 3:
            samples = tuple(next(available, None) for _ in t.flags)
            if None in samples:
                raise ValueError("Not enough selector samples")
            t = replace(t, samples=samples)
        if (
            t.actors == (26, 27)
            and t.index == 18
            and t.flags == (0,)
            and raw[10:15].upper() == b"E1100"
        ):
            t = replace(t, migration=next(available))
        result.append(t)
    return result


def prepare_scenes(directory, archive, *, markers=None, overrides=None, loose=False):
    available = reserve_flags(directory, archive, overrides)
    report = {"scenes": 0, "actors": 0, "branching": 0, "skipped": []}
    result = []
    pending = []
    # Never insert new assignments in the legacy pass. Earlier saves use
    # precisely the same bits even where the new build knows more NPCs.
    for entry in entries(directory):
        if not re.fullmatch(r"[cetmru]\d{4}\._sn", entry.name) or entry.name.startswith("t004"):
            continue
        raw = scene_data(entry, archive, overrides)
        if len(raw) < 100 or not u16(raw, 76):
            continue
        try:
            talks = allocate(raw, candidates(raw), available)
        except ValueError as exc:
            report["skipped"].append(f"{entry.name}: {exc}")
            continue
        pending.append((entry, raw, talks))
    for entry, raw, original in pending:
        try:
            talks = original + extended(raw, original, available)
            if not talks:
                continue
            changed = patch_scene(raw, talks)
        except ValueError as exc:
            report["skipped"].append(f"{entry.name}: {exc}")
            if not original:
                continue
            talks = original
            changed = patch_scene(raw, talks)
        if markers is not None:
            markers[entry.index] = talks
        result.append((entry, changed if loose else encode(changed)))
        report["scenes"] += 1
        report["actors"] += sum(len(t.actors) for t in talks)
        report["branching"] += sum(len(t.actors) for t in talks if t.flags)
    return result, report
