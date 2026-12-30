"""Install/remove only the files owned by this SteamOS build."""

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import install as archives
from install import fingerprint, regular, replace
from map_index import build_index
from reserve import growth_rows
from runtime import ROOT, game_folder, process
from terrain import Archive

VERSION = "0.4.0"
HOST = "6939b938b71b280ad9115e30ace16f97923a5c232414ce71f75f7f326ab9c75a"
PLUGIN = "Sky3Companion.dll"
RECORD = "installation.json"
STATE = Path.home() / ".local/state/claw-a8/sky3"
FILES = (
    "accounts.py",
    "archive.py",
    "art.py",
    "badge.py",
    "bindings.py",
    "history.py",
    "history_ui.py",
    "install.py",
    "launch",
    "map_index.py",
    "map_ui.py",
    "marker_layout.py",
    "navigation.py",
    "npc.py",
    "overview_ui.py",
    "quick.py",
    "records.py",
    "reserve.py",
    "runtime.py",
    "terrain.py",
    "turbo.py",
    "bubble32.argb4444",
    "bubble64.argb4444",
    "gear.png",
)
RUNTIME = (*FILES, "game.path", "atlas.json", PLUGIN)


def verify_dependencies():
    if sys.version_info < (3, 10):
        raise ValueError("需要 Python 3.10 或以上版本")
    for name in ("xprop", "xdotool", "systemd-run"):
        if not shutil.which(name):
            raise ValueError(f"请先安装 {name}")
    import cairo
    import evdev
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkX11", "3.0")
    if not (cairo and evdev):
        raise ValueError("需要 pycairo 和 evdev")


def targets(game, state):
    plugins = game / "data/plugins"
    for p in (game / "data", plugins, state):
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            raise ValueError(f"目录异常，已停止安装 {p}")
    return {name: (plugins if name == PLUGIN else state) / name for name in RUNTIME}


def read_record(game, state):
    path = state / RECORD
    if not path.exists() and not path.is_symlink():
        return {}
    meta = json.loads(regular(path).read_text(encoding="utf-8"))
    allowed = set(RUNTIME)
    if meta.get("version") == "0.1.0":
        allowed -= {"history.py", "history_ui.py", "records.py"}
    elif meta.get("version") == "0.2.0" and isinstance(meta.get("files"), dict):
        # The first 0.2 preview kept the journal in memory.
        if set(meta["files"]) == allowed - {"records.py"}:
            allowed.remove("records.py")
    elif meta.get("version") != VERSION:
        raise ValueError("安装版本不匹配，请先检查原游戏目录")
    if (
        meta.get("game") != str(game)
        or not isinstance(meta.get("files"), dict)
        or set(meta["files"]) != allowed
    ):
        raise ValueError("安装记录不匹配，请先检查原游戏目录")
    return meta


def validate_game(game):
    if fingerprint(regular(game / "ed6_win3_DX9.exe").read_bytes()) != HOST:
        raise ValueError("仅支持已验证的 Steam DX9 版，请勿覆盖其他版本")
    loader = regular(game / "d3dxof.dll").read_bytes()
    if b"LB-ARK" not in loader or b"lb_init" not in loader:
        raise ValueError("请先配置 LB-ARK 加载器，保留已有汉化与语音补丁")
    for n in ("20", "21"):
        archives.paths(game, n)
    for n in ("2B", "32"):
        if not Archive(game, n).items:
            raise ValueError(f"缺少地图归档 ED6_DT{n}")
        regular(game / f"ED6_DT{n}.dat")
    try:
        growth_rows(game)
    except ValueError as exc:
        raise ValueError("角色成长表不匹配") from exc


def package(game):
    data = {name: regular(ROOT / name).read_bytes() for name in FILES}
    data[PLUGIN] = regular(ROOT.parent / "build" / PLUGIN).read_bytes()
    if not data[PLUGIN].startswith(b"MZ") or b"lb_init\0" not in data[PLUGIN]:
        raise ValueError("安装包缺少有效的 Sky3Companion.dll")
    if b"\r" in data["launch"] or not data["launch"].startswith(b"#!/bin/sh\n"):
        raise ValueError("启动脚本格式错误")
    data["game.path"] = (str(game) + "\n").encode()
    return data


def check_paths(paths, previous, data):
    for name, path in paths.items():
        if not path.exists() and not path.is_symlink():
            continue
        present = fingerprint(regular(path).read_bytes())
        if present != previous.get(name) and (
            name not in data or present != fingerprint(data[name])
        ):
            raise ValueError(f"已有同名文件或文件被修改，已保留 {path}")


