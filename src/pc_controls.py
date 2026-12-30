"""Foreground-only Windows shortcuts. No keyboard or controller APIs here."""

from bindings import HOLD_SECONDS

# Lower 16 bits match XInput. The top bits are individual game shortcuts.
UP, DOWN, LEFT, RIGHT, START, VIEW = 1, 2, 4, 8, 16, 32
LB, RB, A, B, Y = 0x100, 0x200, 0x1000, 0x2000, 0x8000
TAB, TURBO, SAVE, LOAD, LOG, ENTER, ESC, END = (1 << i for i in range(16, 24))
K_UP, K_DOWN, K_LEFT, K_RIGHT, ZOOM, SPACE = (1 << i for i in range(24, 30))
SKIP = 1 << 30
DIRECTIONS = {
    "up": UP | K_UP,
    "down": DOWN | K_DOWN,
    "left": LEFT | K_LEFT,
    "right": RIGHT | K_RIGHT,
}


class Controls:
    def __init__(self):
        self.keyboard = True
        self.reset()

    def reset(self):
        self.previous = None
        self.tap = None
        self.hold = 0
        self.ready = False
        self.repeat = None
        self.next = 0.0

    def tick(self, buttons, now, review=False, busy=False):
        """Return at most one action. A held button after alt-tab is never a press."""
        prev, self.previous = self.previous, buttons
        if prev is None or busy:
            self.tap = self.repeat = None
            self.hold = 0
            return
        new = buttons & ~prev
        if new:
            self.keyboard = bool(new >> 16)
        if self.hold:
            if new & ~self.hold:
                self.hold = 0
                return "cancel"
            elapsed = now - self.since
            if buttons & self.hold != self.hold:
                self.hold = 0
                return "load" if elapsed >= HOLD_SECONDS else "cancel"
            if not self.ready and elapsed >= HOLD_SECONDS:
                self.ready = True
                return "ready"
            return
        if new & RB:
            self.tap = now if buttons == RB else None
        if buttons & ~RB:
            self.tap = None
        if new & LOG or (buttons & RB and new & UP):
            self.tap = self.repeat = None
            return "close" if review else "open"
        if review:
            self.tap = None
            if new & (ESC | B):
                self.repeat = None
                return "close"
            if new & (A | ENTER | SPACE):
                return "play"
            if new & (Y | END):
                return "last"
            for action, mask in DIRECTIONS.items():
                if new & mask:
                    self.repeat = action
                    self.next = now + 0.42
                    return action
            if self.repeat and not buttons & DIRECTIONS[self.repeat]:
                self.repeat = None
            if self.repeat and now >= self.next:
                self.next = now + (0.18 if self.repeat in ("left", "right") else 0.105)
                return self.repeat
            return
        if new & SKIP or (buttons & RB and new & DOWN):
            return "battle"
        if new & TURBO or (buttons & LB and buttons & RB and new & (LB | RB)):
            return "turbo"
        if new & SAVE or (buttons & RB and new & VIEW):
            return "save"
        if new & LOAD or (buttons & RB and new & START):
            self.since = now
            self.ready = False
            self.hold = LOAD if new & LOAD else (RB | START)
            return "hold"
        if new & ZOOM:
            return "zoom"
        if new & TAB:
            return "map"
        if self.tap is not None and not buttons & RB:
            elapsed = now - self.tap
            self.tap = None
            if elapsed < 0.26:
                return "map"
