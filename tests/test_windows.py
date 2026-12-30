"""Windows shortcuts, frame transport and installer. Uses only temporary, synthetic data."""

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import bindings
import pc_bridge as bridge
import pc_controls as keys
import pc_install as installer
import quick
import runtime


class Actions(unittest.TestCase):
    def setUp(self):
        self.keys = keys.Controls()
        self.tick = self.keys.tick
        self.tick(0, 0)

    def test_keyboard_and_repeat(self):
        for i, (key, action) in enumerate(
            (
                (keys.TAB, "map"),
                (keys.TURBO, "turbo"),
                (keys.LOG, "open"),
                (keys.SAVE, "save"),
                (keys.ZOOM, "zoom"),
                (keys.SKIP, "battle"),
            )
        ):
            self.assertEqual(self.tick(key, 1 + i), action)
            self.assertIsNone(self.tick(key, 1.5 + i))
            self.tick(0, 1.8 + i)
        self.assertTrue(self.keys.keyboard)
        self.assertEqual(self.tick(keys.K_UP, 8, True), "up")
        self.assertIsNone(self.tick(keys.K_UP, 8.2, True))
        self.assertEqual(self.tick(keys.K_UP, 8.5, True), "up")
        self.assertEqual(self.tick(keys.END, 8.7, True), "last")
        self.assertEqual(self.tick(keys.ENTER, 9, True), "play")
        self.assertEqual(self.tick(keys.SPACE, 9.5, True), "play")
        self.assertEqual(self.tick(keys.ESC, 10, True), "close")

    def test_pad_tap_hold_and_chord(self):
        self.tick(keys.RB, 1)
        self.assertEqual(self.tick(0, 1.12), "map")
        self.tick(keys.RB, 2)
        self.assertIsNone(self.tick(0, 2.5))
        for i, (chord, action) in enumerate(
            (
                (keys.LB, "turbo"),
                (keys.UP, "open"),
                (keys.VIEW, "save"),
                (keys.DOWN, "battle"),
            )
        ):
            self.tick(keys.RB, 3 + i)
            self.assertEqual(self.tick(keys.RB | chord, 3.07 + i), action)
            self.assertIsNone(self.tick(keys.RB, 3.1 + i))
            self.assertIsNone(self.tick(0, 3.15 + i))
        self.assertFalse(self.keys.keyboard)
        self.assertEqual(self.tick(keys.RIGHT, 7, True), "right")
        self.assertEqual(self.tick(keys.Y, 8, True), "last")
        self.assertEqual(self.tick(keys.A, 9, True), "play")
        self.assertEqual(self.tick(keys.B, 10, True), "close")

    def test_battle_bindings_and_review(self):
        self.assertIsNone(self.tick(keys.SKIP, 1, review=True))
        self.assertIsNone(self.tick(keys.SKIP, 2))
        self.tick(0, 3)
        self.assertIsNone(self.tick(keys.SKIP, 4, busy=True))
        self.assertEqual(self.tick(keys.RB | keys.DOWN, 5, review=True), "down")
        pad = bindings.ReviewButtons()
        pad.change("RB", True, 1)
        self.assertEqual(pad.change("down", True, 1.1), "battle")
        self.assertFalse(pad.opened)
        pad.change("RB", True, 2)
        self.assertEqual(pad.change("up", True, 2.1), "open")
        pad.change("RB", True, 3)
        self.assertEqual(pad.change("down", True, 3.1), "down")
        buttons = bindings.Buttons()
        self.assertEqual(buttons.change("M2", True, 4), "aux_down")
        self.assertEqual(buttons.change("M2", False, 4.1), "aux_up")
        buttons.change("RB", True, 5)
        self.assertEqual(buttons.change("M2", True, 5.1), "hold")
        self.assertEqual(buttons.change("M2", False, 6.2), "load")

    def test_battle_never_draws_a_field_map(self):
        raw = bytearray(runtime.SIZE)
        struct.pack_into("<5I", raw, 0, runtime.MAGIC, 100, 0x2103C8, 12, 0x3078004)
        for battle in range(10):
            for pause in (0, 1):
                struct.pack_into("<II", raw, runtime.END_DIALOGUE, (battle << 8) | pause, 100)
                frame = runtime.decode(raw)
                self.assertFalse(frame.field)
                self.assertEqual(frame.paused, bool(pause))
                self.assertEqual(frame.can_skip, battle in (3, 4) and not pause)
                self.assertTrue(frame.battle_hint)
        struct.pack_into("<II", raw, 12, 0, 0x3008005)
        self.assertTrue(runtime.decode(raw).field)
        self.assertFalse(runtime.decode(raw).can_skip)

    def test_load_requires_release_after_a_second(self):
        for chord in (keys.LOAD, keys.START | keys.RB):
            self.keys.reset()
            self.tick(0, 0)
            self.assertEqual(self.tick(chord, 1), "hold")
            self.assertEqual(self.tick(0, 1.98), "cancel")
            self.assertEqual(self.tick(chord, 2), "hold")
            self.assertEqual(self.tick(chord | keys.ESC, 2.25), "cancel")
            self.tick(0, 2.3)
            self.assertEqual(self.tick(chord, 3), "hold")
            self.assertEqual(self.tick(chord, 4), "ready")
            self.assertIsNone(self.tick(chord, 4.1))
            self.assertEqual(self.tick(0, 4.2), "load")
            self.assertIsNone(self.tick(0, 4.3))

    def test_refocus_and_busy_ignore_old_keys(self):
        self.tick(keys.LOAD, 1)
        self.keys.reset()
        self.assertIsNone(self.tick(keys.LOAD, 4))
        self.assertIsNone(self.tick(0, 5))
        self.assertIsNone(self.tick(keys.SAVE, 6, busy=True))
        self.assertIsNone(self.tick(keys.SAVE, 7))
        self.tick(0, 8)
        self.assertEqual(self.tick(keys.SAVE, 9), "save")

    def test_dialog_cursor_is_inactive_during_animation(self):
        ui = [3, 8455, 6, 0, 13445, 1, 1, 1156, 0, 9, 9, 9, 70, 1] + [0] * 10
        frame = SimpleNamespace(ui=ui, control=32)
        slot = SimpleNamespace(page=0, row=9)
        self.assertFalse(quick.confirm(frame, 1, slot))
        ui[12] = 6
        self.assertTrue(quick.confirm(frame, 1, slot))
        self.assertFalse(quick.confirm(frame, 0, slot))
        ui[9] = 8
        self.assertFalse(quick.confirm(frame, 1, slot))


