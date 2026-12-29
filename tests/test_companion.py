"""Synthetic regression tests. Do not require game files or a Steam account."""

import math
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import accounts
import archive
import map_index
import navigation
import npc
import quick
import reserve
import runtime
from bindings import Buttons
from marker_layout import separate_chests
from terrain import Floor

ORIGIN = 0x1010


def execute(code, bits, change=()):
    """Interpret just the instructions emitted by npc.initialize and npc.wrap."""
    bubbles = set()
    i = calls = 0
    for _ in range(2048):
        if i == len(code):
            return bubbles, calls
        op = code[i]
        i += 1
        if op == 1:
            return bubbles, calls
        if op == 2:
            stack = []
            while code[i] != 1:
                tag = code[i]
                i += 1
                if tag == 30:
                    stack.append(npc.u16(code, i) in bits)
                    i += 2
                elif tag == 0:
                    stack.append(struct.unpack_from("<I", code, i)[0])
                    i += 4
                elif tag == 8:
                    stack[-1] = not stack[-1]
                elif tag in (2, 3, 9, 11):
                    b, a = stack.pop(), stack.pop()
                    stack.append({2: a == b, 3: a != b, 9: a and b, 11: a or b}[tag])
                else:
                    raise AssertionError(f"test {tag}")
            assert len(stack) == 1
            i = i + 3 if stack.pop() else npc.u16(code, i + 1) - ORIGIN
            assert 0 <= i <= len(code)
        elif op == 5:
            calls += 1
            bits.symmetric_difference_update(change)
            i += 3
        elif op in (0xA2, 0xA3):
            (bits.add if op == 0xA2 else bits.discard)(npc.u16(code, i))
            i += 2
        elif op == 0x62:
            actor = npc.u16(code, i)
            assert code[i - 1 : i - 1 + len(npc.mark(actor))] == npc.mark(actor)
            bubbles.add(actor)
            i += len(npc.mark(actor)) - 1
        elif op == 0x63:
            bubbles.discard(npc.u16(code, i))
            i += 2
        else:
            raise AssertionError((hex(op), i))
    raise AssertionError("non-terminating scene code")


def frame(bits=(), npc_status=0x111):
    flags = bytearray(1536)
    for bit in bits:
        flags[bit >> 3] |= 1 << (bit & 7)
    actors = (
        ((0x4501, 0.0, 0.0, 0.0),) + ((128, 0.0, 0.0, 0.0),) * 15 + ((npc_status, 4.0, 0.0, 3.0),)
    )
    return runtime.Frame(1, 0x210001, 0, 0x3008151, 0, 0.0, 45.0, (0,) * 24, actors, bytes(flags))


