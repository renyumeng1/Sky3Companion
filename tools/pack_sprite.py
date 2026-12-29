"""Convert our original sprite to ED6's two little-endian ARGB4444 surfaces."""

from pathlib import Path
from subprocess import check_output

ASSETS = Path(__file__).resolve().parent.parent / "src"
for side in (32, 64):
    bgra = check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(ASSETS / "bubble.png"),
            "-vf",
            f"scale={side}:{side}:flags=lanczos",
            "-frames:v",
            "1",
            "-pix_fmt",
            "bgra",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    if len(bgra) != 4 * side * side:
        raise ValueError("Bad frame size")
    packed = bytearray()
    for index in range(0, len(bgra), 4):
        b, g, r, a = [(value + 8) // 17 for value in bgra[index : index + 4]]
        packed.extend((g * 16 + b, a * 16 + r) if a else (0, 0))
    (ASSETS / f"bubble{side}.argb4444").write_bytes(packed)