class Transport(unittest.TestCase):
    def setUp(self):
        self.ch = bridge.Channel.__new__(bridge.Channel)
        self.ch.buffer = bytearray(bridge.BYTES)
        self.ch.shown = [False] * 3

    def test_tiles_and_shutdown(self):
        surface = SimpleNamespace(
            get_width=lambda: 3,
            get_height=lambda: 2,
            get_stride=lambda: 12,
            flush=lambda: None,
            get_data=lambda: bytes(range(24)),
        )
        for i in range(3):
            offset = bridge.OFFSETS[i]
            self.ch.show(i, surface, 5, 7, 1080, 1)
            self.assertEqual(
                bridge.TILE.unpack_from(self.ch.buffer, offset), (2, 3, 2, 5, 7, 1080, 1, 0)
            )
            self.assertEqual(self.ch.buffer[offset + 32 : offset + 56], bytes(range(24)))
        for word in (
            bridge.ALIVE,
            bridge.REVIEW,
            bridge.TURBO,
            bridge.KEY,
            bridge.UNTIL,
            bridge.BUSY,
            bridge.BATTLE,
        ):
            self.ch.put(word, 1)
        self.ch.release()
        for offset in bridge.OFFSETS[:3]:
            self.assertEqual(self.ch.get(offset), 4)
            self.assertEqual(self.ch.get(offset + 4), 0)
        self.assertEqual(self.ch.buffer[64:84], bytes(20))
        self.assertEqual(self.ch.get(bridge.BUSY), 0)
        self.assertEqual(self.ch.get(bridge.BATTLE), 0)

    def test_invalid_pixels_and_missing_focus(self):
        surface = SimpleNamespace(get_width=lambda: 321, get_height=lambda: 1)
        with self.assertRaises(ValueError):
            self.ch.show(1, surface)
        with self.assertRaises(ValueError):
            self.ch.levels(b"wrong")
        with self.assertRaises(quick.Stop):
            self.ch.press("space")
        self.ch.put(12, bridge.FOCUS | bridge.KEYBOARD)
        with self.assertRaises(quick.Stop):
            self.ch.press("space")
        self.assertFalse(any(self.ch.shown))


class WindowsInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name).resolve()
        self.rel = "data/ED6_DT21/e1234._sn"
        self.scene = self.game / self.rel
        self.scene.parent.mkdir(parents=True)
        self.scene.write_bytes(b"original script")
        self.files = {
            self.rel: b"updated script",
            installer.APP + "/pc.py": b"app",
            installer.DLL: b"plugin",
        }
        self.counts = dict(scenes=1, actors=2, chests=3, events=1)
        for mock in (
            patch.object(installer, "require_closed"),
            patch.object(installer, "prepare", return_value=(self.files, self.counts)),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_preflight_repeat_and_revert(self):
        installer.deploy(self.game, check=True)
        self.assertFalse((self.game / installer.BACKUP).exists())
        installer.deploy(self.game)
        self.assertIn("校验通过", installer.deploy(self.game))
        self.assertEqual(self.scene.read_bytes(), b"updated script")
        self.assertEqual((self.game / installer.BACKUP / self.rel).read_bytes(), b"original script")
        extra = self.game / "data/plugins/Other.dll"
        extra.write_bytes(b"other")
        installer.uninstall(self.game)
        self.assertEqual(self.scene.read_bytes(), b"original script")
        self.assertEqual(extra.read_bytes(), b"other")
        self.assertFalse((self.game / installer.BACKUP).exists())
        self.assertFalse((self.game / installer.DLL).exists())
        self.assertFalse((self.game / installer.APP).exists())
        self.assertIn("尚未安装", installer.uninstall(self.game))

    def test_conflicts_block_all_changes(self):
        installer.deploy(self.game)
        self.scene.write_bytes(b"external patch")
        with self.assertRaises(ValueError):
            installer.uninstall(self.game)
        self.assertEqual(self.scene.read_bytes(), b"external patch")
        self.assertEqual((self.game / installer.DLL).read_bytes(), b"plugin")
        self.scene.write_bytes(b"updated script")
        (self.game / installer.BACKUP / self.rel).write_bytes(b"damaged backup")
        with self.assertRaises(ValueError):
            installer.uninstall(self.game)
        self.assertEqual(self.scene.read_bytes(), b"updated script")

    def test_failed_write_rolls_back(self):
        replace = installer.replace

        def fail(path, data):
            if path == self.game / installer.DLL:
                raise OSError("write failure")
            replace(path, data)

        with patch.object(installer, "replace", fail):
            with self.assertRaises(OSError):
                installer.deploy(self.game)
        self.assertEqual(self.scene.read_bytes(), b"original script")
        self.assertFalse((self.game / installer.BACKUP).exists())
        self.assertFalse((self.game / installer.APP).exists())

    def previous(self):
        self.files[installer.APP + "/atlas.json"] = b"existing map"
        installer.deploy(self.game)
        self.record = self.game / installer.BACKUP / installer.MANIFEST
        record = json.loads(self.record.read_bytes())
        record["version"] = installer.PREVIOUS
        self.record.write_bytes(json.dumps(record).encode())
        self.prefs = self.game / "data/plugins/Sky3Companion.ini"
        self.prefs.write_bytes(b"custom settings")
        for mocked in (
            patch.object(installer, "validate_game"),
            patch.object(
                installer, "runtime_files", return_value=({installer.APP + "/pc.py": b"new"}, b"dll2")
            ),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_upgrade_preserves_the_first_backup(self):
        self.previous()
        original = self.record.read_bytes()
        self.assertIn("可从", installer.deploy(self.game, check=True))
        self.assertEqual(self.record.read_bytes(), original)
        self.assertEqual((self.game / installer.DLL).read_bytes(), b"plugin")
        self.assertIn("已升级", installer.deploy(self.game))
        self.assertIn("校验通过", installer.deploy(self.game))
        self.assertEqual((self.game / installer.APP / "pc.py").read_bytes(), b"new")
        self.assertEqual((self.game / installer.DLL).read_bytes(), b"dll2")
        self.assertEqual(self.scene.read_bytes(), b"updated script")
        self.assertEqual((self.game / installer.APP / "atlas.json").read_bytes(), b"existing map")
        self.assertEqual(self.prefs.read_bytes(), b"custom settings")
        installer.uninstall(self.game)
        self.assertEqual(self.scene.read_bytes(), b"original script")
        self.assertEqual(self.prefs.read_bytes(), b"custom settings")

    def test_upgrade_failure_rolls_back_runtime_and_record(self):
        self.previous()
        original = self.record.read_bytes()
        replace = installer.replace

        def fail(path, data):
            if path == self.record:
                raise OSError("manifest write failure")
            replace(path, data)

        with patch.object(installer, "replace", fail):
            with self.assertRaises(OSError):
                installer.deploy(self.game)
        self.assertEqual(self.record.read_bytes(), original)
        self.assertEqual(installer.inspect(self.game)[0]["version"], installer.PREVIOUS)
        self.assertEqual((self.game / installer.DLL).read_bytes(), b"plugin")
        self.assertEqual((self.game / installer.APP / "pc.py").read_bytes(), b"app")
        self.scene.write_bytes(b"new translation")
        with self.assertRaises(ValueError):
            installer.deploy(self.game)
        self.assertEqual(self.scene.read_bytes(), b"new translation")
        self.assertEqual(self.record.read_bytes(), original)

    def test_no_foreign_paths(self):
        for rel in (
            "../anything",
            "/absolute",
            "data/../../save",
            "Z:/x",
            "dir//name",
            "data/./plugin",
            "name:stream",
            "folder./name",
            "data\\path",
        ):
            with self.assertRaises(ValueError, msg=rel):
                installer.checked(self.game, rel)
        for rel in (
            "data/ED6_DT21/e0001.exe",
            "ED6_DT21.dat",
            "ed6_win3_DX9.exe",
            "data/plugins/Other.dll",
            "SVDAT010.SAV",
            "data/Sky3Companion/player.ini",
        ):
            self.assertFalse(installer.allowed(rel))
        self.assertTrue(all(installer.allowed(installer.APP + "/" + f) for f in installer.FILES))

    def test_preexisting_plugin_is_preserved(self):
        dll = self.game / installer.DLL
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            installer.deploy(self.game)
        self.assertEqual(dll.read_bytes(), b"keep")
        self.assertEqual(self.scene.read_bytes(), b"original script")
