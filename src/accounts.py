"""Resolve one launch account without sharing a save directory across accounts."""

import os
import re
from pathlib import Path

STEAM_ID_BASE = 76561197960265728


def accounts(contents):
    # Steam's loginusers.vdf has one shallow record per account. We only
    # consume AccountName, MostRecent and the numeric Steam ID.
    for sid, body in re.findall(r'"(\d{17})"\s*\{([^{}]*)\}', contents):
        values = dict(re.findall(r'"(AccountName|MostRecent)"\s*"([^"]*)"', body))
        number = int(sid) - STEAM_ID_BASE
        if 0 < number <= 0xFFFFFFFF:
            yield number, values.get("AccountName", "").casefold(), values.get("MostRecent") == "1"


def select_account(contents, name):
    users = list(accounts(contents))
    if name:
        found = [a for a, user, _ in users if user == name.casefold()]
    else:
        found = [a for a, _, current in users if current]
    return found[0] if len(found) == 1 else None


def windows_user():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
            with winreg.OpenKey(key, "ActiveProcess") as process:
                uid = winreg.QueryValueEx(process, "ActiveUser")[0]
        if steam.is_absolute() and isinstance(uid, int) and 0 < uid <= 0xFFFFFFFF:
            return steam, uid
    except (OSError, TypeError):
        pass
    return None, None


def active_user():
    if os.name == "nt":
        return windows_user()
    steam = Path(
        os.getenv("STEAM_COMPAT_CLIENT_INSTALL_PATH") or Path.home() / ".local/share/Steam"
    )
    env = os.getenv("SKY3_USER", "")
    if env.isdecimal() and 0 < int(env) <= 0xFFFFFFFF:
        return steam, int(env)
    try:
        raw = (steam / "config/loginusers.vdf").read_text("utf-8-sig")
    except (OSError, UnicodeError):
        return steam, None
    return steam, select_account(raw, os.getenv("SteamAppUser", ""))


def save_folder():
    root, uid = active_user()
    if uid:
        return root / "userdata" / str(uid) / "251150/remote/TC"
    return None


if __name__ == "__main__":
    print(active_user()[1] or "")
