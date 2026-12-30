"""Bounded Windows game/renderer transport. No polling of other applications."""

import ctypes
import mmap
import re
import struct
import time
from ctypes import wintypes

from quick import Stop
from runtime import SIZE, decode

MAGIC = 0x33504353
FRAME = 256
BOOK = 16384
PIXELS = 65536
TILES = ((1920, 1440), (320, 128), (672, 80))
OFFSETS = [PIXELS]
for w, h in TILES:
    OFFSETS.append(OFFSETS[-1] + 32 + w * h * 4)
BYTES = OFFSETS[-1]
WORD = struct.Struct("<I")
HEADER = struct.Struct("<16I")
TILE = struct.Struct("<8I")
ACTIONS = ("Escape", "space", "Up", "Down", "Left", "Right")
ALIVE, REVIEW, TURBO, KEY, UNTIL, LEVELS, BUSY, BATTLE = range(64, 96, 4)
FOCUS, VIDEO, KEYBOARD, GAMEPAD, ROSTER, PAUSED = 1, 2, 4, 8, 16, 32
WINDOW, NO_IME = 64, 128


class Channel:
    def __init__(self, name, pid):
        if not re.fullmatch(r"Local\\Sky3Companion-\{[a-fA-F0-9-]{36}\}", name):
            raise ValueError("Invalid session")
        self.kernel = k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.OpenProcess.restype = wintypes.HANDLE
        k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        k.GetTickCount.restype = wintypes.DWORD
        self.handle = k.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE only
        if not self.handle:
            raise OSError("Game has already closed")
        self.buffer = mmap.mmap(-1, BYTES, tagname=name)
        if self.get(0) != MAGIC or self.get(4) != pid:
            self.close()
            raise ValueError("Game session mismatch")
        self.shown = [False] * len(TILES)

    def get(self, offset):
        return WORD.unpack_from(self.buffer, offset)[0]

    def put(self, offset, value):
        WORD.pack_into(self.buffer, offset, value & 0xFFFFFFFF)

    def alive(self):
        return self.kernel.WaitForSingleObject(self.handle, 0) == 258  # WAIT_TIMEOUT

    def heartbeat(self):
        self.put(ALIVE, self.kernel.GetTickCount())

    def close(self):
        self.buffer.close()
        self.kernel.CloseHandle(self.handle)

    def read(self):
        for _ in range(3):
            serial = self.get(8)
            if serial & 1:
                continue
            data = self.buffer[FRAME : FRAME + SIZE]
            if serial == self.get(8):
                return decode(data)
        return None

    def levels(self, data):
        if len(data) != 21480:
            raise ValueError("Invalid growth data")
        self.buffer[BOOK : BOOK + len(data)] = data
        self.put(LEVELS, 1)

    def press(self, key):
        if not self.get(12) & FOCUS or not self.get(BUSY):
            raise Stop("游戏不在前台，已停止")
        if not self.get(12) & KEYBOARD:
            raise Stop("请在游戏设置中开启键盘 DirectInput")
        before = self.get(52)
        self.put(KEY, ACTIONS.index(key) + 1)
        self.put(UNTIL, self.kernel.GetTickCount() + 240)
        try:
            limit = time.monotonic() + 0.22
            time.sleep(0.063)
            while before == self.get(52) and time.monotonic() < limit:
                if not self.get(12) & FOCUS or not self.get(BUSY):
                    break
                time.sleep(0.008)
        finally:
            self.put(KEY, 0)
            self.put(UNTIL, 0)
        if not self.get(12) & FOCUS or before == self.get(52):
            raise Stop("游戏没有接收到按键，已停止")

    def show(self, slot, surface=None, x=0, y=0, height=1200, mode=0):
        if surface is None and not self.shown[slot]:
            return
        w = h = 0
        if surface is not None:
            w, h = surface.get_width(), surface.get_height()
            if not (
                0 < w <= TILES[slot][0]
                and 0 < h <= TILES[slot][1]
                and 0 <= x <= 1920 - w
                and 0 <= y <= height - h
                and 1080 <= height <= 1440
                and surface.get_stride() == w * 4
            ):
                raise ValueError("Invalid tile")
            surface.flush()
        offset = OFFSETS[slot]
        odd = (self.get(offset) + 1) | 1
        if odd >= 0xFFFFFFFF:
            odd = 1
        self.put(offset, odd)
        TILE.pack_into(self.buffer, offset, odd, w, h, x, y, height, mode, 0)
        if surface is not None:
            start = offset + TILE.size
            self.buffer[start : start + w * h * 4] = surface.get_data()
        self.put(offset, odd + 1)
        self.shown[slot] = bool(w)

    def release(self):
        for word in (REVIEW, TURBO, KEY, UNTIL, BUSY, BATTLE, ALIVE):
            self.put(word, 0)
        for i in range(len(TILES)):
            self.show(i)
