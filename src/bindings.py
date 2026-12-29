"""Gesture decisions only. No access to devices or saves."""

HOLD_SECONDS = 1.0


class Buttons:
    def __init__(self):
        self.reset()

    def reset(self):
        self.down = set()
        self.map_tap = False
        self.quick = None
        self.since = 0.0
        self.ready = False
        self.aux = False

    def interrupt(self):
        self.map_tap = False
        self.quick = None
        self.ready = False

    def tick(self, now):
        if self.quick == "load" and not self.ready and now - self.since >= HOLD_SECONDS:
            self.ready = True
            return "ready"

    def change(self, key, pressed, now):
        if pressed == (key in self.down):
            return None
        if pressed:
            self.down.add(key)
            if self.quick:
                self.interrupt()
                return "cancel"
            if self.down == {"LB", "RB"}:
                self.map_tap = False
                return "turbo"
            if key == "RB":
                self.map_tap = len(self.down) == 1
            elif key in ("M1", "M2") and self.down == {"RB", key} and self.map_tap:
                self.map_tap = False
                self.quick = "save" if key == "M1" else "load"
                self.since = now
                if self.quick == "load":
                    return "hold"
            elif self.down == {"M1"}:
                return "turbo"
            elif self.down == {"M2"}:
                self.aux = True
                return "aux_down"
            else:
                self.interrupt()
            return None
        self.down.remove(key)
        if self.quick:
            action = self.quick
            self.interrupt()
            if action == "load" and now - self.since < HOLD_SECONDS:
                return "cancel"
            return action
        if key == "RB" and self.map_tap:
            self.map_tap = False
            return "map"
        if key == "M2" and self.aux:
            self.aux = False
            return "aux_up"
