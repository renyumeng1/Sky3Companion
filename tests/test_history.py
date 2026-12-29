"""Printer, controls and saved dialogue round-trips, using invented data."""

import json
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import records
import runtime
import setup_mod
from bindings import Buttons, ReviewButtons
from history import LIMIT, Journal, Line, Voices, glyph, pages
from runtime import Utterance


def sample(serial, text=b"abc", rev=0, face=0xFFFFFFFF):
    return Utterance(serial, b"Person", text, face, rev)


def frame(stamp, scene=0x210008, **changes):
    ui = [0] * 24
    ui[22] = stamp
    base = runtime.Frame(
        1, scene, 0, 0x1008001, 0, 0.0, 0.0, tuple(ui), ((0, 0, 0, 0),), bytes(1536)
    )
    return replace(base, **changes)


class Printer(unittest.TestCase):
    def test_colour_and_truncated_command_or_character(self):
        msg = sample(1, b"#1F#929vHi\x07\0!\x01\x88\x40\x1f\0\0\x83")
        (line,) = pages(msg)
        self.assertEqual(line, Line(tuple(b"Person"), (*b"Hi!\n", 0x8840), 1, 929))
        self.assertEqual(list(pages(sample(1, b"#51"))), [])
        self.assertIsNone(next(pages(sample(2, b"#-1vHello"))).voice)
        self.assertIsNone(glyph(0))
        self.assertIsNone(glyph(0xEBFF))
        self.assertEqual(glyph(0x8840), 734)

    def test_advancing_printer_with_two_pages_without_lookahead(self):
        log = Journal()
        log.observe(sample(1, b"#3F#5vHi", 1))
        log.observe(sample(1, b"#3F#5vHi!\x02\x03#4F#6vBye", 2))
        log.observe(sample(1, b"#3F#5vHi!\x02\x03#4F#6vBye", 2))
        log.observe(sample(1, b"stale", 1))
        self.assertEqual([line.text for line in log.lines], [tuple(b"Hi!"), tuple(b"Bye")])
        self.assertEqual([(s.face, s.voice) for s in log.lines], [(3, 5), (4, 6)])

    def test_interleaved_printers_and_intentional_repeats(self):
        log = Journal()
        for serial, revision, data in [(1, 1, b"Ab"), (2, 2, b"b"), (1, 3, b"Abc"), (3, 4, b"b")]:
            log.observe(sample(serial, data, revision))
        self.assertEqual([bytes(line.text) for line in log.lines], [b"Abc", b"b", b"b"])
        log.restore([])
        log.observe(sample(3, b"b", 4))
        self.assertEqual(log.lines, [])
        log.observe(sample(4, b"new", 5))
        self.assertEqual(bytes(log.lines[0].text), b"new")

    def test_telemetry_never_reads_beyond_cursor(self):
        b = bytearray(runtime.SIZE)
        struct.pack_into("<II", b, 0, runtime.MAGIC, 100)
        struct.pack_into("<II", b, runtime.END_DIALOGUE, 1, 100)
        for i, rev in enumerate((4, 2, 7, 5)):
            runtime.DIALOGUE.pack_into(
                b,
                runtime.END_PROGRESS + i * runtime.DIALOGUE.size,
                i + 1,
                7,
                1000,
                rev,
                b"A\0unused",
                b"visibleFUTURE",
            )
        f = runtime.decode(b)
        self.assertTrue(f.paused)
        self.assertEqual(f.dialogue.text, b"visible")
        self.assertEqual(f.dialogue.speaker, b"A")
        self.assertEqual([msg.revision for msg in f.recent], [2, 4, 5, 7])
        struct.pack_into("<I", b, runtime.END_DIALOGUE + 4, 99)
        self.assertIsNone(runtime.decode(b))

    def test_follow_last_line_during_pause_without_moving_a_reader(self):
        book = Journal()
        book.move("open")
        book.observe(sample(1, b"first", 1))
        book.observe(sample(2, b"late", 2))
        self.assertEqual(bytes(book.selected.text), b"late")
        book.move("up")
        book.observe(sample(2, b"late!", 3))
        book.observe(sample(3, b"even later", 4))
        self.assertEqual(bytes(book.selected.text), b"first")
        book.move("close")
        book.observe(sample(4, b"after", 5))
        self.assertFalse(book.opened)

    def test_scroll_latest_and_rollover(self):
        book = Journal()
        book.move("open")
        self.assertIsNone(book.selected)
        book.move("close")
        for i in range(1, LIMIT + 12):
            book.observe(sample(i, str(i).encode(), i))
        self.assertEqual(len(book.lines), LIMIT)
        book.move("open")
        book.move("left")
        self.assertEqual(book.index, LIMIT - 5)
        self.assertEqual(len(book.visible()), 4)
        book.move("up")
        self.assertEqual(bytes(book.selected.text), str(LIMIT + 6).encode())
        book.move("last")
        self.assertEqual(book.index, LIMIT - 1)
        book.move("close")
        self.assertFalse(book.visible())

    def test_local_voice_ids_and_missing_clips(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            voice = game / "voice"
            folder = voice / "ogg"
            folder.mkdir(parents=True)
            (voice / "ed_voice.dll").write_bytes(b"test0010000001\0000010000002\0000010000003\000")
            clip = folder / "ch0010000002.ogg"
            clip.touch()
            player = Voices(game)
            player.player = "fake-audio"
            self.assertEqual(player.resolve(1), clip)
            self.assertEqual(player.resolve(10000002), clip)
            self.assertIsNone(player.resolve(-2))
            self.assertIsNone(player.resolve(2))
            self.assertIsNone(player.resolve(99999999999999))
            with patch("history.subprocess.Popen") as start:
                self.assertFalse(player.play(Line((), (65,), None, 2)))
                start.assert_not_called()
                self.assertTrue(player.play(Line((), (65,), None, 1)))
                self.assertEqual(start.call_args.args[0][-1], str(clip))

    def test_chord_does_not_open_map_and_can_be_repeated(self):
        review, field = ReviewButtons(), Buttons()
        review.change("RB", True, 0)
        field.change("RB", True, 0)
        self.assertEqual(review.change("up", True, 0.05), "open")
        field.interrupt()
        self.assertIsNone(field.change("RB", False, 0.1))
        review.change("RB", False, 0.1)
        self.assertIsNone(review.tick(1.0))
        self.assertEqual(review.change("down", True, 1.1), "down")
        self.assertEqual(review.tick(1.6), "down")
        review.change("down", False, 1.65)
        self.assertIsNone(review.tick(1.8))
        self.assertEqual(review.change("play", True, 2.0), "play")
        self.assertEqual(review.change("back", True, 2.1), "close")
        self.assertIsNone(review.change("last", True, 2.2))
        for i, event in enumerate(("open", "close")):
            review.change("RB", True, 3 + i)
            self.assertEqual(review.change("up", True, 3.1 + i), event)


class SaveLog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "userdata/1234/251150/remote/TC"
        self.folder.mkdir(parents=True)
        self.log = Journal()

    def create(self, name, stamp, scene=0x210008, flag=0):
        path = self.folder / name
        b = bytearray(records.SAVE_SIZE)
        struct.pack_into("<I", b, 20, stamp)
        struct.pack_into("<I", b, 0x26BF4, scene)
        b[0x26C8C + 36] = flag
        path.write_bytes(b)
        return path

    def test_manual_quick_auto_and_fresh_process(self):
        disk = records.Records(self.folder, self.root)
        disk.sync(frame(0), self.log, 0)
        expected = {}
        for i, name in enumerate(("SVDAT001.SAV", "Auto0.sav", "SVDAT010.SAV"), 1):
            self.log.observe(sample(i, f"text{i}".encode(), i))
            raw = self.create(name, i).read_bytes()
            disk.sync(frame(i), self.log, i)
            self.assertEqual((self.folder / name).read_bytes(), raw)
            expected[i] = list(self.log.lines)
            self.assertEqual(len(self.log.lines), i)
        disk = records.Records(self.folder, self.root)
        log = Journal()
        for stamp in (3, 1, 2, 3):
            disk.sync(frame(stamp), log, 10 + stamp)
            self.assertEqual(log.lines, expected[stamp])
        self.assertEqual(len(list((self.root / "history-1234").glob("*.json"))), 3)

    def test_old_confirmation_cancel_does_not_erase_anything(self):
        path = self.create("SVDAT001.SAV", 601)
        disk = records.Records(self.folder, self.root)
        self.log.observe(sample(1, rev=1))
        disk.write(disk.slots[path], self.log.lines)
        f = frame(601)
        disk.sync(f, self.log, 1)
        self.log.observe(sample(2, b"unsaved", 2))
        ui = list(f.ui)
        ui[5], ui[7], ui[12], ui[13] = 1, 0xA006, 6, 0
        disk.sync(replace(f, ui=tuple(ui), control=0x8021), self.log, 2)
        ui[12] = 0
        disk.sync(replace(f, ui=tuple(ui), control=0x8021), self.log, 3)
        disk.sync(f, self.log, 4)
        self.assertEqual(len(self.log.lines), 2)
        ui[12] = 6
        disk.sync(replace(f, ui=tuple(ui), control=0x8021), self.log, 5)
        ui[4], ui[7], ui[12], ui[16] = 0x348D, 0x48C, 0, 3
        disk.sync(replace(f, ui=tuple(ui), control=0x1208001), self.log, 6)
        disk.sync(f, self.log, 7)
        self.assertEqual(len(self.log.lines), 1)

    def test_cloud_refresh_during_load_cannot_replace_saved_lines(self):
        path = self.create("SVDAT001.SAV", 44)
        disk = records.Records(self.folder, self.root)
        self.log.observe(sample(1, b"saved", 1))
        disk.write(disk.slots[path], self.log.lines)
        disk = records.Records(self.folder, self.root)
        self.log = Journal()
        path.rename(self.folder / "old")
        self.create(path.name, 44)
        disk.sync(frame(44), self.log, 0)
        self.assertEqual([bytes(x.text) for x in self.log.lines], [b"saved"])
        self.log.observe(sample(2, b"unsaved", 2))
        path.rename(self.folder / "refreshed")
        self.create(path.name, 44)
        disk.sync(frame(44), self.log, 2)
        self.assertEqual(len(self.log.lines), 2)
        self.assertEqual([bytes(x.text) for x in disk.read(disk.slots[path])], [b"saved"])

    def test_bad_line_does_not_discard_neighbouring_lines(self):
        path = self.create("SVDAT001.SAV", 3)
        disk = records.Records(self.folder, self.root)
        slot = disk.slots[path]
        self.log.observe(sample(1, b"earlier", 1))
        self.log.observe(sample(2, b"later", 2))
        disk.write(slot, self.log.lines)
        record = disk.path(slot)
        data = json.loads(record.read_bytes())
        data["lines"].insert(1, [[4], [96], None, -1])
        record.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(disk.read(slot), self.log.lines)

    def test_late_slot_arrival_after_game_stamp(self):
        disk = records.Records(self.folder, self.root)
        disk.sync(frame(0), self.log, 0)
        self.log.observe(sample(1, b"now", 1))
        disk.sync(frame(74), self.log, 1)
        path = self.create("Auto2.sav", 74)
        disk.sync(frame(74), self.log, 1.3)
        self.assertEqual(disk.read(disk.slots[path]), self.log.lines)
        self.assertEqual(len(self.log.lines), 1)

    def test_ignore_external_cloud_copy_and_title_without_checkpoint(self):
        disk = records.Records(self.folder, self.root)
        disk.sync(frame(20), self.log, 0)
        self.log.observe(sample(1, rev=1))
        path = self.create("SVDAT009.SAV", 999)
        disk.sync(frame(20), self.log, 2)
        disk.sync(frame(20), self.log, 4)
        self.assertFalse(disk.path(disk.slots[path]).exists())
        disk.sync(frame(0, 0, control=0x808001), self.log, 5)
        self.assertFalse(self.log.lines)

    def test_old_file_cannot_be_reused_after_overwrite(self):
        file = self.create("SVDAT001.SAV", 42)
        disk = records.Records(self.folder, self.root)
        self.log.observe(sample(1))
        slot = disk.slots[file]
        disk.write(slot, self.log.lines)
        file.unlink()
        self.create(file.name, 42, flag=1)
        disk = records.Records(self.folder, self.root)
        disk.sync(frame(42), self.log, 1)
        self.assertFalse(self.log.lines)
        disk.path(disk.slots[file]).write_text("[bad", encoding="utf-8")
        self.log.observe(sample(2))
        records.Records(self.folder, self.root).sync(frame(42), self.log, 2)
        self.assertFalse(self.log.lines)

    def test_accounts_and_matching_stamps_are_isolated(self):
        one = self.create("SVDAT001.SAV", 40)
        self.create("SVDAT002.SAV", 40, flag=1)
        first = records.Records(self.folder, self.root)
        self.log.observe(sample(1, rev=5))
        first.write(first.slots[one], self.log.lines)
        self.assertEqual(first.matching(frame(40)).path, one)
        self.folder = self.root / "userdata/5678/251150/remote/TC"
        self.folder.mkdir(parents=True)
        self.create(one.name, 40)
        other = records.Records(self.folder, self.root)
        other.sync(frame(40), self.log, 10)
        self.assertFalse(self.log.lines)
        self.assertNotEqual(first.directory, other.directory)

    def test_reject_untrusted_data_and_wrong_name(self):
        with self.assertRaises(ValueError):
            records.restore_line([[65536], [12], None, 3])
        with self.assertRaises(ValueError):
            records.restore_line([[46], [], -1, None])
        self.create("foreign.sav", 55)
        (self.folder / "SVDAT001.SAV").write_bytes(b"short")
        self.assertEqual(records.Records(self.folder, self.root).slots, {})

    def test_upgrade_manifest_and_protection(self):
        prev = set(setup_mod.RUNTIME) - {"history.py", "history_ui.py", "records.py"}
        path = self.root / setup_mod.RECORD
        for ver, names in (("0.1.0", prev), ("0.2.0", set(setup_mod.RUNTIME) - {"records.py"})):
            path.write_text(
                json.dumps(
                    {
                        "version": ver,
                        "game": str(self.folder),
                        "files": dict.fromkeys(names, "test"),
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(set(setup_mod.read_record(self.folder, self.root)["files"]), names)
        path.write_text(
            json.dumps(
                {
                    "version": "0.1.0",
                    "game": str(self.folder),
                    "files": dict.fromkeys(prev | {"extra"}, "test"),
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            setup_mod.read_record(self.folder, self.root)
        foreign = self.root / "records.py"
        foreign.write_bytes(b"unrelated")
        with self.assertRaises(ValueError):
            setup_mod.check_paths({"records.py": foreign}, {}, {"records.py": b"own"})


if __name__ == "__main__":
    unittest.main()
