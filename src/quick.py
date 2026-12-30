"""Checked shortcuts through the game's own Files menu. Never write a .SAV."""

import hashlib
import os
import subprocess
import time
from struct import unpack_from

from accounts import active_user
from runtime import ROOT, current

SAVE_BYTES = 184176
SLOT = 10
UNSELECTED = 0xFFFFFFFF


class Stop(Exception):
    pass


def foreground():
    try:
        r = subprocess.run(
            ["xprop", "-root", "GAMESCOPE_FOCUSED_APP"],
            env={**os.environ, "DISPLAY": ":0"},
            capture_output=True,
            timeout=0.6,
        )
        return r.stdout.strip().endswith(b"= 436670")
    except (OSError, subprocess.TimeoutExpired):
        return False


def digest(path):
    if path.is_symlink():
        raise Stop("快速存档槽位异常")
    try:
        with path.open("rb") as f:
            data = f.read(SAVE_BYTES + 1)
    except FileNotFoundError:
        return ""
    if len(data) != SAVE_BYTES or unpack_from("<I", data, 0x26BF4)[0] >> 16 != 0x21:
        raise Stop("快速存档格式不匹配")
    return hashlib.sha256(data).hexdigest()


class Slot:
    def __init__(self, folder, record, number=SLOT):
        if not 1 <= number <= 999:
            raise ValueError("not a manual save slot")
        self.number = number
        self.page, self.row = divmod(number - 1, 10)
        self.path = folder / f"SVDAT{number:03}.SAV"
        self.record = record

    def check(self, load=False):
        if not self.path.parent.is_dir():
            raise Stop("请先在游戏中手动存一次档")
        owner = self.record.read_text().strip() if self.record.exists() else ""
        stamp = digest(self.path)
        if stamp and owner != stamp:
            raise Stop(f"{self.number:03} 是手动存档，已保留")
        if load and not stamp:
            raise Stop("还没有快速存档")
        return stamp

    def saved(self, old, scene):
        until = time.monotonic() + 2
        while time.monotonic() < until:
            time.sleep(0.09)
            try:
                after = digest(self.path)
                if after and after != old:
                    time.sleep(0.09)
                    b = self.path.read_bytes()
                    if digest(self.path) != after or unpack_from("<I", b, 0x26BF4)[0] != scene:
                        continue
                    tmp = self.record.with_suffix(".new")
                    tmp.write_text(after + "\n")
                    tmp.replace(self.record)
                    return
            except (Stop, OSError):
                continue
        raise Stop(f"未检测到新存档，请检查 {self.number:03}")


def account_slot():
    root, uid = active_user()
    if not uid:
        raise Stop("无法确认当前 Steam 账号")
    return Slot(root / "userdata" / str(uid) / "251150/remote/TC", ROOT / f"quick-{uid}.sha256")


def top(s):
    return (
        (s.ui[1] & 0x46) == 6
        and s.ui[3] < 7
        and not (s.ui[4] & 0x8000)
        and not (s.ui[7] & 0x8000)
        and not s.ui[12]
    )


def files(s):
    return (
        s.ui[0] == 2
        and s.ui[2] == 6
        and (s.ui[4] & 0xB046) == 0xB006
        and s.ui[5] < 4
        and not s.ui[7] & 0x8000
        and not s.ui[12]
    )


def listing(s, action):
    return (
        s.ui[0] == 3
        and s.ui[2] == 6
        and (s.ui[4] & 0x3404) == 0x3404
        and s.ui[5] == s.ui[6] == action
        and (s.ui[7] & 0xA046) == 0xA006
        and s.ui[8] <= 100
        and s.ui[9] < 10
        and not s.ui[12]
    )


def at_slot(s, action, slot):
    return listing(s, action) and s.ui[8] == slot.page and s.ui[9] == s.ui[11] == slot.row


def confirm(s, action, slot):
    # Bit 0x40 is set while the dialog animates in. The cursor already looks
    # valid then, but the game can still ignore the first direction press.
    return (
        s.ui[0] == 3
        and s.ui[2] == 6
        and s.ui[5] == s.ui[6] == action
        and s.ui[8] == slot.page
        and s.ui[9] == s.ui[10] == s.ui[11] == slot.row
        and s.ui[12] & 0x46 == 6
        and s.ui[13] in (0, 1)
        and s.control & 32
    )


