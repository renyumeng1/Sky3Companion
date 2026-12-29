"""Reversible archive installer for Trails in the Sky the 3rd (PC)."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from struct import pack_into

from art import build_art
from npc import prepare_scenes

PATCH_DIR = ".sky3companion"
MANIFEST = "archive.json"


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def replace(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".sky3-")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def regular(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Expected a regular file: {path}")
    return path


def paths(game, num):
    if num not in ("20", "21"):
        raise ValueError("Unexpected archive")
    name = f"ED6_DT{num}"
    return regular(game / (name + ".dir")), regular(game / (name + ".dat"))


def relocate(directory, original, records):
    # Leave every original payload in place. Rollback only needs the old index
    # and the original archive length, even for builds with other mods.
    updated = bytearray(directory)
    extra = bytearray()
    seen = set()
    for entry, payload in records:
        if entry.index in seen or not payload:
            raise ValueError(f"Invalid replacement: {entry.name}")
        seen.add(entry.index)
        pos = 32 + 36 * entry.index
        offset = len(original) + len(extra)
        pack_into("<I", updated, pos, len(payload))
        pack_into("<I", updated, pos + 8, len(payload))
        pack_into("<I", updated, pos + 16, offset)
        extra.extend(payload)
    if not seen:
        raise ValueError("No compatible entries found")
    return bytes(updated), bytes(extra)


def build(game):
    results = {}
    report = {}
    for num in ("20", "21"):
        index, archive = paths(game, num)
        directory = index.read_bytes()
        data = archive.read_bytes()
        if num == "20":
            records = list(build_art(directory, data))
            if len(records) != 2:
                raise ValueError("Missing normal or HD emotion atlas")
        else:
            records, report = prepare_scenes(directory, data)
        changed, tail = relocate(directory, data, records)
        results[num] = (directory, data, changed, tail)
    return results, report


def metadata(records):
    return {
        num: dict(
            original=fingerprint(data),
            index=fingerprint(directory),
            active=fingerprint(changed),
            patched=fingerprint(data + tail),
            start=len(data),
            end=len(data) + len(tail),
        )
        for num, (directory, data, changed, tail) in records.items()
    }


def inspect(game, *, interrupted=False):
    root = game / PATCH_DIR
    if root.is_symlink():
        raise ValueError("Unexpected backup directory link")
    manifest = json.loads(regular(root / MANIFEST).read_text("utf-8"))
    if set(manifest) != {"20", "21"}:
        raise ValueError("Incomplete backup")
    restore = []
    for num, info in manifest.items():
        index, path = paths(game, num)
        saved = regular(root / index.name).read_bytes()
        data = path.read_bytes()
        start = info["start"]
        if fingerprint(saved) != info["index"] or fingerprint(data[:start]) != info["original"]:
            raise ValueError(f"Backup or game data changed: {path.name}")
        current = fingerprint(index.read_bytes())
        if not (start <= len(data) <= info["end"] and current in (info["index"], info["active"])):
            raise ValueError(f"Other changes detected: {index.name}")
        if current == info["active"] or (len(data) > start and not interrupted):
            if fingerprint(data) != info["patched"]:
                raise ValueError(f"Unexpected archive content: {path.name}")
        restore.append((index, path, saved, start, current == info["active"]))
    return restore


def remove(game, *, interrupted=False):
    root = game / PATCH_DIR
    if not (root / MANIFEST).exists():
        return
    rows = inspect(game, interrupted=interrupted)
    for index, path, saved, start, active in rows:
        if active:
            replace(index, saved)
        if path.stat().st_size != start:
            with path.open("r+b") as f:
                f.truncate(start)
                f.flush()
                os.fsync(f.fileno())
    (root / MANIFEST).unlink()
    for index, *_ in rows:
        (root / index.name).unlink()
    if not any(root.iterdir()):
        root.rmdir()


def install(game, *, dry_run=False):
    root = game / PATCH_DIR
    if root.is_symlink():
        raise ValueError("Unexpected backup directory link")
    if (root / MANIFEST).exists():
        rows = inspect(game)
        if all(active for *_, active in rows):
            return {"status": "already installed"}
        raise ValueError("Previous installation incomplete. Run uninstall first.")
    if root.exists() and any(root.iterdir()):
        raise ValueError("Unrecognized backup files. Keep these and check the game folder.")
    records, report = build(game)
    info = metadata(records)
    if dry_run:
        return report
    root.mkdir(exist_ok=True)
    for num, (directory, _, _, _) in records.items():
        replace(root / paths(game, num)[0].name, directory)
    replace(root / MANIFEST, json.dumps(info, indent=2).encode())
    try:
        for num, (directory, data, changed, tail) in records.items():
            index, path = paths(game, num)
            if index.read_bytes() != directory or path.read_bytes() != data:
                raise ValueError(f"Game changed during install: {path.name}")
            with path.open("ab") as f:
                f.write(tail)
                f.flush()
                os.fsync(f.fileno())
            if fingerprint(path.read_bytes()) != info[num]["patched"]:
                raise ValueError("Archive verification failed")
            replace(index, changed)
        if not all(active for *_, active in inspect(game)):
            raise ValueError("Index verification failed")
    except BaseException:
        remove(game, interrupted=True)
        raise
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.uninstall:
        remove(args.game)
        print("Archive patch removed")
    else:
        print(json.dumps(install(args.game, dry_run=args.check), ensure_ascii=False))
