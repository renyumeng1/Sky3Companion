"""Small, reversible Windows install for the Steam DX9 + LB-ARK build."""

import argparse
import ctypes
import json
import os
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath

from archive import entries, unpack
from art import change_tiles
from install import fingerprint, paths, regular, replace
from map_index import write_index
from npc import prepare_scenes
from setup_mod import PLUGIN, VERSION, validate_game

PREVIOUS = "0.3.0"
APP = "data/Sky3Companion"
DLL = "data/plugins/" + PLUGIN
BACKUP = ".sky3companion-pc"
MANIFEST = "installation.json"
SCENE = re.compile(r"data/ED6_DT21/[a-z]\d{4}\._sn", re.I)
EMOTION = re.compile(r"data/ED6_DT20/[ch]_emotio\._ch", re.I)
ROOT = Path(__file__).resolve().parent
RUNTIME = (
    "accounts.py",
    "archive.py",
    "art.py",
    "bindings.py",
    "history.py",
    "history_ui.py",
    "install.py",
    "map_index.py",
    "map_ui.py",
    "marker_layout.py",
    "navigation.py",
    "npc.py",
    "overview_ui.py",
    "pc.py",
    "pc_bridge.py",
    "pc_controls.py",
    "pc_hud.py",
    "quick.py",
    "records.py",
    "reserve.py",
    "runtime.py",
    "terrain.py",
    "gear.png",
    "bubble32.argb4444",
    "bubble64.argb4444",
)
PYTHON = (
    "python312.dll",
    "python3.dll",
    "python312.zip",
    "python312._pth",
    "pythonw.exe",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "libffi-8.dll",
    "_ctypes.pyd",
    "unicodedata.pyd",
    "_queue.pyd",
    "_socket.pyd",
    "select.pyd",
    "_decimal.pyd",
    "_bz2.pyd",
    "_lzma.pyd",
    "_elementtree.pyd",
    "pyexpat.pyd",
    "LICENSE.txt",
)
PACKAGES = (
    "cairo/__init__.py",
    "cairo/_cairo.cp312-win_amd64.pyd",
    "_miniaudio.pyd",
    "_cffi_backend.cp312-win_amd64.pyd",
    "miniaudio.py",
    "licenses/miniaudio.txt",
    "licenses/cffi.txt",
    "licenses/pycairo.txt",
    "licenses/cairo.txt",
    "licenses/THIRD_PARTY_NOTICES.md",
    "licenses/Sky3Companion.txt",
)
FILES = (*RUNTIME, *PYTHON, *PACKAGES)


def require_closed():
    if os.name != "nt":
        return
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD),
            ("heap", ctypes.c_size_t),
            ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD),
            ("priority", wintypes.LONG),
            ("flags", wintypes.DWORD),
            ("exe", wintypes.WCHAR * 260),
        ]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(Entry),
    )
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k.CreateToolhelp32Snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        item = Entry()
        item.size = ctypes.sizeof(item)
        ok = k.Process32FirstW(handle, ctypes.byref(item))
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        while ok:
            if item.exe.lower() in ("ed6_win3_dx9.exe", "ed6_win3.exe"):
                raise ValueError("请先退出《空之轨迹 the 3rd》，再进行安装或卸载。")
            ok = k.Process32NextW(handle, ctypes.byref(item))
    finally:
        k.CloseHandle(handle)


def checked(game, rel):
    parts = PurePosixPath(rel).parts
    if (
        not parts
        or rel != "/".join(parts)
        or any(
            v in ("..", ".") or any(c in v for c in ":/\\") or v.endswith((" ", ".")) for v in parts
        )
    ):
        raise ValueError("安装路径异常")
    path = game
    for name in parts:
        path = path / name
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError(f"文件夹存在重定向，已保留原文件 {path}")
    return path


def data_at(path, maximum=24 * 1024 * 1024):
    if regular(path).stat().st_size > maximum:
        raise ValueError(f"文件大小异常 {path}")
    return path.read_bytes()


def existing(path):
    return fingerprint(data_at(path)) if path.exists() else None


def allowed(rel):
    return (
        rel == DLL
        or rel == APP + "/atlas.json"
        or rel in {APP + "/" + p for p in FILES}
        or bool(SCENE.fullmatch(rel) or EMOTION.fullmatch(rel))
    )


def runtime_files(source):
    files = {APP + "/" + name: data_at(checked(source, name)) for name in FILES}
    plugin = data_at(checked(source, PLUGIN))
    if (
        not plugin.startswith(b"MZ")
        or b"lb_init\0" not in plugin
        or "Sky3Companion-".encode("utf-16le") not in plugin
    ):
        raise ValueError("缺少 Windows 版游戏插件")
    return files, plugin


