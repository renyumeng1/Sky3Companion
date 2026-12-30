"""Build a repeatable SteamOS archive from an explicit list of runtime files."""

import gzip
import hashlib
import io
import re
import sys
import tarfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pc_install as windows
import setup_mod as setup

ROOT = Path(__file__).resolve().parents[1]
PREFIX = f"Sky3Companion-{setup.VERSION}"
ARCHIVE = f"{PREFIX}-SteamOS.tar.gz"
EXECUTABLE = {"install.sh", "uninstall.sh", "src/launch"}
FILES = (
    "README.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "install.sh",
    "uninstall.sh",
    "src/setup_mod.py",
    *(f"src/{name}" for name in setup.FILES),
    f"build/{setup.PLUGIN}",
)
IMAGES = re.compile(rb"(!\[[^]\n]+\]\()(docs/screenshots/[a-z0-9_-]+\.(?:jpg|png))(\))")


def readme(raw):
    # Keep screenshots in the tagged repository, outside the runtime bundle.
    url = "https://raw.githubusercontent.com/renyumeng1/Sky3Companion/"
    pictures = {path.decode() for _, path, _ in IMAGES.findall(raw)}
    if not pictures or raw.count(b"](docs/screenshots/") != len(pictures):
        raise ValueError("Review README image paths")
    for path in pictures:
        setup.regular(ROOT / path)

    def tagged(m):
        version = windows.VERSION if m[2].startswith(b"docs/screenshots/pc-") else setup.VERSION
        return m[1] + f"{url}v{version}/".encode() + m[2] + m[3]

    return IMAGES.sub(tagged, raw)


def contents():
    # Also validate the binary export and launcher with the actual installer.
    # Do not copy its generated game.path or any local installation metadata.
    runtime = setup.package(Path("."))
    data = {}
    for name in FILES:
        rel = PurePosixPath(name)
        if name in data or rel.is_absolute() or ".." in rel.parts or "\\" in name or ":" in name:
            raise ValueError(f"Unsafe package entry {name}")
        path = ROOT / name
        if path.resolve(strict=True) != path or any(p.is_symlink() for p in (path, path.parent)):
            raise ValueError(f"Linked package entry {name}")
        payload = setup.regular(path).read_bytes()
        if rel.name in runtime and payload != runtime[rel.name]:
            raise ValueError(f"File changed during packaging: {name}")
        if rel.suffix not in {".png", ".argb4444", ".dll"}:
            if b"\r" in payload or payload.startswith(b"\xef\xbb\xbf"):
                raise ValueError(f"Expected UTF-8 without BOM and LF endings: {name}")
            payload.decode("utf-8")
        if name in EXECUTABLE and not payload.startswith(b"#!/bin/sh\n"):
            raise ValueError(f"Invalid shell script: {name}")
        if name == "README.md":
            payload = readme(payload)
        data[f"{PREFIX}/{name}"] = (payload, 0o755 if name in EXECUTABLE else 0o644)
    return data


def bundle(entries):
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=buffer, mode="wb", mtime=0, compresslevel=9) as z:
        with tarfile.open(fileobj=z, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, (payload, mode) in sorted(entries.items()):
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                info.mode = mode
                info.mtime = 0
                tar.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def verify(raw, expected):
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        if tar.getnames() != sorted(expected):
            raise ValueError("Unexpected, missing or duplicate files")
        for info in tar.getmembers():
            payload, mode = expected[info.name]
            if not info.isfile() or info.mode != mode or info.size != len(payload):
                raise ValueError(f"Unexpected archive metadata: {info.name}")
            if tar.extractfile(info).read() != payload:
                raise ValueError(f"Archive integrity error: {info.name}")


def main():
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    if out.is_symlink() or out.resolve() != out:
        raise ValueError("Expected local dist directory")
    entries = contents()
    raw = bundle(entries)
    verify(raw, entries)
    path = out / ARCHIVE
    setup.replace(path, raw)
    verify(path.read_bytes(), entries)
    digest = hashlib.sha256(raw).hexdigest()
    setup.replace(out / (ARCHIVE + ".sha256"), f"{digest}  {ARCHIVE}\n".encode())
    print(f"{ARCHIVE}: {len(entries)} files, {len(raw)} bytes")
    print(digest)


if __name__ == "__main__":
    main()
