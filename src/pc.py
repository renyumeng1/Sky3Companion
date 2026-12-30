"""Windows background renderer. Started and stopped by the DX9 plugin."""

import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from accounts import save_folder
from history import Journal
from pc_bridge import BATTLE, BUSY, FOCUS, KEYBOARD, REVIEW, TURBO, VIDEO, Channel
from pc_controls import Controls
from pc_hud import Hud
from quick import Shortcut, Slot, Stop
from records import Records
from reserve import CatchUp
from runtime import B_CANCELLED, ROOT

LOG = logging.getLogger("sky3")


def state_folder():
    path = Path(os.environ["LOCALAPPDATA"]) / "Sky3Companion"
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("Unexpected local data folder")
    path.mkdir(exist_ok=True)
    return path


class Menu:
    def __init__(self, channel, folder, state):
        self.channel, self.folder, self.state = channel, folder, state
        self.cancel = threading.Event()
        self.thread = None
        self.message = ""

    def start(self, load):
        if not self.folder or self.folder != save_folder():
            raise Stop("无法确认当前 Steam 账号")
        if not self.channel.get(12) & KEYBOARD:
            raise Stop("请在游戏设置中开启键盘 DirectInput")
        self.slot = Slot(self.folder, self.state / f"quick-{self.folder.parents[2].name}.sha256")
        self.slot.check(load)
        self.cancel.clear()
        self.channel.put(BUSY, 1)
        self.thread = threading.Thread(target=self.run, args=(load,), daemon=True)
        self.thread.start()

    def run(self, load):
        try:
            shortcut = Shortcut(
                load,
                self.slot,
                self.cancel.is_set,
                read=self.channel.read,
                press=self.channel.press,
            )
            self.message = shortcut.run()
        except Stop as exc:
            self.message = str(exc)
        except Exception:
            self.message = "存读档已停止，请检查游戏菜单"
            LOG.exception("Quick menu stopped")
        finally:
            self.channel.put(BUSY, 0)

    def poll(self):
        if self.thread and not self.thread.is_alive():
            self.thread = None
            return self.message


