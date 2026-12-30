"""Draw the log from the player's local face archive and bitmap font."""

import math
import struct
from functools import lru_cache

import cairo

from history import ROWS, glyph
from map_ui import _draw_text_centered as label
from overview_ui import _trace_chamfered_panel as outline
from terrain import Archive

CREAM = (1, 0.986, 0.93, 1)
GOLD = (1, 0.823, 0.423, 1)
PALE = (0.80, 0.88, 0.99, 1)
SILVER = (0.78, 0.82, 0.86, 0.88)
MASK = [bytes((17 * (p >> 4), 17 * (p & 15))) for p in range(256)]


def gradient(x, y, w, h, stops):
    brush = cairo.LinearGradient(x, y, x + w, y + h)
    for offset, color in stops:
        brush.add_color_stop_rgba(offset, *color)
    return brush


def rule(c, x, y, width, color=SILVER):
    c.set_source_rgba(*color)
    c.rectangle(x, y, width, 1.4)
    c.fill()


def sprite(c, image, x, y, size):
    c.save()
    c.translate(x, y)
    c.scale(size / image.get_width(), size / image.get_height())
    c.set_source_surface(image)
    c.get_source().set_filter(cairo.FILTER_BILINEAR)
    c.paint()
    c.restore()


def rows(text, limit=32):
    # Prefer the original line breaks. Reflow only if the panel would overflow.
    result = [[]]
    width = 0
    for value in text:
        advance = 1 if value > 255 else 0.58
        if value == 10 or width + advance > limit:
            result.append([])
            width = 0
        if value != 10:
            result[-1].append(value)
            width += advance
    if len(result) > 3 and 10 in text:
        return rows([v for v in text if v != 10], limit)
    return [row for row in result if row]


class Art:
    def __init__(self, game):
        self.font = None
        self.archive = None
        for size in (40, 36, 32, 48, 24):
            font = game / "rdata" / f"font{size}._da"
            try:
                if font.stat().st_size == 7261 * size**2 // 2:
                    self.font = font.open("rb")
                    self.size = size
                    break
            except OSError:
                continue
        try:
            self.archive = Archive(game, "25")
        except (OSError, ValueError):
            pass

    @lru_cache(maxsize=896)
    def mask(self, value):
        index = glyph(value)
        if index is None or not self.font:
            return None
        n = self.size
        length = n**2 // 2
        try:
            self.font.seek(index * length)
            raw = self.font.read(length)
        except OSError:
            return None
        if len(raw) != length:
            return None
        data = bytearray().join(map(MASK.__getitem__, raw))
        return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_A8, n, n, n)

    @lru_cache(maxsize=24)
    def portrait(self, face):
        if face is None or not self.archive:
            return None
        key = f"h_kao{face:03}._ch" if face < 1000 else f"h_ka{face:04}._ch"
        try:
            raw = self.archive.extract(key)
        except (OSError, ValueError, IndexError, struct.error):
            return None
        if not raw or len(raw) != 256 * 256 * 2:
            return None
        data = bytearray(256 * 256 * 4)
        for i, (v,) in enumerate(struct.iter_unpack("<H", raw)):
            if v & 0x8000:
                off = 4 * i
                data[off] = (v & 31) * 255 // 31
                data[off + 1] = (v >> 5 & 31) * 255 // 31
                data[off + 2] = (v >> 10 & 31) * 255 // 31
                data[off + 3] = 255
        return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, 256, 256, 1024)

    def line(self, c, values, x, y, size, color):
        c.save()
        c.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        c.set_font_size(size * 0.87)
        for val in values:
            mask = self.mask(val) if val > 255 else None
            if mask:
                c.save()
                c.translate(x, y)
                c.scale(size / self.size, size / self.size)
                c.set_source_rgba(0, 0, 0.028, 0.94)
                c.mask_surface(mask, 1.8, 2.3)
                c.set_source_rgba(*color)
                c.mask_surface(mask, 0, 0)
                c.restore()
                x += size
            elif val > 255:
                symbol = val.to_bytes(2, "big").decode("cp932", errors="replace")
                label(c, symbol, x + size * 0.5, y + size * 0.5, size * 0.91, color)
                x += size
            else:
                c.set_source_rgba(*color)
                dx = c.text_extents(chr(val)).x_advance
                c.move_to(x, y + size * 0.85)
                c.show_text(chr(val))
                x += dx
        c.restore()


