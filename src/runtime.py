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

# Same states as native/battle.h. Only accepted for an ordinary encounter.
B_WAIT, B_READY, B_CANCELLED = 3, 4, 8
BATTLE_HINTS = (
    "请在普通遇敌时使用",
    "剧情或特殊战斗，保留对白",
    "正在对话，已取消跳过",
    "等我方行动后跳过战斗",
    "正在跳过战斗",
    "请先返回战斗指令菜单",
    "战斗正在结束",
    "正在跳过战斗",
    "已停止跳过，请重新按键",
)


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
    battle: int = 0

    @property
    def can_skip(self):
        return not self.paused and self.battle in (B_WAIT, B_READY)

    @property
    def battle_hint(self):
        return BATTLE_HINTS[self.battle] if 0 <= self.battle < len(BATTLE_HINTS) else "请手动战斗"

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
            and self.control & 0x480A0 == 0x8000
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
    status = 0
    if len(buf) == SIZE:
        status = struct.unpack_from("<I", buf, END_DIALOGUE)[0]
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
        bool(status & 1),
        tuple(recent),
        status >> 8 if control & 0x40000 else 0,
    )


def channel_path():
    name = os.environ.get("SKY3_CHANNEL", "")
    if not re.fullmatch("[A-Za-z0-9]{12}", name):
        return None
    return Path("/dev/shm") / ("sky3-" + name)


def request_battle(frame):
    """One fresh edge for this SteamOS launch. The plugin rechecks every condition."""
    if not frame.can_skip:
        return frame.battle_hint
    path = channel_path()
    if path:
        try:
            marker = path.with_suffix(".battle")
            marker.unlink(missing_ok=True)
            fd = os.open(marker, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            return frame.battle_hint
        except OSError:
            pass
    return "未收到跳过请求，请再试一次"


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
