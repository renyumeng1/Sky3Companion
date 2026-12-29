"""Local telemetry from the Sky3Companion LB-ARK plug-in. No save snapshots."""

import math
import os
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAGIC = 0x33434B53
HEADER = struct.Struct("<6I2f24I")
ACTOR = struct.Struct("<I3f")
END_ACTORS = HEADER.size + ACTOR.size * 128
END_FLAGS = END_ACTORS + 0x600
PROGRESS = struct.Struct("<6I16H")
END_PROGRESS = END_FLAGS + PROGRESS.size
DIALOGUE = struct.Struct("<4I64s2048s")
RECENT = 4
END_DIALOGUE = END_PROGRESS + RECENT * DIALOGUE.size
SIZE = END_DIALOGUE + 8
SIZES = (SIZE, END_PROGRESS + 4, END_FLAGS + 4)


@dataclass(frozen=True)
class Utterance:
    serial: int
    speaker: bytes
    text: bytes
    face: int
    revision: int = 0


@dataclass(frozen=True)
class Frame:
    tick: int
    scene: int
    lock: int
    control: int
    restriction: int
    yaw: float
    facing: float
    ui: tuple
    actors: tuple
    flags: bytes
    progress: tuple = ()
    dialogue: Utterance | None = None
    paused: bool = False
    recent: tuple = ()

    @property
    def player(self):
        return self.actors[0][1:]

    def flag(self, n):
        if not 0 <= n < len(self.flags) * 8:
            return False
        return bool(self.flags[n >> 3] & (1 << (n & 7)))

    @property
    def field(self):
        return (
            self.scene >> 16 == 0x21
            and self.control & 0x80A0 == 0x8000
            and not self.ui[1]
            and not self.ui[4]
            and not self.ui[7]
            and self.ui[16] & 255 == 0
            and not self.ui[17] & 255
            and not self.ui[12]
            and not self.actors[0][0] & 128
        )


def decode(buf):
    if len(buf) not in SIZES:
        return None
    magic, tick, scene, lock, control, restriction, yaw, facing, *ui = HEADER.unpack_from(buf)
    if magic != MAGIC or tick != struct.unpack_from("<I", buf, len(buf) - 4)[0]:
        return None
    actors = tuple(ACTOR.iter_unpack(memoryview(buf)[HEADER.size : END_ACTORS]))
    if not all(math.isfinite(n) and abs(n) < 100000 for n in (*actors[0][1:], yaw, facing)):
        return None
    recent = []
    paused = False
    if len(buf) == SIZE:
        paused = struct.unpack_from("<I", buf, END_DIALOGUE)[0] == 1
        for serial, n, face, rev, name, text in DIALOGUE.iter_unpack(
            memoryview(buf)[END_PROGRESS:END_DIALOGUE]
        ):
            if serial and rev and 0 < n <= len(text):
                recent.append(Utterance(serial, name.split(b"\0", 1)[0], text[:n], face, rev))
        recent.sort(key=lambda msg: msg.revision)
    return Frame(
        tick,
        scene,
        lock,
        control,
        restriction,
        yaw,
        facing,
        tuple(ui),
        actors,
        buf[END_ACTORS:END_FLAGS],
        PROGRESS.unpack_from(buf, END_FLAGS) if len(buf) >= END_PROGRESS + 4 else (),
        recent[-1] if recent else None,
        paused,
        tuple(recent),
    )


def channel_path():
    name = os.environ.get("SKY3_CHANNEL", "")
    if not re.fullmatch("[A-Za-z0-9]{12}", name):
        return None
    return Path("/dev/shm") / ("sky3-" + name)


def current(path=None):
    file = path or channel_path()
    if not file:
        return None
    try:
        with file.open("rb") as f:
            st = os.fstat(f.fileno())
            if (
                st.st_uid != os.getuid()
                or st.st_size not in SIZES
                or not -0.2 <= time.time() - st.st_mtime < 0.6
            ):
                return None
            return decode(f.read(SIZE))
    except OSError:
        return None


def game_folder():
    if os.getenv("SKY3_GAME"):
        return Path(os.environ["SKY3_GAME"])
    return Path.home() / ".local/share/Steam/steamapps/common/Trails in the Sky the 3rd"


def process():
    for f in Path("/proc").glob("[0-9]*/comm"):
        try:
            if f.read_bytes().lower().startswith(b"ed6_win3"):
                return f
        except OSError:
            continue