def speech(c, x, y, scale, color):
    c.save()
    c.translate(x, y)
    c.new_path()
    c.scale(scale, scale)
    c.move_to(-26, -10)
    c.curve_to(-26, -23, 26, -23, 26, -10)
    c.line_to(26, 7)
    c.curve_to(26, 16, 15, 16, 2, 16)
    c.line_to(-12, 25)
    c.line_to(-10, 16)
    c.curve_to(-23, 16, -26, 12, -26, 6)
    c.close_path()
    c.set_source_rgba(*color)
    c.set_line_width(2.8)
    c.stroke()
    for dx in (-11, 0, 11):
        c.arc(dx, -1, 2.8, 0, math.tau)
        c.fill()
    c.restore()


def key(c, x, y, symbol, caption, tint):
    c.save()
    c.set_source_rgba(0.025, 0.045, 0.095, 0.96)
    c.new_path()
    if len(symbol) == 1:
        c.arc(x, y, 20, 0, math.tau)
    else:
        outline(c, x - 40, y - 20, 80, 40, 8)
    c.fill_preserve()
    c.set_source_rgba(*tint)
    c.set_line_width(2.5)
    c.stroke()
    label(c, symbol, x, y - 0.7, 22 if len(symbol) > 1 else 25, tint, True)
    label(c, caption, x + (90 if len(symbol) > 1 else 72), y, 30, CREAM, True)
    c.restore()


def arrows(c, x, y, horizontal, caption):
    for sign in (1, -1):
        c.save()
        c.translate(x + 17 * sign if horizontal else x, y if horizontal else y + 12 * sign)
        if horizontal:
            c.rotate(-math.pi / 2)
        c.move_to(-11, -6 * sign)
        c.line_to(11, -6 * sign)
        c.line_to(0, 7 * sign)
        c.close_path()
        c.set_source_rgba(*PALE)
        c.fill()
        c.restore()
    label(c, caption, x + 79, y, 30, CREAM, True)


def card(c, art, line, y, height, selected):
    x, width = 224, 1442
    c.save()
    outline(c, x, y, width, height, 16)
    c.set_source_rgba(0.06, 0.07, 0.103, 0.93)
    c.fill_preserve()
    c.set_source_rgba(*(GOLD if selected else (0.60, 0.69, 0.78, 0.84)))
    c.set_line_width(3.2 if selected else 1.8)
    c.stroke_preserve()
    c.clip()
    if selected:
        c.set_source(
            gradient(
                x, y, 0, height, [(0, (0.20, 0.31, 0.49, 0.80)), (1, (0.12, 0.18, 0.30, 0.70))]
            )
        )
        c.paint()
    c.rectangle(x, y, width, 53)
    c.set_source(
        gradient(
            x + 180,
            y,
            width - 180,
            0,
            [
                (0, (0.28, 0.37, 0.61, 0.93 if selected else 0.77)),
                (0.74, (0.19, 0.26, 0.43, 0.65)),
                (1, (0.14, 0.21, 0.36, 0.27)),
            ],
        )
    )
    c.fill()
    rule(c, x + 180, y + 53, width - 180, (0.72, 0.83, 1, 0.23))
    # Match the portrait for this expression. Nameless speakers and NPCs
    # without portraits use a speech glyph, never another character's face.
    pic = art.portrait(line.face)
    c.rectangle(x, y, 209, height)
    c.set_source(
        gradient(x, y, 0, height, [(0, (0.08, 0.13, 0.23, 1)), (1, (0.23, 0.31, 0.49, 1))])
    )
    c.fill()
    if pic:
        edge = min(height - 3, 205)
        sprite(c, pic, x + (209 - edge) / 2, y + height - edge, edge)
    else:
        speech(c, x + 104, y + height / 2, 1.53, (0.72, 0.82, 0.97, 0.84))
    c.set_source_rgba(0.79, 0.86, 0.95, 0.50)
    c.rectangle(x + 209, y, 1.5, height)
    c.fill()
    tx = x + 240
    if line.name:
        art.line(c, line.name, tx, y + 8, min(35, 1130 / len(line.name)), GOLD)
    else:
        label(c, "旁白", tx + 34, y + 27, 30, GOLD, True)
    parts = rows(line.text)
    size = min(36, (height - 71) / max(1, len(parts)) / 1.19)
    top = y + 53 + (height - 53 - size * (1 + (len(parts) - 1) * 1.19)) / 2
    for i, part in enumerate(parts):
        art.line(c, part, tx, top + i * size * 1.19, size, CREAM)
    c.restore()
    if selected:
        cy = y + height / 2
        c.move_to(x - 30, cy - 17)
        c.line_to(x - 8, cy)
        c.line_to(x - 30, cy + 17)
        c.close_path()
        c.set_source_rgba(*GOLD)
        c.fill()