class Dialogue(unittest.TestCase):
    def test_two_rounds_story_and_save(self):
        t = npc.Talk(16, 0, 2, (1,), 0x1300, ((0x25E5, 0x1301),))
        bits = set()
        init = npc.initialize(t, ORIGIN)
        dialog = npc.wrap(t, ORIGIN)
        self.assertEqual(execute(init, bits), ({16}, 0))
        self.assertEqual(execute(dialog, bits, [1]), ({16}, 1))
        self.assertFalse(navigation.read(frame(bits), t.done, t.story))
        self.assertEqual(execute(dialog, bits), (set(), 1))
        bits.discard(1)
        self.assertTrue(navigation.read(frame(bits), t.done, t.story))
        self.assertEqual(execute(init, set(bits)), (set(), 0))
        bits.add(0x25E5)
        self.assertFalse(navigation.read(frame(bits), t.done, t.story))
        self.assertEqual(execute(init, set(bits)), ({16}, 0))
        self.assertEqual(execute(dialog, bits), (set(), 1))
        self.assertTrue(navigation.read(frame(bits), t.done, t.story))

    def test_door_hidden_actor_and_alternate_model(self):
        header = bytearray(200)
        struct.pack_into("<H", header, 74, 100)
        struct.pack_into("<H", header, 92, ORIGIN)
        struct.pack_into("<H", header, 100 + 32 + 22, 0x180)
        script = npc.conditional(
            ORIGIN, npc.flag_test(0x25E5), b"\x9a\x10\0\x80\0\x9b\x11\0\x80\0", b""
        )
        rules = npc.visibility_tests(header, script, {16, 17})
        t = npc.Talk(16, 0, 2, (5,), 0x1300, peers=(17,), visibility=(rules[16], rules[17]))
        init = npc.initialize(t, ORIGIN)
        self.assertEqual(execute(init, set())[0], {16})
        self.assertEqual(execute(init, {0x25E5})[0], {17})
        self.assertEqual(execute(npc.wrap(t, ORIGIN), {0x25E5}, [5]), ({17}, 1))

    def test_migration_only_once(self):
        t = npc.Talk(26, 0, 18, (0,), 5907, ((0x25E5, 5908),), peers=(27,), migration=5909)
        code = npc.initialize(t, ORIGIN)
        old = {0, 0x25E5}
        self.assertEqual(execute(code, old)[0], set())
        self.assertTrue({5907, 5908, 5909} <= old)
        old.discard(0x25E5)
        self.assertEqual(execute(code, old)[0], {26, 27})
        new = set()
        self.assertEqual(execute(code, new)[0], {26, 27})
        new.add(0)
        self.assertEqual(execute(code, new)[0], {26, 27})

    def test_selectors(self):
        for n in range(7):
            flags = tuple(range(n))
            t = npc.Talk(
                16, 0, 11, flags, 0x1300, samples=tuple(range(0x1380, 0x1380 + n)) if n > 3 else ()
            )
            code = npc.wrap(t, ORIGIN)
            for before in range(1 << n):
                for change in [(), *((i,) for i in flags)]:
                    bits = {i for i in flags if before >> i & 1}
                    seen, calls = execute(code, bits, change)
                    self.assertEqual(calls, 1)
                    self.assertEqual(seen, {16} if change else set())
                    self.assertEqual(t.done in bits, not change)

    def test_both_maps_follow_each_loaded_frame(self):
        scene = dict(
            name="e1110",
            actors=[[16, 5072, [[9620, 5073]]]],
            chests=[[2, 0, 2, 9720]],
            events=[],
            area=0,
            angle=45,
        )
        nav = object.__new__(navigation.Navigator)
        nav.place = None
        nav.trace = []
        nav.floor = lambda key: Floor()
        nav.atlas = {frame().scene: scene}
        cases = [
            (frame(), {"chest", "npc"}),
            (frame({5072, 9720}), {"opened", "read"}),
            (frame({5072, 9620, 9720}), {"opened", "npc"}),
            (frame({9720}, 0x191), {"opened"}),
            (frame(), {"chest", "npc"}),
        ]
        for f, want in cases:
            for view in [nav.draw_state, nav.overview]:
                self.assertEqual({p["kind"] for p in view(f)["points"]}, want)
                self.assertIsNone(view(replace(f, control=0)))

    def test_adjacent_chests(self):
        points = [(0, 1.0, 0.0, "chest"), (0, 3.0, 0.0, "opened"), (1, 2.0, 5.0, "exit")]
        separate_chests(points, 1.0, (1.0, 4.0), 18.0)
        self.assertGreaterEqual(math.dist(points[0][1:3], points[1][1:3]), 16.9)
        for p in points[:2]:
            self.assertGreaterEqual(math.dist(p[1:3], (1.0, 4.0)), 25.99)
        self.assertEqual(points[-1], (1, 2.0, 5.0, "exit"))

    def test_chest_requires_read_and_write_of_same_bit(self):
        code = (
            map_index.PREFIX + b"\x02\x1e" + npc.word(9720) + b"\x08\x01\x45\x01" + map_index.OPEN
        )
        self.assertIsNone(map_index.chest_flag(code + npc.set_flag(9740, True)))
        self.assertEqual(map_index.chest_flag(code + npc.set_flag(9720, True)), 9720)


