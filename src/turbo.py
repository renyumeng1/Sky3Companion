"""Claw A8 per-game input handler, tied to a single launch of the Steam DX9 game."""

import fcntl
import json
import select
import signal
import subprocess
import sys
import threading
import time

from evdev import InputDevice, UInput, list_devices
from evdev import ecodes as e

from bindings import Buttons, ReviewButtons
from quick import Shortcut, Stop, foreground
from reserve import CatchUp
from runtime import B_CANCELLED, ROOT, channel_path, current, process, request_battle

KEYS = {e.KEY_A: "LB", e.KEY_G: "RB", e.KEY_H: "M1", e.KEY_J: "M2"}
KEYBOARD = "InputPlumber Keyboard"
PAD = "Microsoft X-Box 360 pad 0"


PAD_KEYS = {e.BTN_SOUTH: "play", e.BTN_EAST: "back", e.BTN_Y: "last"}
HATS = {e.ABS_HAT0X: ("left", "right"), e.ABS_HAT0Y: ("up", "down")}


class ReviewPad:
    """Consume navigation only on the Suite's virtual pad, never on the keyboard."""

    def __init__(self):
        self.keys = ReviewButtons()
        self.dev = None
        self.hats = {}

    @staticmethod
    def neutral(pad):
        return not pad.active_keys() and all(not pad.absinfo(i).value for i in HATS)

    def grab(self, pad):
        if self.dev or not pad:
            return
        # Let already-held actions reach their matching release in the game.
        if self.neutral(pad):
            try:
                pad.grab()
                self.dev = pad
            except OSError:
                pass

    def release(self, force=False):
        if not self.dev:
            return
        try:
            if not force and not self.neutral(self.dev):
                return
            self.dev.ungrab()
        except (OSError, ValueError):
            pass
        self.dev = None
        self.hats.clear()

    def event(self, event, now):
        if event.type == e.EV_KEY and event.value != 2 and event.code in PAD_KEYS:
            return self.keys.change(PAD_KEYS[event.code], bool(event.value), now)
        if event.type == e.EV_ABS and event.code in HATS:
            old = self.hats.pop(event.code, None)
            if old:
                self.keys.change(old, False, now)
            if event.value:
                direction = HATS[event.code][int(event.value > 0)]
                self.hats[event.code] = direction
                return self.keys.change(direction, True, now)


class HUD:
    def __init__(self):
        self.child = None
        self.last = None
        self.retry = 0

    def send(self, focus, fast, **message):
        status = (focus, fast)
        if not self.child or self.child.poll() is not None:
            if time.monotonic() < self.retry:
                return
            self.retry = time.monotonic() + 3
            self.child = subprocess.Popen(
                [sys.executable, "-B", str(ROOT / "badge.py")], stdin=subprocess.PIPE
            )
            self.last = None
        if not message and status == self.last:
            return
        try:
            self.child.stdin.write(
                (json.dumps(dict(focus=focus, fast=fast, **message)) + "\n").encode()
            )
            self.child.stdin.flush()
            if self.last != status:
                (ROOT / "state").write_text("on" if fast and focus else "off")
            self.last = status
        except BrokenPipeError:
            self.last = None

    def close(self):
        if self.child:
            try:
                self.child.stdin.close()
            except BrokenPipeError:
                pass
        (ROOT / "state").write_text("off")


class Worker:
    def __init__(self, load):
        self.abort = threading.Event()
        self.result = ""
        self.thread = threading.Thread(target=self.run, args=(load,))
        self.thread.start()

    def run(self, load):
        try:
            self.result = Shortcut(load, cancelled=self.abort.is_set).run()
        except Stop as exc:
            self.result = str(exc)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print("Files:", type(exc).__name__, flush=True)
            self.result = "操作已中止，请检查游戏菜单"


def connect(devices):
    for path in list_devices():
        try:
            dev = InputDevice(path)
        except OSError:
            continue
        if dev.name in (KEYBOARD, PAD) and dev.name not in devices:
            devices[dev.name] = dev
        else:
            dev.close()


