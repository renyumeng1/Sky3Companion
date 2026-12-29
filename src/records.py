"""Per-account copies of the printed log alongside, never inside, each game save."""

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from struct import unpack_from

from accounts import save_folder
from history import LIMIT, Line
from install import fingerprint, replace
from runtime import ROOT

SLOT = re.compile(r"(?:svdat[0-9]{3}|auto[0-9]{1,3})\.sav", re.I)
SAVE_SIZE = 184176
MAX_RECORD = 3_000_000


@dataclass(frozen=True)
class SavedGame:
    path: Path
    stat: tuple
    stamp: int


def identity(path):
    if path.is_symlink() or not path.is_file():
        return None
    info = path.stat()
    if info.st_size == SAVE_SIZE:
        return info.st_ino, info.st_mtime_ns


def inspect_slot(path, previous=None):
    stat = identity(path)
    if not stat:
        return None
    if previous and stat == previous.stat:
        return previous
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) == 24 and (stamp := unpack_from("<I", header, 20)[0]):
        return SavedGame(path, stat, stamp)


def payload(slot):
    if identity(slot.path) == slot.stat:
        raw = slot.path.read_bytes()
        if (
            len(raw) == SAVE_SIZE
            and slot.stat == identity(slot.path)
            and unpack_from("<I", raw, 20)[0] == slot.stamp
            and unpack_from("<I", raw, 0x26BF4)[0] >> 16 == 0x21
        ):
            return raw
    raise ValueError("Save changed during the read")


def restore_line(row):
    if not isinstance(row, list) or len(row) != 4:
        raise ValueError("Invalid entry")
    name, text, face, voice = row
    if (
        not isinstance(name, list)
        or not isinstance(text, list)
        or len(name) > 64
        or not 1 <= len(text) <= 2048
        or any(type(n) is not int or not 0 <= n <= 65535 for n in name + text)
        or (face is not None and (type(face) is not int or not 0 <= face < 10000))
        or (voice is not None and (type(voice) is not int or not 0 <= voice <= 9_999_999_999))
    ):
        raise ValueError("Invalid dialogue data")
    return Line(tuple(name), tuple(text), face, voice)


class Records:
    """Match the loaded game to a local save. No save is ever opened for writing."""

    def __init__(self, folder=None, root=ROOT):
        self.folder = folder or save_folder()
        self.directory = None
        self.slots = {}
        self.stamp = None
        self.next_scan = 0
        self.loading = False
        self.pending = {}
        self.warned = False
        if self.folder:
            account = self.folder.parents[2].name
            if account.isascii() and account.isdecimal():
                self.directory = root / ("history-" + account)
                self.slots = self.scan()

    def scan(self):
        slots = {}
        if self.folder and self.folder.is_dir():
            for path in self.folder.iterdir():
                if SLOT.fullmatch(path.name):
                    try:
                        slot = inspect_slot(path, self.slots.get(path))
                    except OSError:
                        slot = None
                    if slot:
                        slots[path] = slot
        return slots

    def path(self, slot):
        if (
            not self.directory
            or self.directory.is_symlink()
            or slot.path.parent != self.folder
            or not SLOT.fullmatch(slot.path.name)
        ):
            raise ValueError("Invalid history location")
        file = self.directory / (slot.path.stem.lower() + ".json")
        if file.is_symlink():
            raise ValueError("Invalid history file")
        return file

    def write(self, slot, lines):
        target = self.path(slot)
        raw = payload(slot)
        entries = [[x.name, x.text, x.face, x.voice] for x in lines[-LIMIT:]]
        obj = {"version": 1, "digest": fingerprint(raw), "lines": entries}
        self.directory.mkdir(exist_ok=True, mode=0o700)
        replace(target, json.dumps(obj, separators=(",", ":")).encode())

    def read(self, slot):
        file = self.path(slot)
        if not file.is_file() or file.stat().st_size > MAX_RECORD:
            return []
        raw = payload(slot)
        data = json.loads(file.read_bytes())
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or data.get("digest") != fingerprint(raw)
            or not isinstance(data.get("lines"), list)
            or len(data["lines"]) > LIMIT
        ):
            return []
        lines = []
        for row in data["lines"]:
            try:
                lines.append(restore_line(row))
            except ValueError:
                # One damaged entry should not hide the other readable lines.
                continue
        return lines

    def matching(self, frame):
        candidates = [s for s in self.slots.values() if s.stamp == frame.ui[22]]
        if len(candidates) == 1:
            return candidates[0]
        # Two unrelated playthroughs can have equal recorded play time.
        # Resolve only when the scene and story state identify a unique save.
        matches = []
        for candidate in candidates:
            raw = payload(candidate)
            if (
                unpack_from("<I", raw, 0x26BF4)[0] == frame.scene
                and raw[0x26C8C + 32 : 0x26C8C + len(frame.flags)] == frame.flags[32:]
            ):
                matches.append(candidate)
        if len(matches) == 1:
            return matches[0]

    def sync(self, frame, book, now=None):
        if not self.directory or not frame:
            return
        try:
            self._sync(frame, book, time.monotonic() if now is None else now)
        except (ValueError, OSError, RecursionError) as exc:
            if not self.warned:
                print("Could not update local dialogue history:", exc, flush=True)
                self.warned = True

    def _sync(self, frame, book, now):
        ui = frame.ui
        stamp = ui[22]
        # The same slot can be loaded twice without its stamp changing.
        # A cancelled file preview must not roll back the visible log.
        if (
            frame.control & 0x200000
            and ui[5] == 1
            and ui[16] & 255 == 3
            and ui[4] & 8
            and ui[7] & 8
        ):
            self.loading = True
        if not frame.scene and frame.control == 0x808001:
            if self.stamp is not None:
                book.restore([])
            self.stamp = None
            self.loading = False
            self.pending.clear()
            return
        if frame.scene >> 16 != 0x21:
            return
        if not stamp:
            if self.stamp is None:
                self.stamp = 0
            return
        changing = stamp != self.stamp or (self.loading and frame.field)
        if frame.scene and self.stamp is not None and not frame.field and self.loading:
            return
        # Reloads can coincide with a cloud download or timestamp refresh.
        # A changed file during a load is an input, never a new checkpoint.
        restoring = self.loading or self.stamp is None
        if restoring:
            self.pending.clear()
        if now < self.next_scan and (not changing or self.pending):
            return
        self.next_scan = now + (0.12 if changing else 1.0)
        fresh = self.scan()
        for path, slot in fresh.items():
            old = self.slots.get(path)
            if old != slot and not restoring and (not old or old.stamp != slot.stamp):
                self.pending[path] = (slot, list(book.lines), now + 1.5)
        self.slots = fresh
        for path, (slot, lines, until) in list(self.pending.items()):
            if fresh.get(path) != slot or now > until:
                del self.pending[path]
                continue
            if slot.stamp != stamp:
                self.next_scan = min(self.next_scan, now + 0.12)
                continue
            # The game, not an unrelated Steam sync, must have written it.
            self.write(slot, lines)
            del self.pending[path]
            self.stamp = stamp
            self.loading = changing = False
        if changing and (frame.field or self.stamp is None):
            slot = self.matching(frame)
            if slot:
                try:
                    lines = self.read(slot)
                except (ValueError, RecursionError):
                    lines = []
                book.restore(lines)
            elif self.loading or any(s.stamp == stamp for s in self.slots.values()):
                book.restore([])
            self.stamp = stamp
            self.loading = False
