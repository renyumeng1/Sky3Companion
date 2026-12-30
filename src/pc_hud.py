"""Windows presentation using the same map, character, and journal renderers."""

import time

import cairo

from history import Voices
from history_ui import Art, draw_review
from map_ui import _draw_chamfered_bar, _draw_text_centered, draw_map, gear
from navigation import Navigator
from overview_ui import draw_overview
from runtime import ROOT


class WindowsVoices(Voices):
    def __init__(self, game):
        super().__init__(game)
        self.player = "miniaudio"

    def stop(self):
        if self.proc:
            self.proc.close()
            self.proc = None

    def play(self, line):
        self.stop()
        path = self.resolve(line.voice) if line else None
        if not path:
            return False
        try:
            import miniaudio
        except (OSError, ImportError):
            return False

        try:
            stream = miniaudio.stream_file(str(path))
            self.proc = miniaudio.PlaybackDevice()
            self.proc.start(stream)
            return True
        except (OSError, miniaudio.MiniaudioError, RuntimeError, ValueError, StopIteration):
            self.stop()
            return False


def canvas(width, height):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    return surface, cairo.Context(surface)


class Hud:
    def __init__(self, game, channel):
        self.channel = channel
        self.art = Art(game)
        self.voices = WindowsVoices(game)
        self.nav = Navigator(game)
        self.sprite = cairo.ImageSurface.create_from_png(str(ROOT / "gear.png"))
        self.radius = 18
        self.reset()

    def reset(self):
        self.overview = False
        self.fast = False
        self.notice = ""
        self.until = self.next_gear = self.next_map = 0.0
        self.previous = self.notice_key = None
        self.voices.stop()

    def notify(self, text, seconds=2):
        self.notice = text
        self.until = time.monotonic() + seconds

    def update(self, frame, book, keyboard, height, now):
        if book.opened:
            key = ("history", height, book.index, book.revision, keyboard, id(book.lines))
            if key != self.previous:
                line = book.selected
                replay = bool(line and self.voices.resolve(line.voice))
                tile, ctx = canvas(1920, height)
                draw_review(ctx, height, book, self.art, replay, keyboard=keyboard)
                self.channel.show(0, tile, 0, 0, height, 3)
                self.previous = key
        elif now >= self.next_map:
            self.next_map = now + 1 / 30
            self.map(frame, keyboard, height)
        if self.fast and not book.opened:
            if now >= self.next_gear:
                self.next_gear = now + 1 / 25
                tile, ctx = canvas(304, 128)
                ctx.translate(242, 64)
                gear(ctx, self.sprite)
                self.channel.show(1, tile, 1609, 7, height, 4)
        else:
            self.channel.show(1)
        text = self.notice if now < self.until else ""
        if (text, height) != self.notice_key:
            if text:
                tile, ctx = canvas(672, 80)
                _draw_chamfered_bar(ctx, 10, 12, 652, 56, 14, 1.3, True)
                _draw_text_centered(ctx, text, 336, 40, 24, (1, 0.97, 0.86, 0.99), bold=True)
                self.channel.show(2, tile, 624, 68, height, 5)
            else:
                self.channel.show(2)
            self.notice_key = (text, height)

    def map(self, frame, keyboard, height):
        if not frame.field:
            self.overview = False
        if not frame.field or not (self.radius or self.overview):
            self.channel.show(0)
            self.previous = None
            return
        key = (
            frame.scene,
            frame.actors,
            frame.flags,
            frame.yaw,
            frame.facing,
            height,
            self.radius,
            self.overview,
            keyboard,
        )
        if key == self.previous:
            return
        if self.overview:
            state = self.nav.overview(frame, "按 Tab 收起" if keyboard else "轻按 RB 收起")
            if state:
                tile, ctx = canvas(1920, height)
                draw_overview(ctx, 1920, height, state)
                self.channel.show(0, tile, 0, 0, height, 2)
        else:
            state = self.nav.draw_state(frame, self.radius)
            if state:
                tile, ctx = canvas(306, 306)
                draw_map(ctx, 306, state)
                self.channel.show(0, tile, 5, 8, height, 1)
        if not state:
            self.channel.show(0)
        self.previous = key
