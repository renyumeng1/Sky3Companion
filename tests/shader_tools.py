"""Locate the same offline shader compiler as tools/build.cmd."""

import os
import shutil
from pathlib import Path


def find_fxc():
    configured = os.environ.get("SKY3_FXC") or shutil.which("fxc.exe")
    if configured:
        return Path(configured)
    sdk = os.environ.get("WindowsSdkDir")
    if not sdk:
        program_files = os.environ.get("ProgramFiles(x86)")
        if not program_files:
            return None
        sdk = Path(program_files) / "Windows Kits/10"
    return next(iter(sorted((Path(sdk) / "bin").glob("*/x64/fxc.exe"), reverse=True)), None)


FXC = find_fxc()