def watch(out, game):
    devices = {}
    hud = HUD()
    buttons = Buttons()
    worker = None
    review = ReviewPad()
    heartbeat = 0
    last_battle = 0
    try:
        reserve = CatchUp()
    except (ValueError, OSError) as exc:
        print("Reserve:", exc, flush=True)
        reserve = None
    focused = turbo = rt = False
    check = scan = 0

    def send(code, down):
        out.write(e.EV_KEY, code, int(down))
        out.syn()

    def reset():
        nonlocal turbo, rt
        if review.keys.opened:
            hud.send(False, False, review="close")
        review.release(force=True)
        review.keys = ReviewButtons()
        if worker:
            worker.abort.set()
        if turbo:
            send(e.KEY_T, False)
        if buttons.aux:
            send(e.KEY_M, False)
        buttons.reset()
        turbo = rt = False

    def review_action(action):
        nonlocal heartbeat
        if not action:
            return
        if action == "battle":
            buttons.interrupt()
            dispatch(action)
            return
        if action == "open":
            buttons.interrupt()
            if worker or not focused or not foreground():
                review.keys = ReviewButtons()
                return
            # Releases during review go to the log instead of field gestures.
            if buttons.aux:
                dispatch("aux_up")
                buttons.aux = False
            heartbeat = time.monotonic() + 0.32
        if action == "close":
            buttons.reset()
        hud.send(focused, turbo or rt, review=action)

    def keyboard(code, pressed, now):
        key = KEYS[code]
        if key == "RB":
            if pressed and not worker:
                review.grab(devices.get(PAD))
            review.keys.change(key, pressed, now)
        if review.keys.opened:
            if key == "RB" and not pressed:
                buttons.reset()
            return
        dispatch(buttons.change(key, pressed, now))

    def dispatch(action):
        nonlocal turbo, worker
        if action == "aux_up":
            send(e.KEY_M, False)
            return
        if not action or worker or not focused:
            return
        if action in ("turbo", "map", "save", "load", "aux_down", "battle") and not foreground():
            reset()
            return
        if action == "turbo":
            turbo = not turbo
            send(e.KEY_T, turbo)
        elif action in ("aux_down", "battle"):
            frame = current()
            if frame and frame.battle:
                if action == "aux_down":
                    buttons.aux = False
                hud.send(True, turbo or rt, notice=request_battle(frame), seconds=2)
            elif action == "aux_down":
                send(e.KEY_M, True)
        elif action == "map":
            hud.send(True, turbo or rt, toggle=True)
        elif action == "hold":
            hud.send(True, turbo or rt, notice="继续按住一秒，准备读档", seconds=1.3)
        elif action == "ready":
            hud.send(True, turbo or rt, notice="松开读档 · 010", seconds=8)
        elif action == "cancel":
            hud.send(True, turbo or rt, notice="已取消", seconds=1)
        elif action in ("save", "load"):
            if rt:
                hud.send(True, turbo or rt, notice="请先松开 RT")
                return
            if turbo:
                turbo = False
                send(e.KEY_T, False)
            hud.send(
                True,
                False,
                close=True,
                notice="正在读档 · 010" if action == "load" else "正在存档 · 010",
                seconds=28,
            )
            worker = Worker(action == "load")

    try:
        while game.exists():
            now = time.monotonic()
            if now >= check:
                check = now + 0.32
                focused = foreground()
                if not focused:
                    reset()
            if len(devices) < 2 and now >= scan:
                scan = now + 1
                connect(devices)
            if review.keys.opened:
                if not hud.child or hud.child.poll() is not None or PAD not in devices:
                    reset()
                elif now >= heartbeat:
                    heartbeat = now + 0.32
                    hud.send(focused, turbo or rt, alive=True)
                review_action(review.keys.tick(now))
            if not (review.keys.opened or review.keys.rb):
                review.release()
            elif not review.dev and PAD in devices:
                try:
                    review.grab(devices[PAD])
                except OSError:
                    reset()
            if worker and not worker.thread.is_alive():
                hud.send(focused, False, notice=worker.result or "操作已停止", seconds=3)
                worker = None
            if focused and not worker and reserve:
                message = reserve.poll()
                if message:
                    hud.send(focused, turbo or rt, notice=message, seconds=4)
            if focused and not worker and not review.keys.opened:
                frame = current()
                if frame and frame.battle != last_battle:
                    last_battle = frame.battle
                    if last_battle == B_CANCELLED:
                        hud.send(True, turbo or rt, notice=frame.battle_hint, seconds=2)
            dispatch(buttons.tick(now))
            hud.send(focused, turbo or rt)
            timeout = 0.04 if worker or buttons.quick or review.dev or review.keys.opened else 0.22
            ready = select.select(list(devices.values()), [], [], timeout)[0]
            for d in sorted(ready, key=lambda dev: dev.name != KEYBOARD):
                try:
                    for event in d.read():
                        if not focused:
                            continue
                        if d.name == PAD and not worker:
                            if review.keys.opened or review.keys.rb:
                                handled = review.event(event, time.monotonic())
                                if handled:
                                    review_action(handled)
                                    continue
                                if review.keys.opened and not (
                                    event.type == e.EV_ABS and event.code == e.ABS_RZ
                                ):
                                    continue
                        if d.name == PAD and event.type == e.EV_ABS and event.code == e.ABS_RZ:
                            rt = event.value >= 128
                            if rt and worker:
                                worker.abort.set()
                        elif event.type == e.EV_KEY and event.value != 2:
                            if worker and event.value:
                                worker.abort.set()
                            if d.name == KEYBOARD and event.code in KEYS:
                                keyboard(event.code, bool(event.value), time.monotonic())
                            elif event.value:
                                buttons.interrupt()
                        elif (
                            d.name == PAD
                            and event.type == e.EV_ABS
                            and event.code in (e.ABS_HAT0X, e.ABS_HAT0Y)
                            and event.value
                        ):
                            buttons.interrupt()
                            if worker:
                                worker.abort.set()
                except OSError:
                    reset()
                    devices.pop(d.name)
                    d.close()
    finally:
        reset()
        if worker:
            worker.thread.join(1)
        hud.close()
        for dev in devices.values():
            dev.close()


def stop(*_):
    raise SystemExit


def main():
    signal.signal(signal.SIGTERM, stop)
    with (ROOT / "active.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        path = channel_path()
        game = None
        try:
            for _ in range(180):
                game = process()
                if game:
                    break
                time.sleep(0.5)
            if not game:
                return
            keys = {
                e.KEY_T,
                e.KEY_M,
                e.KEY_SPACE,
                e.KEY_ENTER,
                *range(e.KEY_Q, e.KEY_P + 1),
                *range(e.KEY_A, e.KEY_L + 1),
            }
            with UInput({e.EV_KEY: sorted(keys)}, name="Sky3 Turbo") as output:
                watch(output, game)
        finally:
            if path and (not game or not game.exists()):
                path.with_suffix(".levels").unlink(missing_ok=True)
                path.with_suffix(".review").unlink(missing_ok=True)
                path.with_suffix(".battle").unlink(missing_ok=True)
                path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
