"""Supply the local game growth table and remember who has been deployed.

The native plugin updates only the live reserve members. Only the game opens
save files for writing, including ordinary saves and the quick-save slot.
"""

import struct
import time

from accounts import save_folder
from install import fingerprint, replace
from quick import SAVE_BYTES
from runtime import ROOT, channel_path, current, game_folder
from terrain import Archive

MAGIC = 0x314C4B53
GROWTH_SHA256 = "6ef4df5004ba7eb20213224f243ea2a8695aa1c0e6bb1ad1db1116b4fbfcb405"
TEAM = struct.Struct("<16I")


def growth_rows(game):
    raw = Archive(game, "22").extract("t_status._dt")
    if not raw or len(raw) != 61902 or fingerprint(raw) != GROWTH_SHA256:
        raise ValueError("unsupported growth table")
    result = bytearray()
    for start in struct.unpack_from("<16H", raw):
        first = start + 22 * (90 - 3)
        rows = raw[first : first + 22 * 61]
        if len(rows) != 22 * 61 or any(
            lv != 90 + i for i, (lv,) in enumerate(struct.iter_unpack("<H20x", rows))
        ):
            raise ValueError("invalid character growth rows")
        result.extend(rows)
    return bytes(result)


def party_mask(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != SAVE_BYTES:
        return 0
    with path.open("rb") as f:
        f.seek(0x1F42C)
        data = f.read(TEAM.size)
        f.seek(0x26BF4)
        scene = f.read(4)
    if len(data) != TEAM.size or scene[2:] != b"\x21\0":
        return 0
    mask = 0
    for member in TEAM.unpack(data):
        if member == 255:
            continue
        if member >= 16 or mask & (1 << member):
            return 0
        mask |= 1 << member
    return mask


def observed(folder, history):
    known = 0
    if history.is_file() and not history.is_symlink():
        for token in history.read_text().split():
            if token.isdecimal() and 0 <= int(token) < 16:
                known |= 1 << int(token)
    for pattern in ("SVDAT[0-9][0-9][0-9].SAV", "Auto[0-9].sav"):
        for path in folder.glob(pattern):
            try:
                known |= party_mask(path)
            except OSError:
                continue
    return known


class CatchUp:
    def __init__(self, folder=None, root=ROOT, *, send_table=None, game=None):
        folder = folder or save_folder()
        channel = channel_path()
        self.poll_at = 0
        self.serial = 0
        self.known = 0
        self.channel = None
        self.warned = False
        self.started = time.monotonic()
        if not folder or (not channel and not send_table):
            return
        self.history = root / ("seen-" + folder.parents[2].name)
        self.known = observed(folder, self.history)
        table = struct.pack("<II", MAGIC, self.known) + growth_rows(game or game_folder())
        if send_table:
            send_table(table)
        else:
            replace(channel.with_suffix(".levels"), table)
        self.channel = channel

    def poll(self, frame=None):
        now = time.monotonic()
        if (
            (not self.channel and frame is None)
            or now < self.poll_at
            or not hasattr(self, "history")
        ):
            return
        self.poll_at = now + 0.4
        frame = frame or current(self.channel)
        if not frame or not frame.progress:
            return
        status, seen, _, serial, changed, target, *_ = frame.progress
        if (
            frame.field
            and not self.warned
            and (status == 2 or (not status and now - self.started > 15))
        ):
            self.warned = True
            print("Reserve: game roster unavailable", flush=True)
        if seen & ~self.known and seen < 65536:
            known = self.known | seen
            text = " ".join(str(i) for i in range(16) if known & (1 << i))
            try:
                replace(self.history, text.encode())
            except OSError:
                print("Reserve: could not remember party", flush=True)
            self.known = known
        if serial and serial != self.serial:
            self.serial = serial
            if changed and 90 <= target <= 150:
                return f"{changed.bit_count()} 名后备队友已升到 {target} 级"
