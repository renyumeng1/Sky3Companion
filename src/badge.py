"""A single pass-through Gamescope overlay for the map, speed indicator and notices."""

import json
import math
import os
import subprocess
import sys
import time

os.environ.update(DISPLAY=":0", GDK_BACKEND="x11")
import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from gi.repository import GdkX11 as GdkX11  # register get_xid on the GDK window

from history import Journal, Voices
from history_ui import Art, draw_review
from map_ui import _draw_chamfered_bar, _draw_text_centered, draw_map
from navigation import Navigator
from overview_ui import draw_overview
from records import Records
from runtime import ROOT, channel_path, current, game_folder


class ReviewLease:
    """Let the game's own message loop resume on close, crash or lost focus."""

    def __init__(self):
        channel = channel_path()
        self.path = channel.with_suffix(".review") if channel else None
        self.fd = None
        self.next = 0

    def refresh(self, now):
        if not self.path or now < self.next:
            return
        self.next = now + 0.15
        try:
            if self.fd is None:
                self.fd = os.open(
                    self.path, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600
                )
            os.utime(self.fd)
        except OSError:
            self.release()

    def release(self):
        self.next = 0
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
            self.path.unlink(missing_ok=True)


def gear(c, sprite):
    def rotor():
        c.scale(100 / 256, 100 / 256)
        c.set_source_surface(sprite, -128, -130)
        c.get_source().set_filter(cairo.FILTER_GOOD)
        c.paint()

    c.save()
    c.rotate(time.monotonic() * math.tau / 6)
    rotor()
    c.restore()
    c.save()
    c.arc(0, 0, 10, 0, math.tau)
    c.clip()
    rotor()
    c.restore()
    c.move_to(-220, -14)
    c.line_to(-62, -14)
    c.line_to(-45, 14)
    c.line_to(-204, 14)
    c.close_path()
    c.set_line_width(2)
    c.set_source_rgba(0.09, 0.15, 0.23, 0.92)
    c.stroke_preserve()
    c.set_source_rgba(1, 0.99, 0.92, 0.98)
    c.fill()
    c.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_source_rgb(0.13, 0.25, 0.36)
    c.set_font_size(14)
    c.move_to(-204, 5)
    c.show_text("High-Speed Mode")