def draw_review(c, height, book, art, can_replay, *, keyboard=False):
    c.set_source_rgba(0.005, 0.01, 0.03, 0.49)
    c.paint()
    panel = min(height - 76, 1090)
    y = (height - panel) / 2
    c.save()
    outline(c, 162, y, 1596, panel, 29)
    c.set_source_rgba(0.02, 0.035, 0.072, 0.88)
    c.fill_preserve()
    c.set_source_rgba(*SILVER)
    c.set_line_width(3.4)
    c.stroke_preserve()
    c.clip()
    c.set_source(
        gradient(
            162,
            y,
            1450,
            0,
            [
                (0, (0.17, 0.25, 0.46, 1)),
                (0.52, (0.26, 0.34, 0.55, 0.98)),
                (1, (0.08, 0.13, 0.25, 0.94)),
            ],
        )
    )
    c.rectangle(162, y, 1596, 90)
    c.fill()
    rule(c, 162, y + 89, 1596, SILVER)
    speech(c, 248, y + 46, 0.94, GOLD)
    label(c, "对话回顾", 393, y + 43, 44, CREAM, True)
    total = len(book.lines)
    label(c, f"{book.index + 1}  /  {total}", 1582, y + 45, 32, PALE, True)
    span = panel - 222
    gap = 12
    slot = (span - gap * (ROWS - 1)) / ROWS
    visible = book.visible()
    for j, (idx, entry) in enumerate(visible):
        card(c, art, entry, y + 115 + j * (slot + gap), slot, idx == book.index)
    if total > ROWS:
        c.set_source_rgba(0.41, 0.49, 0.64, 0.40)
        c.rectangle(1701, y + 115, 6, span)
        c.fill()
        thumb = max(38, span * ROWS / total)
        progress = visible[0][0] / (total - ROWS)
        c.set_source_rgba(*GOLD)
        c.rectangle(1698, y + 115 + progress * (span - thumb), 12, thumb)
        c.fill()
    if not total:
        speech(c, 960, height * 0.43, 1.8, PALE)
        label(c, "还没有对话记录", 960, height * 0.53, 42, GOLD, True)
        label(c, "开始交谈后，记录会随存档保留。", 960, height * 0.59, 32, PALE)
    footer = y + panel - 44
    rule(c, 188, footer - 40, 1544, (0.76, 0.85, 1, 0.56))
    if total:
        arrows(c, 295, footer, False, "逐句")
        arrows(c, 558, footer, True, "翻页")
        key(c, 856, footer, "End" if keyboard else "Y", "最新", GOLD)
        if can_replay:
            key(c, 1157, footer, "Enter" if keyboard else "A", "重听", (0.56, 0.96, 0.61, 1))
    key(c, 1507, footer, "Esc" if keyboard else "B", "返回", (1, 0.58, 0.49, 1))
    c.restore()