def prepare(game, source=ROOT):
    validate_game(game)
    if (game / ".sky3companion" / "archive.json").exists():
        raise ValueError("检测到另一套场景补丁，请先用原安装器还原。")
    files, plugin = runtime_files(source)
    index21, data21 = (p.read_bytes() for p in paths(game, "21"))
    overrides = {}
    for entry in entries(index21):
        rel = "data/ED6_DT21/" + entry.name
        # Secondary event scripts (e.g. u7000_1, sub000) consume story
        # flags too. Include them in allocation without patching them.
        if re.fullmatch(r"[a-z0-9_]{1,8}\._sn", entry.name):
            path = checked(game, rel)
            if path.exists():
                overrides[entry.name] = data_at(path, 1024 * 1024)
    markers = {}
    rows, report = prepare_scenes(index21, data21, overrides=overrides, loose=True, markers=markers)
    if not rows or report["skipped"]:
        raise ValueError(f"剧情脚本不兼容，已停止安装。{report['skipped'][:2]}")
    for entry, data in rows:
        files["data/ED6_DT21/" + entry.name] = data
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "atlas.json"
        counts = write_index(index21, data21, markers, output, overrides)
        files[APP + "/atlas.json"] = output.read_bytes()
    index20, data20 = (p.read_bytes() for p in paths(game, "20"))
    for entry in entries(index20):
        rel = "data/ED6_DT20/" + entry.name
        if not EMOTION.fullmatch(rel):
            continue
        original = checked(game, rel)
        atlas = data_at(original) if original.exists() else unpack(entry.payload(data20))
        tile = 64 if entry.name.startswith("h") else 32
        sprite = files[f"{APP}/bubble{tile}.argb4444"]
        files[rel] = change_tiles(atlas, tile, sprite)
    if (
        sum(1 for rel in files if EMOTION.fullmatch(rel)) != 2
        or counts["actors"] != report["actors"]
    ):
        raise ValueError("气泡和地图的标记数量不一致")
    files[DLL] = plugin  # Enable the plugin last.
    return files, counts


def inspect(game, *, partial=False):
    backup = checked(game, BACKUP)
    meta = json.loads(data_at(checked(backup, MANIFEST), 200000))
    table = meta.get("files", {})
    if meta.get("version") not in (PREVIOUS, VERSION) or meta.get("game") != str(game):
        raise ValueError("安装记录与当前游戏不匹配")
    if not isinstance(table, dict) or DLL not in table or len({k.lower() for k in table}) != len(table):
        raise ValueError("安装记录异常")
    rows = []
    for rel, hashes in table.items():
        if not allowed(rel):
            raise ValueError("安装记录包含不识别的文件")
        original, active = hashes
        path = checked(game, rel)
        old = None
        if original:
            if not (SCENE.fullmatch(rel) or EMOTION.fullmatch(rel)):
                raise ValueError("备份路径异常")
            old = data_at(checked(backup, rel))
            if fingerprint(old) != original:
                raise ValueError(f"原文件备份已变化，已停止还原 {rel}")
        current = existing(path)
        if current != active and not (partial and current == original):
            raise ValueError(f"安装后文件已变化，已保留 {rel}")
        rows.append((rel, path, old, current != original))
    return meta, rows


def tidy(path):
    if path.is_dir() and not any(path.iterdir()):
        path.rmdir()


def uninstall(game):
    require_closed()
    backup = checked(game, BACKUP)
    if not backup.exists():
        return "尚未安装。"
    meta, rows = inspect(game, partial=True)
    for rel, path, original, changed in reversed(rows):
        if changed:
            if existing(path) != meta["files"][rel][1]:
                raise ValueError(f"游戏文件刚刚发生变化，已停止还原 {rel}")
            if original is None:
                path.unlink()
            else:
                replace(path, original)
    for rel, path, original, _ in rows:
        if existing(path) != meta["files"][rel][0]:
            raise ValueError(f"原文件还原校验失败 {rel}")
    for rel, _, original, _ in rows:
        if original is not None:
            saved = checked(backup, rel)
            saved.unlink()
            tidy(saved.parent)
    tidy(backup / "data")
    (backup / MANIFEST).unlink()
    tidy(backup)
    for rel in (
        "data/Sky3Companion/cairo",
        "data/Sky3Companion/licenses",
        APP,
        "data/plugins",
        "data/ED6_DT20",
        "data/ED6_DT21",
    ):
        if rel in meta["made"]:
            tidy(checked(game, rel))
    return "已还原游戏文件。存档和对话回顾均已保留。"


