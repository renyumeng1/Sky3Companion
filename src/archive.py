"""Falcom ED6 archive frames. Data in, data out. No game resources bundled."""

from collections import defaultdict, deque
from dataclasses import dataclass
from struct import pack, unpack_from

MAX_OUTPUT = 0x100000


@dataclass(frozen=True)
class Entry:
    name: str
    index: int
    size: int
    capacity: int
    offset: int

    def payload(self, archive):
        if self.size == 0 or self.offset + self.size > len(archive):
            raise ValueError(f"Invalid entry: {self.name}")
        return archive[self.offset : self.offset + self.size]


def entries(directory):
    if directory[:6] != b"LB DIR" or len(directory) % 36 != 16:
        raise ValueError("Invalid ED6 archive index")
    for i, p in enumerate(range(16, len(directory), 36)):
        key = directory[p : p + 12].split(b"\0", 1)[0].replace(b" ", b"")
        size, capacity, _, _, offset = unpack_from("<5I", directory, p + 16)
        if key and size:
            yield Entry(key.decode("ascii", "replace").lower(), i, size, capacity, offset)


class _Decoder:
    def __init__(self, raw, limit):
        self.data = iter(raw)
        self.limit = limit
        self.out = bytearray()
        self.bits = self.left = 0

    def add(self, data):
        if len(self.out) + len(data) > self.limit:
            raise ValueError("ED6 output too long")
        self.out.extend(data)

    def copy(self, distance, count):
        if not 1 <= distance <= len(self.out):
            raise ValueError("Invalid back reference in ED6 frame")
        sample = self.out[-distance:][:count]
        self.add((sample * ((count + distance - 1) // distance))[:count])

    def mode1(self):
        distance = 0
        for tag in self.data:
            if tag < 64:
                n = tag if tag < 32 else ((tag & 31) << 8) + next(self.data)
                for _ in range(n):
                    self.out.append(next(self.data))
                if len(self.out) > self.limit:
                    raise ValueError("ED6 literal too long")
            elif tag < 96:
                n = tag & 15
                if tag & 16:
                    n = n * 256 + next(self.data)
                self.add(bytes([next(self.data)]) * (4 + n))
            elif tag < 128:
                self.copy(distance, tag & 31)
            else:
                distance = (tag & 31) * 256 + next(self.data)
                self.copy(distance, 4 + ((tag >> 5) & 3))

    def bit(self):
        if not self.left:
            self.bits = next(self.data) + next(self.data) * 256
            self.left = 16
        self.left -= 1
        result = self.bits & 1
        self.bits >>= 1
        return result

    def number(self, n):
        v = 0
        for _ in range(n % 8):
            v = v * 2 + self.bit()
        for _ in range(n // 8):
            v = v * 256 + next(self.data)
        return v

    def mode2(self):
        next(self.data)
        self.left = 8
        self.bits = next(self.data)
        while True:
            if not self.bit():
                self.add(bytes([next(self.data)]))
                continue
            far = self.bit()
            distance = self.number(13 if far else 8)
            if far and not distance:
                return
            if far and distance == 1:
                n = self.number(12 if self.bit() else 4)
                self.add(bytes([next(self.data)]) * (n + 14))
                continue
            for n in range(2, 6):
                if self.bit():
                    break
            else:
                n = 6 + self.number(3) if self.bit() else 14 + self.number(8)
            self.copy(distance, n)


def unpack(raw, limit=MAX_OUTPUT):
    out = bytearray()
    p = 0
    while True:
        if p + 3 > len(raw):
            raise ValueError("Truncated ED6 frame")
        n = int.from_bytes(raw[p : p + 2], "little")
        if n < 2 or p + n >= len(raw):
            raise ValueError("Invalid ED6 frame size")
        block = raw[p + 2 : p + n]
        r = _Decoder(block, limit - len(out))
        try:
            if block[:1] == b"\0":
                r.mode2()
            else:
                r.mode1()
        except StopIteration:
            raise ValueError("Truncated ED6 block") from None
        out.extend(r.out)
        if not raw[p + n]:
            return bytes(out)
        p += n + 1


def _encode_block(data):
    # LZ references are local to each frame. A 4-byte index bounds search cost.
    out = bytearray()
    index = defaultdict(lambda: deque(maxlen=12))
    pos = literal = 0

    def flush():
        n = pos - literal
        if n:
            out.extend(pack(">H", 0x2000 | n))
            out.extend(data[literal:pos])

    while pos < len(data):
        best = distance = 0
        key = data[pos : pos + 4]
        if len(key) == 4:
            for prev in reversed(index[key]):
                if pos - prev > 8191:
                    break
                n = 4
                while pos + n < len(data) and data[pos + n] == data[prev + n]:
                    n += 1
                if n > best:
                    best, distance = n, pos - prev
                if n > 64:
                    break
        if best:
            flush()
            first = min(best, 7)
            out.extend(pack(">H", 0x8000 | (first - 4) << 13 | distance))
            rest = best - first
            while rest:
                out.append(0x60 | min(31, rest))
                rest -= min(31, rest)
            literal = pos + best
        for j in range(pos, pos + (best or 1)):
            index[data[j : j + 4]].append(j)
        pos += best or 1
        if pos - literal == 8191:
            flush()
            literal = pos
    flush()
    return bytes(out)


def encode(data):
    result = bytearray(b"\x02\x00")
    for i in range(0, len(data), 0x7000):
        block = _encode_block(data[i : i + 0x7000])
        result += b"\1" + pack("<H", len(block) + 2) + block
    result.append(0)
    if unpack(result) != data:
        raise ValueError("Compressed scene did not round-trip")
    return bytes(result)


class _Bits:
    """ED6 mode 2 interleaves flag words and literal bytes."""

    def __init__(self):
        self.raw = bytearray((0, 0))
        self.start = 0
        self.used = 8

    def bit(self, on):
        if self.used == 16:
            self.start = len(self.raw)
            self.raw += b"\0\0"
            self.used = 0
        if on:
            self.raw[self.start + self.used // 8] |= 1 << (self.used % 8)
        self.used += 1

    def number(self, n, width):
        for i in range(width - 1, 8 * (width // 8) - 1, -1):
            self.bit((n >> i) & 1)
        if width >= 8:
            self.raw.append(n & 255)

    def reference(self, distance, count):
        self.bit(1)
        self.bit(distance >= 256)
        self.number(distance, 8 if distance < 256 else 13)
        for length in range(2, 6):
            self.bit(count == length)
            if count == length:
                return
        self.bit(count < 14)
        if count < 14:
            self.number(count - 6, 3)
        else:
            self.raw.append(count - 14)

    def fill(self, n, byte):
        self.bit(1)
        self.bit(1)
        self.number(1, 13)
        self.bit(n >= 30)
        self.number(n - 14, 12 if n >= 30 else 4)
        self.raw.append(byte)

    def finish(self):
        self.bit(1)
        self.bit(1)
        self.number(0, 13)
        return bytes(self.raw)


def _pack2(data):
    out = _Bits()
    indices = defaultdict(lambda: deque(maxlen=80))
    pos = 0
    while pos < len(data):
        run = 1
        while pos + run < len(data) and run < 4109 and data[pos] == data[pos + run]:
            run += 1
        if run >= 14:
            out.fill(run, data[pos])
            n = run
        else:
            n, dist = 1, 0
            if pos + 1 < len(data):
                cap = min(len(data) - pos, 269)
                for prev in reversed(indices[data[pos : pos + 2]]):
                    d = pos - prev
                    if d > 8191:
                        break
                    if data[prev + n] != data[pos + n]:
                        continue
                    length = 2
                    while length < cap and data[prev + length] == data[pos + length]:
                        length += 1
                    if length > n:
                        n, dist = length, d
                    if n == cap:
                        break
            if n < 2:
                out.bit(0)
                out.raw.append(data[pos])
            else:
                out.reference(dist, n)
        for j in range(pos, pos + n):
            indices[data[j : j + 2]].append(j)
        pos += n
    return out.finish()


def repack_frames(raw, modified):
    """Preserve untouched compressed frames, including empty frames."""
    out = bytearray()
    p = start = 0
    while True:
        size = int.from_bytes(raw[p : p + 2], "little")
        if size < 2 or p + size >= len(raw):
            raise ValueError("Broken source frame")
        current = raw[p : p + size]
        orig = unpack(current + b"\0")
        chunk = modified[start : start + len(orig)]
        if chunk == orig:
            out += current
        else:
            encoded = _pack2(chunk)
            out += pack("<H", len(encoded) + 2) + encoded
        start += len(orig)
        out.append(raw[p + size])
        if not raw[p + size]:
            break
        p += size + 1
    if start != len(modified) or unpack(out, len(modified)) != modified:
        raise ValueError("Modified archive failed a verification read")
    return bytes(out)
