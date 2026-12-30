"""Build a redistributable Windows archive from the allowlist, never a game folder.

uv run --no-project -p 3.12 --with pycairo==1.29.2 --with miniaudio==1.73 --with cffi==2.1.1 python -B tools/package_windows.py
"""

import hashlib
import importlib.metadata as metadata
import os
import sys
import tarfile
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pc_install as pc

PROJECT = Path(__file__).resolve().parents[1]
BUILD = PROJECT / "build/pc"
NAME = f"Sky3Companion-{pc.VERSION}-Windows"
TARGET = PROJECT / "dist" / (NAME + ".zip")
PYTHON_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
PYCAIRO_URL = "https://files.pythonhosted.org/packages/bb/5e/19ab2572981a996ce96b853a189d2dcced40506b67d9555a7568457abcf2/pycairo-1.29.2.tar.gz"
CAIRO_URL = "https://cairographics.org/releases/cairo-1.18.6.tar.xz"


def fetch(name, url, digest):
    target = BUILD / name
    if not target.exists():
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read(60_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Download mismatch: {name}")
        target.write_bytes(data)
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Source mismatch: {name}")
    return target


def license_text(path, folder, url):
    names = ("COPYING", "COPYING-LGPL-2.1", "COPYING-MPL-1.1")
    with tarfile.open(path) as archive:
        return b"\n\n".join(
            [url.encode()] + [archive.extractfile(folder + "/" + name).read() for name in names]
        )


def launcher(option):
    return (
        "@echo off\r\nsetlocal\r\nchcp 65001 >nul\r\n"
        f'"%~dp0runtime\\python.exe" -I -B -X utf8 "%~dp0runtime\\pc_install.py" {option} %*\r\n'
        'set "result=%errorlevel%"\r\npause\r\nexit /b %result%\r\n'
    ).encode()


def contents():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise ValueError("Use Windows Python 3.12 x64")
    import cairo

    if cairo.cairo_version_string() != "1.18.6":
        raise ValueError("Review the bundled Cairo version and its license")
    embed = fetch(
        "python-3.12.10-embed-amd64.zip",
        PYTHON_URL,
        "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    )
    pycairo = fetch(
        "pycairo.tar.gz",
        PYCAIRO_URL,
        "3e69fff74fe64f5ba2dfa31f67c6bdf26413342574047437d2ac520d35e9a489",
    )
    cairo_src = fetch(
        "cairo.tar.xz",
        CAIRO_URL,
        "1c767308174337a74694da0f3ec069c271452163a1ef4540964c50c301f157d4",
    )
    files = {p: (PROJECT / "src" / p).read_bytes() for p in pc.RUNTIME}
    with ZipFile(embed) as z:
        for p in (*pc.PYTHON, "python.exe"):
            files[p] = z.read(p)
    files["python312._pth"] = b"python312.zip\r\n.\r\n"
    for name, version, parts in (
        ("pycairo", "1.29.2", pc.PACKAGES[:2]),
        ("miniaudio", "1.73", ("_miniaudio.pyd", "miniaudio.py")),
        ("cffi", "2.1.1", ("_cffi_backend.cp312-win_amd64.pyd",)),
    ):
        dist = metadata.distribution(name)
        if dist.version != version:
            raise ValueError(f"Need {name}=={version}")
        for part in parts:
            files[part] = dist.locate_file(part).read_bytes()
        if name != "pycairo":
            [license_file] = [p for p in dist.files if str(p).endswith("/licenses/LICENSE")]
            files[f"licenses/{name}.txt"] = license_file.read_binary()
    files["licenses/pycairo.txt"] = license_text(pycairo, "pycairo-1.29.2", PYCAIRO_URL)
    files["licenses/cairo.txt"] = license_text(cairo_src, "cairo-1.18.6", CAIRO_URL)
    files["licenses/THIRD_PARTY_NOTICES.md"] = (PROJECT / "THIRD_PARTY_NOTICES.md").read_bytes()
    files["licenses/Sky3Companion.txt"] = (PROJECT / "LICENSE").read_bytes()
    if set(files) != set(pc.FILES) | {"python.exe"}:
        raise ValueError("Unexpected Windows dependencies")
    files[pc.PLUGIN] = (BUILD / pc.PLUGIN).read_bytes()
    files["pc_install.py"] = (PROJECT / "src/pc_install.py").read_bytes()
    files["setup_mod.py"] = (PROJECT / "src/setup_mod.py").read_bytes()
    if b"lb_init\0" not in files[pc.PLUGIN] or "Sky3Lab".encode("utf-16le") in files[pc.PLUGIN]:
        raise ValueError("Use the release plugin")
    return {
        "安装.cmd": launcher(""),
        "卸载.cmd": launcher("--uninstall"),
        "使用说明.txt": (PROJECT / "docs/windows.txt").read_bytes(),
        **{"runtime/" + k: v for k, v in files.items()},
    }


def main():
    data = contents()
    TARGET.parent.mkdir(exist_ok=True)
    part = TARGET.with_suffix(".zip.tmp")
    try:
        with ZipFile(part, "w") as z:
            for name, raw in sorted(data.items()):
                info = ZipInfo(NAME + "/" + name, (2026, 1, 1, 0, 0, 0))
                z.writestr(info, raw, compress_type=ZIP_DEFLATED, compresslevel=6)
        with ZipFile(part) as z:
            if z.testzip() is not None:
                raise ValueError("Damaged archive")
        os.replace(part, TARGET)
    finally:
        part.unlink(missing_ok=True)
    digest = hashlib.sha256(TARGET.read_bytes()).hexdigest()
    TARGET.with_suffix(".zip.sha256").write_text(f"{digest}  {TARGET.name}\n", encoding="ascii")
    print(TARGET, TARGET.stat().st_size, digest)


if __name__ == "__main__":
    main()