class Inputs(unittest.TestCase):
    def test_combinations(self):
        for seq, expected in [
            ("RB -RB", ["map"]),
            ("M1 -M1", ["turbo"]),
            ("M2 -M2", ["aux_down", "aux_up"]),
            ("RB LB -RB -LB", ["turbo"]),
            ("LB RB -LB -RB", ["turbo"]),
            ("RB M1 -M1 -RB", ["save"]),
            ("RB M1 -RB -M1", ["save"]),
            ("RB M2 -M2 -RB", ["hold", "cancel"]),
            ("RB M2 wait -RB -M2", ["hold", "ready", "load"]),
            ("RB M2 LB -LB -M2 -RB", ["hold", "cancel"]),
        ]:
            b = Buttons()
            result = []
            now = 0
            for name in seq.split():
                now += 1.1 if name == "wait" else 0.04
                event = (
                    b.tick(now)
                    if name == "wait"
                    else b.change(name.lstrip("-"), not name.startswith("-"), now)
                )
                if event:
                    result.append(event)
            self.assertEqual(result, expected)

    def test_slot_protection(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            slot = quick.Slot(p, p / "test")
            self.assertEqual((slot.page, slot.row), (0, 9))
            self.assertEqual(slot.check(), "")
            with self.assertRaises(quick.Stop):
                slot.check(True)
            slot.path.write_bytes(save())
            with self.assertRaises(quick.Stop):
                slot.check()
            slot.record.write_text(quick.digest(slot.path))
            self.assertTrue(slot.check(True))
            slot.path.write_bytes(save(95))
            with self.assertRaises(quick.Stop):
                slot.check(True)
            self.assertEqual(slot.path.read_bytes(), save(95))

    def test_steam_accounts(self):
        s = '"76561197960265729" { "AccountName" "one" } "76561197960265730" { "AccountName" "two" }'
        self.assertEqual(accounts.select_account(s, "TWO"), 2)
        self.assertIsNone(accounts.select_account(s, ""))
        self.assertIsNone(accounts.select_account(s, "other"))

    def test_channel_consistency(self):
        b = bytearray(runtime.SIZE)
        struct.pack_into("<III", b, 0, runtime.MAGIC, 45, 0x210001)
        self.assertIsNone(runtime.decode(b))
        struct.pack_into("<I", b, len(b) - 4, 45)
        self.assertEqual(runtime.decode(b).scene, 0x210001)
        self.assertIsNone(runtime.decode(b[:-1]))


def save(high=90):
    b = bytearray(quick.SAVE_BYTES)
    struct.pack_into("<I", b, 0x26BF4, 0x210001)
    struct.pack_into("<16I", b, 0x1F42C, 8, *([255] * 15))
    struct.pack_into("<HI", b, 0x1F48C + 8 * 60, high, 0)
    return bytes(b)


class Reserve(unittest.TestCase):
    def test_read_only_observation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = root / "321" / "251150" / "remote" / "TC"
            folder.mkdir(parents=True)
            channel = root / "live"
            channel.touch()
            path = folder / "SVDAT001.SAV"
            path.write_bytes(save(90))
            auto = bytearray(save(90))
            struct.pack_into("<I", auto, 0x1F42C, 1)
            (folder / "Auto3.sav").write_bytes(auto)
            (folder / "SVDAT002.SAV").write_bytes(b"invalid")
            history = root / "seen-321"
            history.write_text("7 321")
            before = {p: p.read_bytes() for p in folder.iterdir()}
            with (
                patch.object(reserve, "channel_path", return_value=channel),
                patch.object(reserve, "growth_rows", return_value=b"table"),
            ):
                stage = reserve.CatchUp(folder, root)
            self.assertEqual(stage.known, (1 << 8) | (1 << 7) | 2)
            self.assertEqual(
                channel.with_suffix(".levels").read_bytes(),
                struct.pack("<II", reserve.MAGIC, stage.known) + b"table",
            )
            f = replace(frame(), progress=(4, stage.known | 1, 1, 1, 256, 95))
            with patch.object(reserve, "current", return_value=f):
                self.assertEqual(stage.poll(), "1 名后备队友已升到 95 级")
                stage.poll_at = 0
                self.assertIsNone(stage.poll())
            self.assertEqual(history.read_text(), "0 1 7 8")
            self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, before)

    def test_reject_invalid_party(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "test"
            for member in (8, 16, 256):
                b = bytearray(save())
                struct.pack_into("<I", b, 0x1F430, member)
                p.write_bytes(b)
                self.assertEqual(reserve.party_mask(p), 0)

    def test_progress_channel(self):
        buf = bytearray(runtime.SIZE)
        struct.pack_into("<III", buf, 0, runtime.MAGIC, 45, 0x210001)
        struct.pack_into("<I", buf, len(buf) - 4, 45)
        progress = (4, 257, 1, 2, 256, 95, *([95] * 16))
        runtime.PROGRESS.pack_into(buf, runtime.END_FLAGS, *progress)
        self.assertEqual(runtime.decode(buf).progress, progress)
        self.assertEqual(len(runtime.decode(buf).flags), 0x600)


class Archives(unittest.TestCase):
    def test_round_trip(self):
        for raw in [b"", b"abc", b"X" * 30000, bytes(range(256)) * 95]:
            self.assertEqual(archive.unpack(archive.encode(raw)), raw)
        data = archive.encode(bytes(range(256)) * 10)
        self.assertEqual(archive.repack_frames(data, archive.unpack(data)), data)
        with self.assertRaises(ValueError):
            archive.unpack(b"\x02\0")
        with self.assertRaises(ValueError):
            archive.unpack(data, 4)