def button(key):
    # The game runs on the nested X server. Check focus before every
    # input and always release the key, even on an interrupted operation.
    if not foreground():
        raise Stop("游戏不在前台")
    env = {**os.environ, "DISPLAY": os.environ.get("SKY3_DISPLAY", ":1")}
    name = (
        subprocess.check_output(
            ["xdotool", "getactivewindow", "getwindowname"], env=env, timeout=0.6
        )
        .decode(errors="ignore")
        .lower()
    )
    if "3rd" not in name or "dx9" not in name:
        raise Stop("请回到游戏画面")
    try:
        subprocess.run(["xdotool", "keydown", key], env=env, check=True, timeout=0.6)
        time.sleep(0.063)
    finally:
        subprocess.run(["xdotool", "keyup", key], env=env, check=True, timeout=0.6)


class Shortcut:
    def __init__(self, load, slot=None, cancelled=lambda: False, *, read=None, press=None):
        self.slot = slot or account_slot()
        self.load = bool(load)
        self.action = int(self.load)
        self.cancelled = cancelled
        self.read = read or current
        self.button = press or button
        self.scene = None
        self.deadline = 0

    def guard(self):
        if self.cancelled() or time.monotonic() > self.deadline:
            raise Stop("操作已中止")

    def wait(self, test, seconds=1.6):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.guard()
            s = self.read()
            if s and s.scene != self.scene:
                raise Stop("已切换场景")
            if s and test(s):
                return s
            time.sleep(0.024)
        raise Stop("菜单状态已变化，已停止")

    def press(self, key, test):
        self.guard()
        s = self.read()
        if not s or s.scene != self.scene or not test(s):
            raise Stop("菜单状态已变化，已停止")
        self.button(key)
        time.sleep(0.125)

    def run(self):
        self.deadline = time.monotonic() + 27
        action = self.action
        old = self.slot.check(self.load)
        start = self.read()
        if not start or not start.field or start.lock or start.restriction & 1:
            raise Stop("请在可自由行动时使用")
        self.scene = start.scene
        self.press("Escape", lambda s: s.field and not s.lock)
        s = self.wait(top)
        for _ in range(4):
            if s.ui[3] == 6:
                break
            prev = s.ui[3]
            self.press("Right" if prev >= 3 else "Left", top)
            s = self.wait(lambda v: top(v) and v.ui[3] != prev)
        self.press("space", lambda v: top(v) and v.ui[3] == 6)
        s = self.wait(files)
        if s.ui[5] not in (0, 1):
            raise Stop("未选择存档或载入，已停止")
        if s.ui[5] != action:
            self.press("Down" if action else "Up", files)
            self.wait(lambda v: files(v) and v.ui[5] == action)
        self.press("space", lambda v: files(v) and v.ui[5] == action)

        def is_list(v):
            return listing(v, action)

        s = self.wait(is_list, 3)
        # Never use an autosave, delete, or navigate an unbounded number of pages.
        for _ in range(51):
            page = s.ui[8]
            if page == self.slot.page:
                break
            self.press("Right" if (self.slot.page - page) % 101 <= 50 else "Left", is_list)
            s = self.wait(lambda v: is_list(v) and v.ui[8] != page)
        if s.ui[8] != self.slot.page:
            raise Stop("无法切换到目标存档页")
        for _ in range(6):
            row = s.ui[9]
            if row == self.slot.row:
                break
            self.press("Down" if (self.slot.row - row) % 10 <= 5 else "Up", is_list)
            s = self.wait(lambda v: is_list(v) and v.ui[9] != row)

        def chosen(v):
            return at_slot(v, action, self.slot)

        self.wait(chosen)
        if self.slot.check(self.load) != old:
            raise Stop("存档已更换，已停止")
        self.press("space", chosen)
        if old:

            def dialog(v):
                return confirm(v, action, self.slot)

            s = self.wait(dialog)
            if s.ui[13] == 1:
                self.press("Up", lambda v: dialog(v) and v.ui[13] == 1)
                self.wait(lambda v: dialog(v) and v.ui[13] == 0)
            if self.slot.check(self.load) != old:
                raise Stop("存档已更换，已停止")
            self.press("space", lambda v: dialog(v) and v.ui[13] == 0)
        if self.load:
            loaded = self.slot.path.read_bytes()
            scene = unpack_from("<I", loaded, 0x26BF4)[0]
            stamp = unpack_from("<I", loaded, 20)[0]
            until = time.monotonic() + 6
            while time.monotonic() < until:
                time.sleep(0.10)
                s = self.read()
                if s and s.field and s.scene == scene and s.ui[22] == stamp:
                    return f"已载入快速存档 {self.slot.number:03}"
            raise Stop("请确认读档结果")
        self.slot.saved(old, self.scene)
        self.wait(chosen)
        self.press("Escape", chosen)
        self.wait(files)
        self.press("Escape", files)
        self.wait(top)
        self.press("Escape", top)
        self.wait(lambda v: v.field and not v.lock and not v.restriction & 1)
        return f"已快速存档 · {self.slot.number:03}"