def verify_active(game, state):
    paths = targets(game, state)
    meta = read_record(game, state)
    if not meta:
        raise ValueError("没有安装记录")
    if meta["version"] != VERSION or set(meta["files"]) != set(RUNTIME):
        raise ValueError("请运行安装脚本升级到当前版本")
    check_paths(paths, meta["files"], {})
    if not all(p.is_file() for p in paths.values()) or not os.access(paths["launch"], os.X_OK):
        raise ValueError("部分运行文件缺失或启动器不可执行")
    if not all(row[-1] for row in archives.inspect(game)):
        raise ValueError("游戏归档尚未启用补丁")
    return meta["coverage"]


def deploy(game, state):
    validate_game(game)
    paths = targets(game, state)
    previous = read_record(game, state).get("files", {})
    data = package(game)
    check_paths({n: p for n, p in paths.items() if n != "atlas.json"}, previous, data)
    was_installed = (game / archives.PATCH_DIR / archives.MANIFEST).is_file()
    backup = {}
    try:
        report = archives.install(game)
        if report.get("skipped"):
            raise ValueError("部分场景不兼容，安装已回退")
        with tempfile.TemporaryDirectory() as temp:
            index = Path(temp) / "atlas.json"
            coverage = build_index(game, index)
            data["atlas.json"] = index.read_bytes()
        if not all(coverage.get(n) for n in ("actors", "chests", "scenes")):
            raise ValueError("地图数据不完整")
        if report.get("actors", coverage["actors"]) != coverage["actors"]:
            raise ValueError("对话和地图索引不一致")
        check_paths(paths, previous, data)
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        paths[PLUGIN].parent.mkdir(parents=True, exist_ok=True)
        hashes = {n: fingerprint(d) for n, d in data.items()}
        meta = {"game": str(game), "version": VERSION, "files": hashes, "coverage": coverage}
        data[RECORD] = json.dumps(meta, indent=2).encode()
        for name, path in {**paths, RECORD: state / RECORD}.items():
            old = regular(path).read_bytes() if path.exists() else None
            if old == data[name] and (name != "launch" or os.access(path, os.X_OK)):
                continue
            backup[path] = (old, path.stat().st_mode & 0o777 if old is not None else None)
            replace(path, data[name])
            path.chmod(0o755 if name == "launch" else 0o644)
        return verify_active(game, state)
    except BaseException:
        for path, (old, mode) in reversed(list(backup.items())):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                replace(path, old)
                path.chmod(mode)
        if not was_installed and (game / archives.PATCH_DIR / archives.MANIFEST).is_file():
            archives.remove(game)
        raise


def uninstall(game, state):
    meta = read_record(game, state)
    if not meta:
        raise ValueError("找不到此游戏的安装记录，已保留现有文件")
    paths = {n: p for n, p in targets(game, state).items() if n in meta["files"]}
    check_paths(paths, meta["files"], {})
    archives.inspect(game)
    archives.remove(game)
    for path in paths.values():
        path.unlink(missing_ok=True)
    (state / RECORD).unlink()


def main():
    parser = argparse.ArgumentParser(description="空之轨迹 the 3rd · SteamOS 游戏助手")
    parser.add_argument("--game", type=Path, help="游戏目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--uninstall", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    saved = STATE / "game.path"
    game = args.game or (Path(saved.read_text().strip()) if saved.is_file() else game_folder())
    game = game.expanduser().resolve(strict=True)
    if not args.check and process():
        raise ValueError("请退出《空之轨迹 the 3rd》再运行")
    if args.uninstall:
        uninstall(game, STATE)
        print("已还原游戏归档。请从启动选项移除 Sky3Companion 前缀。")
        return
    verify_dependencies()
    if args.check:
        validate_game(game)
        result = verify_active(game, STATE)
        print("安装校验通过")
    else:
        result = deploy(game, STATE)
        print("安装完成。在原启动选项最前面加上以下内容，并用空格隔开")
        print(f"{STATE}/launch --")
        print("原启动选项为空时，请在后面加上 %command%")
    print(f"{result['scenes']} 个场景，{result['actors']} 名角色，{result['chests']} 个宝箱")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ImportError, KeyError) as exc:
        sys.exit(f"操作已停止 · {exc}")