class Overlay:
    def __init__(self):
        self.book = Journal()
        self.records = Records()
        self.lease = ReviewLease()
        self.art = Art(game_folder())
        self.voices = Voices(game_folder())
        self.last_command = 0.0
        self.focused = False
        self.fast = False
        self.notice = ""
        self.until = 0
        self.hide_after = 0
        self.radius = 18
        self.overview = False
        self.large = False
        self.height = 1200
        self.previous = None
        self.tile = None
        self.last_poll = 0
        self.data = b""
        self.nav = None
        try:
            self.nav = Navigator()
        except (ValueError, OSError) as exc:
            print("Map unavailable:", exc, flush=True)
        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ROOT / "gear.png"), 256, 256, True)
        self.sprite = Gdk.cairo_surface_create_from_pixbuf(pix, 1, None)
        window = self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        window.set_title("Sky3Companion")
        window.set_accept_focus(False)
        window.set_focus_on_map(False)
        window.set_decorated(False)
        window.set_app_paintable(True)
        screen = window.get_screen()
        window.set_visual(screen.get_rgba_visual())
        desktop = screen.get_root_window()
        w, h = desktop.get_width(), desktop.get_height()
        self.scale = w / 1920
        self.height = h / self.scale
        self.side = 306
        window.set_default_size(w, h)
        window.move(0, 0)
        window.connect("draw", self.draw)
        window.realize()
        win = window.get_window()
        win.set_pass_through(True)
        for name in ("GAMESCOPE_NO_FOCUS", "STEAM_OVERLAY"):
            subprocess.run(
                ["xprop", "-id", hex(win.get_xid()), "-f", name, "32c", "-set", name, "1"],
                check=True,
            )
        GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, self.command)
        GLib.timeout_add(42, self.tick)

    def draw(self, _, c):
        c.set_operator(cairo.OPERATOR_SOURCE)
        c.set_source_rgba(0, 0, 0, 0)
        c.paint()
        c.set_operator(cairo.OPERATOR_OVER)
        c.scale(self.scale, self.scale)
        if self.book.opened and self.focused:
            line = self.book.selected
            draw_review(
                c, self.height, self.book, self.art, bool(line and self.voices.resolve(line.voice))
            )
            return True
        if self.tile:
            c.save()
            if self.large:
                c.scale(1920 / self.tile.get_width(), self.height / self.tile.get_height())
            else:
                c.translate(5, 8)
                c.scale(self.side / self.tile.get_width(), self.side / self.tile.get_height())
            c.set_source_surface(self.tile, 0, 0)
            c.paint()
            c.restore()
        if self.fast:
            c.save()
            c.translate(1851, 71)
            gear(c, self.sprite)
            c.restore()
        if self.notice:
            _draw_chamfered_bar(c, 702, 82, 516, 50, 14, 1.3, True)
            _draw_text_centered(
                c, self.notice, 960, 107, 22, (1, 0.97, 0.86, 0.99), bold=True, shadow=True
            )
        return True

    def review(self, action):
        if action == "close":
            self.lease.release()
            self.voices.stop()
            if self.book.opened:
                self.book.move("close")
                self.previous = self.tile = None
                self.large = self.overview = False
                self.last_poll = 0
                self.window.queue_draw()
            return
        if not self.focused:
            return
        if action == "open":
            self.until = 0
            self.notice = ""
            self.overview = False
            self.last_command = time.monotonic()
            self.lease.refresh(self.last_command)
            self.observe(current())
        if action == "play":
            self.voices.play(self.book.selected)
        else:
            self.voices.stop()
            self.book.move(action)
        self.window.queue_draw()

    def observe(self, frame):
        previous = self.book.lines
        self.records.sync(frame, self.book)
        if frame and frame.dialogue and frame.dialogue != self.book.last:
            for sample in frame.recent:
                self.book.observe(sample)
        if self.book.opened and previous is not self.book.lines:
            self.window.queue_draw()

    def finish(self):
        self.lease.release()
        self.voices.stop()

    def command(self, *_):
        data = os.read(sys.stdin.fileno(), 4096)
        if not data:
            Gtk.main_quit()
            return False
        self.data += data
        while b"\n" in self.data:
            line, self.data = self.data.split(b"\n", 1)
            event = json.loads(line)
            self.focused = bool(event.get("focus", self.focused))
            self.fast = bool(event.get("fast", self.fast))
            if event.get("review") or not self.focused:
                self.review(event.get("review") if self.focused else "close")
            if event.get("alive"):
                self.last_command = time.monotonic()
                if len(event) == 3:
                    continue
            self.radius = event.get("radius", self.radius)
            if event.get("toggle"):
                self.overview = not self.overview
            if event.get("close") or not self.focused:
                self.overview = False
            if "notice" in event:
                self.notice = event["notice"]
                self.until = time.monotonic() + event.get("seconds", 2)
            if not self.focused:
                self.previous = self.tile = None
                self.notice = ""
                self.fast = False
                self.hide_after = time.monotonic() + 0.15
            self.window.queue_draw()
        self.tick()
        return True

    def update_map(self, frame):
        if not (self.radius or self.overview) or not self.nav:
            frame = None
        key = None
        if frame and frame.field:
            key = (
                frame.scene,
                frame.actors,
                frame.flags,
                frame.yaw,
                frame.facing,
                self.radius,
                self.overview,
            )
        else:
            self.overview = False
        if key == self.previous:
            return
        self.previous = key
        was_large = self.large
        self.large = self.overview
        state = (
            (self.nav.overview(frame) if self.large else self.nav.draw_state(frame, self.radius))
            if key
            else None
        )
        self.tile = None
        if state:
            size = round(self.side * self.scale)
            if self.large:
                w, h = round(1920 * self.scale), round(self.height * self.scale)
                tile = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
                draw_overview(cairo.Context(tile), w, h, state)
            else:
                tile = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
                draw_map(cairo.Context(tile), size, state)
            self.tile = tile
        if was_large or self.large:
            self.window.queue_draw()
        else:
            self.window.queue_draw_area(
                0, 0, round((self.side + 16) * self.scale), round((self.side + 20) * self.scale)
            )

    def tick(self):
        if not self.focused:
            self.observe(current())
            if self.window.get_visible() and time.monotonic() >= self.hide_after:
                self.window.hide()
            return True
        now = time.monotonic()
        frame = current()
        self.observe(frame)
        if self.book.opened:
            if now - self.last_command > 1.4:
                self.review("close")
            else:
                self.lease.refresh(now)
                if not self.window.get_visible():
                    self.window.show_all()
                    self.window.queue_draw()
                return True
        if self.notice and now >= self.until:
            self.notice = ""
            self.window.queue_draw()
        if now - self.last_poll >= (0.115 if self.overview else 0.065):
            self.last_poll = now
            self.update_map(frame)
        if self.fast:
            x = 1610
            self.window.queue_draw_area(
                int(x * self.scale), 0, round(310 * self.scale) + 2, round(136 * self.scale) + 1
            )
        # Gamescope can retain the last overlay frame after an X11 unmap.
        # Leave the transparent surface mapped while a game menu is open.
        if (self.tile or self.fast or self.notice) and not self.window.get_visible():
            self.window.show_all()
            self.window.queue_draw()
        return True


if __name__ == "__main__":
    app = Overlay()
    try:
        Gtk.main()
    finally:
        app.finish()
