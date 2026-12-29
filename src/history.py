"""Keep only text that has reached the game's print cursor."""

import re
import shutil
import subprocess
from dataclasses import dataclass

from runtime import Utterance

LIMIT = 200
ROWS = 4
COMMAND = re.compile(rb"#(-?[0-9]{1,10})([A-Za-z])")
# The Latin and kana rows in the installed bitmap font have different widths.
ROW_START = {0x81: 96, 0x82: 280, 0x83: 458, 0x84: 609, 0x87: 736}


def glyph(code):
    """Translate a double-byte game character into a bitmap slot."""
    row, col = divmod(code, 256)
    if not 0x40 <= col <= 0xFC:
        return None
    if row in ROW_START:
        return ROW_START[row] + col - 0x40
    if 0xE0 <= row <= 0xEA:
        row -= 0x40
    if not 0x88 <= row <= 0xAA:
        return None
    slot = 734 + (row - 0x88) * 189 + col - 0x40
    return slot if 0 <= slot < 7261 else None


def tokens(raw):
    """Consume whole characters before interpreting ASCII formatting codes."""
    i = 0
    while i < len(raw):
        b = raw[i]
        i += 1
        if not b:
            break
        if b == 35:
            cmd = COMMAND.match(raw, i - 1)
            if cmd:
                i = cmd.end()
                yield cmd[2], int(cmd[1])
                continue
            if re.fullmatch(rb"-?[0-9]*", raw[i:]):
                break  # still printing a command
        if 0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC:
            if i >= len(raw):
                break
            if 0x40 <= raw[i] <= 0xFC:
                yield b"text", b * 256 + raw[i]
                i += 1
        elif b in (2, 3):
            yield b"end", 0
        elif b == 1:
            yield b"text", 10
        elif b in (7, 0x1F):
            i += 1 if b == 7 else 2
        elif 0x20 <= b < 0x7F:
            yield b"text", b


@dataclass(frozen=True)
class Line:
    name: tuple
    text: tuple
    face: int | None
    voice: int | None


def pages(sample: Utterance):
    name = tuple(v for k, v in tokens(sample.speaker) if k == b"text" and v != 10)
    face = sample.face if 0 < sample.face < 2000 else None
    voice = None
    body = []
    for kind, value in (*tokens(sample.text), (b"end", 0)):
        if kind == b"F":
            face = value if 0 <= value < 9999 else None
        elif kind == b"v":
            voice = value if value > 0 else None
        elif kind == b"text":
            body.append(value)
        elif kind == b"end" and body:
            while body and body[-1] in (10, 32, 0x8140):
                body.pop()
            if body:
                yield Line(name, tuple(body), face, voice)
            voice = None
            body = []


class Journal:
    def __init__(self):
        self.lines = []
        self.last = None
        self.ordered = {}
        self.revision = 0
        self.index = None

    def restore(self, lines):
        # Keep the printer watermark. The previous conversation remains in
        # shared memory after a load, even when the file is an older save.
        self.lines = list(lines[-LIMIT:])
        self.ordered = {(0, i): line for i, line in enumerate(self.lines)}
        if self.opened:
            self.index = len(self.lines) - 1

    def observe(self, sample):
        if (
            sample is None
            or sample == self.last
            or (sample.revision and sample.revision <= self.revision)
        ):
            return
        self.last = sample
        self.revision = sample.revision
        # The last characters may arrive between the button press and the
        # game's pause. Follow them only if the reader is still at the end.
        at_end = self.index == len(self.lines) - 1
        # Update a printed prefix in place. Keys include the window's dialogue
        # serial, so changing one printer never displaces the other's lines.
        for page, line in enumerate(pages(sample)):
            self.ordered[(sample.serial, page)] = line
        dropped = max(0, len(self.ordered) - LIMIT)
        for _ in range(dropped):
            del self.ordered[next(iter(self.ordered))]
        self.lines = list(self.ordered.values())
        if at_end:
            self.index = len(self.lines) - 1
        elif self.opened:
            self.index = min(max(0, self.index - dropped), len(self.lines) - 1)

    @property
    def opened(self):
        return self.index is not None

    @property
    def selected(self):
        if self.opened and 0 <= self.index < len(self.lines):
            return self.lines[self.index]

    def move(self, action):
        if action == "close":
            self.index = None
        elif action == "open":
            if not self.opened:
                self.index = len(self.lines) - 1
        elif self.opened:
            step = {"up": -1, "down": 1, "left": -ROWS, "right": ROWS, "last": LIMIT}
            self.index = min(len(self.lines) - 1, max(0, self.index + step.get(action, 0)))

    def visible(self):
        if not self.opened:
            return []
        start = max(0, min(self.index - 1, len(self.lines) - ROWS))
        return list(enumerate(self.lines[start : start + ROWS], start))


class Voices:
    """Resolve only the current line's local SoraVoice clip, without loading its DLL."""

    def __init__(self, game):
        self.folder = game / "voice" / "ogg"
        self.player = shutil.which("pw-play")
        self.proc = None
        self.table = None

    def resolve(self, number):
        if not self.player or not number or number < 0 or not self.folder.is_dir():
            return None
        if number >= 10_000_000:
            key = f"{number:010}".encode()
        else:
            if self.table is None:
                self.table = b""
                source = self.folder.parent / "ed_voice.dll"
                try:
                    if not source.is_symlink() and source.stat().st_size < 12_000_000:
                        data = source.read_bytes()
                        start = data.find(b"0010000001\0000010000002\0000010000003\000")
                        if start >= 0:
                            self.table = data[start : start + 11 * 101070]
                except OSError:
                    pass
            key = self.table[number * 11 : number * 11 + 10]
        if re.fullmatch(rb"[0-9]{10}", key):
            path = self.folder / ("ch" + key.decode() + ".ogg")
            if path.is_file() and not path.is_symlink():
                return path
        return None

    def stop(self):
        if self.proc:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(0.12)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
            self.proc = None

    def play(self, line):
        self.stop()
        path = self.resolve(line.voice) if line else None
        if not path:
            return False
        try:
            self.proc = subprocess.Popen(
                [self.player, "--volume=0.65", str(path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False