class Companion:
    def __init__(self, game, state, channel):
        self.ch = channel
        self.controls = Controls()
        self.hud = Hud(game, channel)
        self.book = Journal()
        folder = save_folder()
        self.records = Records(folder, state)
        self.party = CatchUp(folder, state, send_table=channel.levels, game=game)
        self.menu = Menu(channel, folder, state)
        self.focused = False
        self.snapshot = None
        self.last_stamp = None
        self.next_health = 0
        self.battle = 0
        LOG.info("Windows companion started, save folder detected=%s", bool(folder))

    def action(self, command, frame):
        hud, book = self.hud, self.book
        if command == "turbo":
            if not self.ch.get(12) & KEYBOARD:
                hud.notify("请在游戏设置中开启键盘 DirectInput")
                return
            hud.fast = not hud.fast
        elif command == "battle":
            if frame.can_skip:
                if not self.ch.get(12) & KEYBOARD:
                    hud.notify("请在游戏设置中开启键盘 DirectInput")
                    return
                self.ch.put(BATTLE, frame.tick)
            hud.notify(frame.battle_hint)
        elif command == "zoom":
            choices = (18, 26, 12, 0)
            hud.radius = choices[(choices.index(hud.radius) + 1) % len(choices)]
            hud.overview = False
            hud.notify(
                {18: "小地图 · 标准", 26: "小地图 · 远景", 12: "小地图 · 近景", 0: "已隐藏小地图"}[
                    hud.radius
                ]
            )
        elif command == "map":
            if frame.field:
                hud.overview = not hud.overview
                hud.next_map = 0
        elif command == "open":
            hud.overview = False
            hud.notice = ""
            book.move("open")
        elif command == "play":
            if not hud.voices.play(book.selected):
                hud.notify("这句没有可重听的语音")
        elif command == "close":
            self.ch.put(REVIEW, 0)
            hud.voices.stop()
            hud.previous = None
            hud.next_map = 0
            hud.notice = ""
            book.move("close")
        elif command in ("up", "down", "left", "right", "last"):
            hud.voices.stop()
            hud.notice = ""
            book.move(command)
        elif command in ("save", "load"):
            if not frame.field or frame.lock or frame.restriction & 1:
                hud.notify("请在可自由行动时使用")
                return
            hud.overview = False
            try:
                self.menu.start(command == "load")
                hud.notify("正在快速读档…" if command == "load" else "正在快速存档…", 28)
            except Stop as exc:
                hud.notify(str(exc))
            except OSError:
                hud.notify("无法读取存档，请检查存档目录")
        elif command in ("ready", "hold", "cancel"):
            hud.notify(
                {"ready": "松开读档", "hold": "继续按住一秒，准备读档", "cancel": "已取消"}[
                    command
                ],
                2 if command == "cancel" else 60,
            )

    def blur(self):
        self.focused = False
        self.menu.cancel.set()
        self.ch.release()
        self.book.move("close")
        self.hud.reset()
        self.controls.reset()

    def tick(self, now):
        ch, hud, book = self.ch, self.hud, self.book
        flags = ch.get(12)
        frame = ch.read()
        if frame and self.snapshot != frame.tick:
            self.snapshot = frame.tick
            self.records.sync(frame, book, now)
            for sample in frame.recent:
                book.observe(sample)
            if self.records.stamp and self.last_stamp != self.records.stamp:
                self.last_stamp = self.records.stamp
                LOG.info("Checkpoint history=%d", len(book.lines))
            if message := self.party.poll(frame):
                hud.notify(message)
        if message := self.menu.poll():
            hud.notify(message)
            LOG.info("Quick menu ended: %s", message)
        if not flags & FOCUS or not flags & VIDEO or not frame:
            if self.focused and (not flags & FOCUS or not flags & VIDEO):
                self.blur()
            return
        self.focused = True
        if self.battle != frame.battle:
            self.battle = frame.battle
            if self.battle == B_CANCELLED and not book.opened:
                hud.notify(frame.battle_hint)
        command = self.controls.tick(ch.get(28), now, book.opened, bool(self.menu.thread))
        if command:
            self.action(command, frame)
        width, height = ch.get(16), ch.get(20)
        canvas = max(1080, min(1440, round(height * 1920 / width))) if width else 1200
        ch.put(TURBO, int(hud.fast and not book.opened and not self.menu.thread))
        hud.update(frame, book, self.controls.keyboard, canvas, now)
        # Pause only after a complete readable frame exists.
        ch.put(REVIEW, int(book.opened))

    def run(self):
        try:
            while self.ch.alive():
                now = time.monotonic()
                self.ch.heartbeat()
                self.tick(now)
                if now >= self.next_health:
                    self.next_health = now + 30
                    LOG.info(
                        "Status flags=%x, screen=%dx%d, presents=%d, draws=%d, atlases=%d, poses=%d, history=%d",
                        *(self.ch.get(i) for i in (12, 16, 20, 32, 36, 40, 44)),
                        len(self.book.lines),
                    )
                time.sleep(0.009 if self.focused else 0.035)
        finally:
            self.blur()
            if self.menu.thread:
                self.menu.thread.join(timeout=3)
            if self.hud.art.font:
                self.hud.art.font.close()


def main():
    state = state_folder()
    logger = RotatingFileHandler(
        state / "companion.log", maxBytes=65536, backupCount=1, encoding="utf-8"
    )
    logger.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOG.setLevel(logging.INFO)
    LOG.addHandler(logger)
    try:
        channel = Channel(sys.argv[1], int(sys.argv[2]))
        try:
            Companion(ROOT.parents[1], state, channel).run()
        finally:
            channel.close()
    except Exception:
        LOG.exception("Windows session stopped")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