def upgrade(game, source, meta, check):
    # The scenario and atlas formats are identical. Keep the original backup
    # and the user's patched scenes. Never wrap the same talk routine twice.
    validate_game(game)
    files, plugin = runtime_files(source)
    files[DLL] = plugin
    manifest = checked(game, BACKUP + "/" + MANIFEST)
    record = data_at(manifest, 200000)
    if json.loads(record) != meta:
        raise ValueError("安装记录刚刚发生变化，请重新运行安装程序。")
    table = meta["files"]
    required = {*files, APP + "/atlas.json"}
    if not required <= table.keys() or any(table[rel][0] is not None for rel in required):
        raise ValueError("旧版安装记录不完整，已保留原文件。")
    changes = []
    for rel, data in files.items():
        path = checked(game, rel)
        old = data_at(path)
        if fingerprint(old) != table[rel][1]:
            raise ValueError(f"游戏文件刚刚发生变化，已停止升级 {rel}")
        if old != data:
            changes.append((path, old, data))
            table[rel][1] = fingerprint(data)
    if check:
        return f"校验通过，可从 {PREVIOUS} 升级到 {VERSION}。"
    meta["version"] = VERSION
    changes.append((manifest, record, json.dumps(meta, indent=2).encode()))
    require_closed()
    applied = []
    try:
        for path, before, after in changes:
            if data_at(path) != before:
                raise ValueError(f"升级时文件发生变化，已保留 {path.name}")
            replace(path, after)
            applied.append((path, before, after))
        inspect(game)
    except BaseException:
        for path, before, after in reversed(applied):
            if data_at(path) == after:
                replace(path, before)
        raise
    return f"已升级到 {VERSION}。原有存档、回顾和设置均已保留。"


def deploy(game, source=ROOT, check=False):
    require_closed()
    backup = checked(game, BACKUP)
    if backup.exists():
        meta, _ = inspect(game)
        if meta["version"] == PREVIOUS:
            return upgrade(game, source, meta, check)
        return f"已安装，文件校验通过。{meta['counts']['scenes']} 个场景。"
    files, counts = prepare(game, source)
    table, originals, made = {}, {}, set()
    for rel, new in files.items():
        if not allowed(rel):
            raise ValueError(f"安装文件异常 {rel}")
        path = checked(game, rel)
        if path.exists():
            if not (SCENE.fullmatch(rel) or EMOTION.fullmatch(rel)):
                raise ValueError(f"已有同名文件，已保留 {rel}")
            originals[rel] = data_at(path)
        for folder in path.parents:
            if folder == game:
                break
            if not folder.exists():
                made.add(folder.relative_to(game).as_posix())
        table[rel] = [fingerprint(originals[rel]) if rel in originals else None, fingerprint(new)]
    summary = (
        f"{counts['scenes']} 个场景，{counts['actors']} 个人物标记，{counts['chests']} 个宝箱。"
    )
    if check:
        return "兼容性检查通过。" + summary
    require_closed()
    meta = dict(game=str(game), version=VERSION, files=table, counts=counts, made=sorted(made))
    # Build a complete rollback record before changing any game file.
    with tempfile.TemporaryDirectory(dir=game, prefix=".sky3-staging-") as temp:
        pending = Path(temp) / BACKUP
        pending.mkdir()
        for rel, original in originals.items():
            path = pending / rel
            path.parent.mkdir(exist_ok=True, parents=True)
            replace(path, original)
            if existing(path) != table[rel][0]:
                raise ValueError(f"原文件备份校验失败 {rel}")
        replace(pending / MANIFEST, json.dumps(meta, indent=2).encode())
        pending.rename(backup)
    try:
        for rel, new in files.items():
            path = checked(game, rel)
            if existing(path) != table[rel][0]:
                raise ValueError(f"游戏文件刚刚发生变化，已停止安装 {rel}")
            path.parent.mkdir(parents=True, exist_ok=True)
            replace(path, new)
        inspect(game)
    except BaseException:
        uninstall(game)
        raise
    return "已安装。请用 Steam 的 DX9 版本启动游戏。" + summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path, nargs="?")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    game = args.game
    if not game:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        game = steam / "steamapps/common/Trails in the Sky the 3rd"
        if not (game / "ed6_win3_DX9.exe").exists():
            game = Path(input("请将游戏文件夹拖进此窗口，然后按回车  ").strip().strip('"'))
    game = game.resolve(strict=True)
    print(uninstall(game) if args.uninstall else deploy(game, check=args.check))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        print(f"未完成操作。{exc}", file=sys.stderr)
        raise SystemExit(1)
