"""Install the original bubble in the spare emotion tile without replacing story art."""

from pathlib import Path

from archive import entries, repack_frames, unpack

ASSETS = Path(__file__).resolve().parent
BUBBLE = 37


def change_tiles(raw, tile, sprite):
    # Both resolutions use an 8 by 8 grid with 16-bit pixels.
    if len(raw) != 128 * tile * tile or len(sprite) != 2 * tile * tile:
        raise ValueError("Unexpected sprite dimensions")
    result = bytearray(raw)
    x, y = BUBBLE % 8, BUBBLE // 8
    for j in range(tile):
        row = ((y * tile + j) * 8 + x) * tile * 2
        result[row : row + tile * 2] = sprite[j * tile * 2 : (j + 1) * tile * 2]
    return bytes(result)


def build_art(directory, archive):
    for entry in entries(directory):
        if entry.name in ("h_emotio._ch", "c_emotio._ch"):
            side = 64 if entry.name.startswith("h") else 32
            old = entry.payload(archive)
            raw = unpack(old, 524288)
            sprite = (ASSETS / f"bubble{side}.argb4444").read_bytes()
            yield entry, repack_frames(old, change_tiles(raw, side, sprite))
